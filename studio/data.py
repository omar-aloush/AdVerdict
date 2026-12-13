"""Versioned local inputs and read-only competition adapter."""

import csv
import io
import json
import re
import sqlite3
import sys
import tempfile
from collections import defaultdict
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
sys.path.insert(0, str(BASE / "code"))
from agent import plan
from evaluator import verify
from evidence import Evidence

STATE = HERE / "local"
STATE.mkdir(exist_ok=True)


def connect():
    db = sqlite3.connect(STATE / "studio.sqlite", timeout=5)
    db.row_factory = sqlite3.Row
    db.execute(
        "CREATE TABLE IF NOT EXISTS versions (id INTEGER PRIMARY KEY, label TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP, payload TEXT)"
    )
    return db


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)
    campaign: str = Field(min_length=1, max_length=90)
    case_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,60}$")
    ad_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,60}$")
    region: str = Field(min_length=1, max_length=100)
    as_of: date
    budget: float = Field(gt=0, le=100000000)
    spend: float = Field(gt=0, le=100000000)
    outcomes: int = Field(ge=0, le=10**10)
    failures: int = Field(ge=0, le=10**10)
    reviewed: int = Field(gt=0, le=10**10)
    limit_pct: float = Field(ge=0, le=100)
    cap: float = Field(ge=0, le=100000000)
    eligible: bool = True
    objective: Literal["cost_per_outcome", "net_value", "max_confirmed_outcomes"] = (
        "cost_per_outcome"
    )
    unit_value: float = Field(default=0, ge=0, le=1e8)
    reported_on: date | None = None
    ad_copy: str = Field(default="", max_length=600, alias="copy")


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    budget: float = Field(ge=0, le=10**8)
    limit: float = Field(ge=0, le=100)
    minimum: int = Field(ge=0, le=10**8, default=0)
    cutoff: date


def parse_upload(name, blob):
    if name.lower().endswith(".csv"):
        reader = csv.DictReader(io.StringIO(blob.decode("utf-8-sig")))
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError("Use unique CSV column names.")
        records = reader
    elif name.lower().endswith((".db", ".sqlite", ".sqlite3")):
        with tempfile.NamedTemporaryFile() as f:
            f.write(blob)
            f.flush()
            with closing(
                sqlite3.connect(Path(f.name).as_uri() + "?immutable=1&mode=ro", uri=True)
            ) as db:
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA query_only=ON")
                if not db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='campaigns' AND sql LIKE 'CREATE TABLE%'"
                ).fetchone():
                    raise ValueError("Expected a regular table named campaigns.")
                db.row_factory = sqlite3.Row
                records = [dict(r) for r in db.execute("SELECT * FROM campaigns LIMIT 5001")]
    else:
        raise ValueError("Upload a .csv or .sqlite file.")
    return validate(records)


def validate(records):
    groups = defaultdict(list)
    seen = set()
    for i, record in enumerate(records, 2):
        if i > 5001:
            raise ValueError("Limit is 5,000 rows.")
        if record.get("reported_on") == "":
            record["reported_on"] = None
        try:
            item = Input.model_validate(record)
        except ValidationError as exc:
            err = exc.errors()[0]
            raise ValueError(f"Row {i}, {err['loc']}: {err['msg']}") from None
        x = item.model_dump(mode="json", by_alias=True)
        if item.failures > item.reviewed:
            raise ValueError(f"Row {i}: failures exceed reviewed.")
        if item.objective == "net_value" and not item.unit_value:
            raise ValueError(f"Row {i}: provide unit_value.")
        if any(round(x[k], 2) != x[k] for k in ("budget", "cap", "spend", "unit_value")):
            raise ValueError(f"Row {i}: use cents for currency.")
        key = (item.case_id, item.region, item.ad_id)
        if key in seen:
            raise ValueError(f"Row {i}: duplicate case, region and ad.")
        seen.add(key)
        g = groups[item.case_id]
        if g and any(
            g[0][k] != x[k] for k in ("campaign", "budget", "as_of", "objective", "limit_pct")
        ):
            raise ValueError(f"Row {i}: inconsistent case settings.")
        g.append(x)
    if len(groups) > 1000:
        raise ValueError("Maximum 1,000 requests per upload.")
    if not groups:
        raise ValueError("No rows to import.")
    return groups


def save(label, groups):
    with closing(connect()) as db, db:
        return db.execute(
            "INSERT INTO versions(label,payload) VALUES(?,?)", (label[:100], json.dumps(groups))
        ).lastrowid


def load(version):
    with closing(connect()) as db:
        row = db.execute("SELECT payload FROM versions WHERE id=?", (version,)).fetchone()
    if not row:
        raise ValueError("Dataset version not found.")
    return json.loads(row[0])


store = Evidence()
requests = {r["case_id"]: r for r in store.read("marketing_requests")}
brands = {k: v.splitlines()[0].lstrip("# ").split(" · ")[0] for k, v in store.briefs.items()}
store.db.close()


def official(r, params=None):
    req = r.copy()
    if params:
        req.update(
            budget_usd=str(params.budget),
            secondary_limit_pct=str(params.limit),
            as_of=str(params.cutoff),
        )
        if params.minimum:
            req["question"] = re.sub(
                r"at least \d+ confirmed outcomes",
                f"at least {params.minimum} confirmed outcomes",
                req["question"],
                flags=re.I,
            )
            req["question"] += f" Require at least {params.minimum} confirmed outcomes."
    db = Evidence()
    try:
        evidence = db.case(req)
        if not evidence["deliveries"]:
            raise ValueError("No delivery existed by this date. Choose a later cutoff.")
        if "three fixed booking options" in req["question"] and params:
            if params.minimum or str(params.cutoff) != r["as_of"]:
                raise ValueError("Fixed signed forecast. Only budget and portfolio limit may vary.")
            req["secondary_limit_pct"] = str(params.limit)
        try:
            row, trace = plan(db, req)
        except (KeyError, ZeroDivisionError, IndexError, TypeError) as exc:
            raise ValueError(
                "No supported decision at this cutoff and budget. Check signed conditions."
            ) from exc
        if (
            params
            and "three fixed booking options" in req["question"]
            and not row["allocations_json"]
        ):
            row["rationale"] = (
                "Hold the entire budget. No signed booking fits the simulated ceiling and available funds."
            )
        issues, reason = verify(db, req, row, trace)
        return dict(
            **row,
            issues=issues,
            trace=trace,
            verification=reason,
            brief=evidence["brief"],
            question=r["question"],
        )
    finally:
        db.db.close()


def sandbox(rows, params=None):
    first = rows[0]
    params = params or Scenario(
        budget=first["budget"], limit=first["limit_pct"], cutoff=first["as_of"]
    )
    balance = round(params.budget * 100)
    metrics = []
    refs = []
    trace = []
    buys = []
    options = []
    obj = first["objective"]
    for x in rows:
        key = x["ad_id"]
        visible = (x["reported_on"] or x["as_of"]) <= str(params.cutoff)
        rate = 100 * x["failures"] / x["reviewed"] if visible else None
        n = x["outcomes"] if visible else None
        why = []
        if not x["eligible"]:
            why.append("Ineligible")
        if not visible:
            why.append("Unpublished at cutoff")
        if visible and rate > params.limit:
            why.append("Failure rate over limit")
        if visible and n < max(1, params.minimum):
            why.append("Insufficient confirmed outcomes")
        score = (n or 0) / x["spend"]
        value = x["spend"] / n if n else None
        if obj == "net_value":
            value = n * x["unit_value"] - x["spend"] if visible else None
            score = (value or 0) / x["spend"]
            if score <= 0:
                why.append("No positive contribution")
        elif obj == "max_confirmed_outcomes":
            value = n
        if not x["cap"]:
            why.append("No approved capacity")
        if not why:
            options.append((-score, key, x["region"], x))
        metrics.append(
            dict(
                ad_variant_id=key,
                scope=dict(scope_id=x["region"]),
                spend_usd=x["spend"] if visible else None,
                qualifying_outcomes=n,
                primary=dict(
                    name=obj,
                    status="confirmed" if value is not None else "unavailable",
                    value=round(value, 2) if value is not None else None,
                    unit="outcomes" if obj == "max_confirmed_outcomes" else "USD",
                ),
                secondary=dict(
                    name="failure_rate",
                    status="confirmed" if visible else "pending",
                    value=round(rate, 2) if visible else None,
                    meets_limit=rate <= params.limit if visible else None,
                ),
            )
        )
        refs.append(
            dict(
                source_id=key + " · " + x["region"],
                detail=f"{x['failures']}/{x['reviewed']} failures. Cap ${x['cap']:g}. {x['copy']}"
                if visible
                else "Not published",
            )
        )
        trace.append(
            dict(deliveries=[key, x["region"]], reason=why, score=round(score, 6), room=x["cap"])
        )
    for _, ad, region, x in sorted(options):
        amount = min(balance, round(x["cap"] * 100))
        if amount:
            buys.append(
                dict(ad_variant_id=ad, scope=dict(scope_id=region), allocation_usd=amount / 100)
            )
        balance -= amount
    issues = []
    for b in buys:
        x = next(
            x
            for x in rows
            if x["ad_id"] == b["ad_variant_id"] and x["region"] == b["scope"]["scope_id"]
        )
        if (
            not x["eligible"]
            or b["allocation_usd"] > x["cap"]
            or x["failures"] * 100 > params.limit * x["reviewed"]
            or x["outcomes"] < max(1, params.minimum)
        ):
            issues.append("Unsupported buy")
    if round(sum(b["allocation_usd"] * 100 for b in buys)) + balance != round(100 * params.budget):
        issues.append("Budget mismatch")
    return dict(
        case_id=first["case_id"],
        allocations_json=buys,
        unallocated_budget_usd=balance / 100,
        decision_metrics_json=metrics,
        comparisons_json=[],
        creative_recommendations_json=[],
        evidence_refs_json=refs,
        trace=trace,
        issues=issues,
        brief=first["campaign"],
        question=f"Optimize {obj.replace('_', ' ')} subject to local ad caps and a maximum failure rate.",
        rationale=(
            "Fund "
            + ", ".join(
                f"{b['ad_variant_id']} in {b['scope']['scope_id']} (${b['allocation_usd']:g})"
                for b in buys
            )
            + " in marginal return order."
            if buys
            else "Hold spend. No qualifying capacity at this budget and cutoff."
        )
        + f" Leave ${balance / 100:g} open.",
        verification=f"{len(rows)} uploaded placements checked against eligibility, rates, caps and budget.",
    )


def calculate(version, key, scenario=None):
    if version == 0:
        return official(requests[key], scenario)
    return sandbox(load(version)[key], scenario)


def overview(version):
    if version:
        groups = load(version)
        for rows in groups.values():
            f = rows[0]
            out = sandbox(rows)
            yield dict(
                id=f["case_id"],
                brand=f["campaign"],
                budget=f["budget"],
                limit=f["limit_pct"],
                cutoff=f["as_of"],
                objective=f["objective"],
                metric="failure_rate",
                op="<=",
                left=out["unallocated_budget_usd"],
                count=len(out["allocations_json"]),
                tests=0,
            )
    else:
        with (BASE / "output.csv").open(encoding="utf8", newline="") as stream:
            for out in csv.DictReader(stream):
                r = requests[out["case_id"]]
                yield dict(
                    id=r["case_id"],
                    brand=brands[r["campaign_id"]],
                    budget=float(r["budget_usd"]),
                    limit=float(r["secondary_limit_pct"]),
                    cutoff=r["as_of"],
                    objective=r["objective"],
                    metric=r["secondary_metric"],
                    op=r["secondary_operator"],
                    left=float(out["unallocated_budget_usd"]),
                    count=len(json.loads(out["allocations_json"])),
                    tests=len(json.loads(out["comparisons_json"])),
                )

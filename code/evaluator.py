"""Independent verification of one plan.

The evaluator opens its own read-only SQLite connection and re-reads the raw
request, brief, dated records and media. It imports nothing from the planner
(agent, decision, constraints, comparisons, creative, critic, planner, vision).
Obligations are reconstructed with a separate parser that takes the most
restrictive reading. Trace content is treated as claims to check, never as
ground truth. ``verify`` returns hard violations and a one-line summary.
"""

import re
import sqlite3
import subprocess
import threading
from collections import Counter, defaultdict
from datetime import date, timedelta
from fractions import Fraction as F
from functools import lru_cache
from itertools import combinations
from math import ceil, isclose
from pathlib import Path

TABLES = ("ab_tests", "ad_limits", "ads", "case_scopes", "delivery_report", "outcome_reports", "secondary_reports", "video_segment_metrics")
WORDS = dict(zero=0, no=0, one=1, two=2, three=3, four=4, five=5, six=6, seven=7, eight=8, nine=9, ten=10, eleven=11, twelve=12)
MONTH = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
CAUSAL = re.compile(r"\b(caused|causes|drove|drives|led to|resulted in|uplift|lift(?:ed|s)?|boost(?:ed|s)?)\b", re.I)
PCT = re.compile(r"(\d+(?:\.\d+)?)\s?%")


# ------------------------------------------------------------------ raw access
class Raw:
    """Read-only view of the release inputs, independent of the planner's retrieval."""

    def __init__(self, root):
        self.root = Path(root).resolve()
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        for name in TABLES:
            self.db.execute("ATTACH ? AS ?", (str(self.root / f"{name}.sqlite"), name))
        self.db.execute("PRAGMA query_only=ON")

    def q(self, sql, *args):
        return [dict(x) for x in self.db.execute(sql, args)]

    def brief(self, campaign):
        for p in (self.root / "campaign_briefs").glob("*.md"):
            text = p.read_text(encoding="utf8")
            if f"`{campaign}`" in text or re.search(rf"\b{campaign}\b", text):
                return text
        return ""


_local = threading.local()


def raw_for(root):
    """One read-only connection per thread and dataset (SQLite objects are thread-bound)."""
    cache = getattr(_local, "raw", None)
    if cache is None:
        cache = _local.raw = {}
    if root not in cache:
        cache[root] = Raw(root)
    return cache[root]


@lru_cache(256)
def media_seconds(path):
    try:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
            stderr=subprocess.DEVNULL,
        )
        return float(out)
    except Exception:
        return None


def snapshot(raw, r):
    cut = r["as_of"]
    named = re.findall(r"delivery_\d+", r["question"])
    lines = raw.q(
        """SELECT d.*, s.case_id, s.country, s.region, s.audience, s.platform, s.channel, s.device, s.os, s.language,
                  s.age_band, s.eligible, s.max_spend_usd AS scope_cap, a.campaign_id, a.ad_copy, a.cta, a.media_path,
                  a.ad_source, a.brand
           FROM delivery_report d JOIN case_scopes s USING(scope_id) JOIN ads a USING(ad_id)
           WHERE d.delivery_date <= ? AND (s.case_id = ? OR (s.case_id IS NULL AND a.ad_source = 'peer'
                 AND a.campaign_id = ? AND d.delivery_id IN (%s)))"""
        % ",".join("?" * len(named) or "''"),
        cut,
        r["case_id"],
        r["campaign_id"],
        *named,
    )
    for d in lines:
        did = d["delivery_id"]
        d["outcomes"] = raw.q("SELECT * FROM outcome_reports WHERE delivery_id=? AND reported_on<=? ORDER BY reported_on DESC", did, cut)
        d["secondaries"] = raw.q("SELECT * FROM secondary_reports WHERE delivery_id=? AND reported_on<=? ORDER BY reported_on DESC", did, cut)
        d["arms"] = raw.q("SELECT * FROM ab_tests WHERE delivery_id=? AND reported_on<=?", did, cut)
        d["segments"] = raw.q("SELECT * FROM video_segment_metrics WHERE delivery_id=? AND reported_on<=? ORDER BY segment_start_ms", did, cut)
        d["limits"] = raw.q(
            "SELECT * FROM ad_limits WHERE scope_id=? AND ad_id=? AND reported_on<=? AND effective_on<=? ORDER BY effective_on DESC, reported_on DESC",
            d["scope_id"], d["ad_id"], cut, cut,
        )
    future = set()
    for d in lines:
        did = d["delivery_id"]
        for t, key in (("outcome_reports", "report_id"), ("secondary_reports", "report_id"), ("ab_tests", "comparison_id"), ("video_segment_metrics", "segment_report_id")):
            future.update(x[key] for x in raw.q(f"SELECT {key} FROM {t} WHERE delivery_id=? AND reported_on>?", did, cut))
        future.update(x["limit_id"] for x in raw.q("SELECT limit_id FROM ad_limits WHERE scope_id=? AND ad_id=? AND (reported_on>? OR effective_on>?)", d["scope_id"], d["ad_id"], cut, cut))
    return lines, future


# ------------------------------------------------------------------ independent text reading
def split(text):
    return [s.strip() for s in re.split(r"(?<=[.?!])\s+(?=[A-Z“\"(‘'])", text) if s.strip()]


def money(s):
    return [F(m.replace(",", "")) for m in re.findall(r"(?:\$|USD\s?|US\$\s?)(\d[\d,]*(?:\.\d+)?)", s)] + [
        F(m.replace(",", "")) for m in re.findall(r"(\d[\d,]*(?:\.\d+)?)\s?(?:USD|dollars)\b", s, re.I)
    ]


def when(s, as_of):
    iso = re.findall(r"\b\d{4}-\d{2}-\d{2}\b", s)
    if iso:
        return iso[0]
    m = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? (\d{1,2})(?:, (\d{4}))?", s)
    if not m:
        return None
    ref = date.fromisoformat(as_of)
    month, day = MONTH[m[1].lower()], int(m[2])
    year = int(m[3]) if m[3] else min((ref.year - 1, ref.year, ref.year + 1), key=lambda y: abs((date(y, month, min(day, 28)) - ref).days))
    return date(year, month, day).isoformat()


def count_word(token):
    token = token.lower()
    return WORDS[token] if token in WORDS else int(token)


SPEND_LIMIT = re.compile(r"\b(cap|caps|capped|ceiling|limit|maximum|exceed|no more than|at most|up to|not more than)\b", re.I)
NON_SPEND = re.compile(r"per arm|each arm|setup|contribution|per (?:qualifying|order|unit|basket)|%|\brate\b|\bshare\b|outcomes?\b|orders?\b|installs?\b", re.I)


def ceilings(r, campaign_ads):
    """Most restrictive reading of monetary ceilings in the request."""
    q, cut = r["question"], r["as_of"]
    cover = None
    for s in split(q):
        ads = sorted(set(re.findall(r"\bad_\d+\b", s)))
        if len(ads) >= 2 and re.search(r"\b(cover|covers|applies to|spans?)\b", s) and not money(s):
            cover = ads
    found, vague = [], []
    for s in split(q):
        # Evaluate the monetary clause separately from a trailing percentage rule.
        if "%" in s and money(s):
            s = re.sub(r"(?i)(?<=[0-9])(?:,|;)?\s+(?:and|with|while|subject to|keeping|provided)\b[^$]*%.*$", "", s)
        strict = re.search(r"\b(?:under|below|less than)\s+(?:US\$|\$|USD|[\d,.]+ dollars)", s, re.I)
        if (not SPEND_LIMIT.search(s) and not strict) or NON_SPEND.search(s):
            continue
        ads = sorted(set(re.findall(r"\bad_\d+\b", s))) or cover or sorted(campaign_ads)
        amts = money(s)
        if not amts:
            if re.search(r"\b(spend|budget|dollars?|media)\b", s, re.I) and (cover or re.search(r"\bad_\d+\b", s)):
                vague.append((s, ads))
            continue
        limit = min(amts)
        if strict:
            limit = max(F(0), F(ceil(100 * limit) - 1, 100))
        found.append(dict(text=s, amount=limit, ads=tuple(ads), on=when(s, cut)))
    binding = {}
    for ads in {c["ads"] for c in found}:
        group = [c for c in found if c["ads"] == ads and (c["on"] is None or c["on"] <= cut)]
        dated = [c for c in group if c["on"]]
        latest = max((c["on"] for c in dated), default=None)
        live = [c for c in group if c["on"] is None or c["on"] == latest]
        if live:
            binding[ads] = min(c["amount"] for c in live)
    return binding, vague


def floor_rule(q):
    m = re.search(
        r"(?:at least|minimum of|no fewer than|fewer than)\s+(\w+)\s+(?:confirmed |qualifying |settled )?(?:outcomes|results|conversions)|(\w+) or more (?:confirmed |qualifying )?(?:outcomes|results)",
        q,
        re.I,
    )
    if not m:
        return None
    try:
        return count_word(m[1] or m[2])
    except (KeyError, ValueError):
        return None


def zero_rules(q, metrics):
    rules = []
    for s in split(q):
        if not re.search(r"\b(require|must|needs?|only if|clean)\b", s, re.I):
            continue
        m = re.search(r"\b(?:zero|no|0)\s+([\w-]+(?:\s[\w-]+)?\s(?:mis\w+|errors?|failures?))", s, re.I)
        if not m:
            continue
        words = {w[:5] for w in re.findall(r"[a-z]+", m[1].lower()) if len(w) > 2}
        best = max(metrics, key=lambda x: len(words & {w[:5] for w in x.split("_")}), default=None)
        if best and len(words & {w[:5] for w in best.split("_")}) >= 2:
            rules.append(best)
    return rules


def single_rule(q):
    for s in split(q):
        if re.match(r"(Count|Credit|Divide)\b", s):
            continue
        if re.search(
            r"\b(one more|a single(?: additional)?|just one|only one|at most one|exactly one)\b[^.]{0,40}\b(block|booking|reservation|option)|\buse at most one\b|\b(?:book|buy|take|run|reserve)\b[^.]{0,20}\bone\b[^.]{0,40}\b(block|booking)",
            s,
            re.I,
        ):
            return True
    return False


def option_legs(q):
    """Read fixed options as priced legs grouped by the sentence they appear in."""
    options = []
    for s in split(q):
        legs = re.findall(r"\$(\d[\d,]*(?:\.\d+)?) on (?:([A-Z][\w .–-]*?) )?(ad_\d+)(?: in ([A-Z][\w .–-]*?))? for (\d+)\b", s)
        if not legs:
            continue
        rates = re.findall(r"(\d+) (?:qualifying \w+ )?from (\d+) (?:[A-Z][\w .–-]* )?installs with (\d+) expected", s)
        parsed = []
        for i, (price, m1, ad, m2, n) in enumerate(legs):
            parsed.append(dict(ad=ad, market=(m1 or m2 or "").strip(), price=F(price.replace(",", "")), n=int(n)))
        if len(parsed) == 1 and rates:
            parsed[0].update(inst=int(rates[0][1]), un=int(rates[0][2]))
        options.append(parsed)
    for s in split(q):
        pairs = re.findall(r"(\d+)(?: uninstalls?)? from (\d+) ([A-Z][\w .–-]*?) installs", s)
        if len(pairs) >= 2:
            target = next((o for o in options if len(o) == len(pairs) and not all("inst" in x for x in o)), None)
            if target:
                for leg, (u, i, m) in zip(target, pairs):
                    leg.update(inst=int(i), un=int(u))
    local = re.search(r"(\d+(?:\.\d+)?)%[^.]{0,40}(?:cap|limit|ceiling)[^.]{0,30}(?:every|each|per) (?:funded )?market", q)
    return options, (F(local[1]) if local else None)


def pricing(text):
    per = re.search(r"\$(\d[\d,]*(?:\.\d+)?)(?:-per-arm| (?:of media )?(?:per|for each|each|a) arm)", text) or re.search(
        r"(?:each arm (?:needs|requires|gets) |media (?:is|of) |media floor is )\$(\d[\d,]*(?:\.\d+)?)(?: per arm| for each arm)?", text
    )
    if not per:
        return None
    fee = re.search(r"one-time \$(\d+(?:\.\d+)?)|setup (?:fee |costs |is |of )?\$(\d+(?:\.\d+)?)|\$(\d+(?:\.\d+)?)(?: one-time)? (?:setup|readout)", text)
    fee_v = F(next(g for g in fee.groups() if g)) if fee and not re.search(r"no setup", text) else F(0)
    return 2 * F(per[1].replace(",", "")) + fee_v


# ------------------------------------------------------------------ metrics from records
def chosen_outcome(d, event):
    rows = [x for x in d["outcomes"] if x["stage"] == "outcome" and x["event"] == event and "operational dashboard" not in (x["measurement_definition"] or "").lower()]
    return rows[0] if rows else None


def chosen_secondary(d, metric):
    rows = [x for x in d["secondaries"] if x["metric"] == metric]
    return rows[0] if rows else None


def settled(rec, key, cut):
    return rec is not None and rec[key] is not None and (rec["settles_on"] or "") <= cut


def group_metrics(lines, r):
    cut = r["as_of"]
    spend = sum(F(str(d["spend_usd"])) for d in lines)
    outs = [chosen_outcome(d, r["success_event"]) for d in lines]
    secs = [chosen_secondary(d, r["secondary_metric"]) for d in lines]
    n = sum(o["count"] for o in outs) if all(settled(o, "count", cut) for o in outs) else None
    num = sum(s["numerator"] for s in secs) if all(settled(s, "numerator", cut) for s in secs) else None
    den = sum((s["denominator"] or 0) for s in secs if s)
    rate = F(100 * num, den) if num is not None and den else None
    limit = F(r["secondary_limit_pct"] or 0)
    meets = None if rate is None else (rate <= limit if r["secondary_operator"] == "<=" else rate >= limit)
    return dict(spend=spend, n=n, num=num, den=den or None, rate=rate, meets=meets, outs=outs, secs=secs)


def close(a, b, tol=0.0051):
    return a == b or (a is not None and b is not None and isclose(float(a), float(b), abs_tol=tol))


# ------------------------------------------------------------------ verification
def verify(store, r, row, trace):
    raw = raw_for(str(Path(store.root).resolve()))
    errors = []

    def flag(ok, msg):
        if not ok and msg not in errors:
            errors.append(msg)

    cut = r["as_of"]
    q = r["question"]
    lines, future = snapshot(raw, r)
    by_id = {d["delivery_id"]: d for d in lines}
    campaign = [d for d in lines if d["ad_source"] == "campaign"]
    campaign_ads = {d["ad_id"] for d in campaign}
    budget = F(str(r["budget_usd"]))
    balance = F(str(row["unallocated_budget_usd"]))

    # ---------------- evidence and citations
    visible = {r["case_id"], r["campaign_id"]}
    for d in lines:
        visible.update([d["delivery_id"], d["scope_id"], d["ad_id"]])
        visible.update(x["report_id"] for x in d["outcomes"] + d["secondaries"])
        visible.update(x["comparison_id"] for x in d["arms"])
        visible.update(x["segment_report_id"] for x in d["segments"])
        visible.update(x["limit_id"] for x in d["limits"])
    refs = {x["source_id"]: x["detail"] for x in row["evidence_refs_json"]}
    flag(all(v for v in refs.values()), "empty evidence detail")
    flag(not (set(refs) & future), "future record cited")
    flag(set(refs) <= visible, "reference coverage")
    flag(r["campaign_id"] in refs and {d["delivery_id"] for d in lines} <= set(refs), "reference coverage")
    records = {}
    for d in lines:
        for x in d["outcomes"]:
            records[x["report_id"]] = ("outcome", d, x)
        for x in d["secondaries"]:
            records[x["report_id"]] = ("secondary", d, x)
        for x in d["limits"]:
            records[x["limit_id"]] = ("limit", d, x)
        for x in d["segments"]:
            records[x["segment_report_id"]] = ("segment", d, x)
        records[d["delivery_id"]] = ("delivery", d, d)
    for sid, detail in refs.items():
        if sid not in records:
            continue
        kind, d, x = records[sid]
        if kind == "outcome":
            want = "pending" if x["count"] is None else str(x["count"])
            flag(x["delivery_id"] in detail and re.search(rf"{re.escape(x['event'])}: {want}\b", detail), "evidence detail contradicts record")
        elif kind == "secondary":
            want = f"{'pending' if x['numerator'] is None else x['numerator']}/{x['denominator']}"
            flag(x["delivery_id"] in detail and want in detail, "evidence detail contradicts record")
        elif kind == "delivery":
            nums = [F(v.replace(",", "")) for v in re.findall(r"\d[\d,]*(?:\.\d+)?", detail.split(":", 1)[-1])]
            flag(
                F(str(d["spend_usd"])) in nums and d["impressions"] in nums and d["clicks"] in nums and d["ad_id"] in detail,
                "evidence detail contradicts record",
            )
        elif kind == "limit" and x["max_spend_usd"] is not None:
            m = re.search(r"Cap \$(\d+(?:\.\d+)?)", detail)
            flag(m is None or F(m[1]) == F(str(x["max_spend_usd"])), "evidence detail contradicts record")
        elif kind == "segment":
            flag(f"{x['segment_start_ms']}–{x['segment_end_ms']}ms" in detail, "evidence detail contradicts record")

    # ---------------- trace consistency
    traced = [i for t in trace for i in t["deliveries"]]
    flag(sorted(traced) == sorted(by_id), "trace coverage")

    # ---------------- metrics recomputed from records
    groups = defaultdict(list)
    for d in campaign:
        groups[d["scope_id"], d["ad_id"]].append(d)
    rows_by_key = defaultdict(list)
    for m in row["decision_metrics_json"]:
        rows_by_key[m["scope"]["scope_id"], m["ad_variant_id"]].append(m)
    flag(set(rows_by_key) == set(groups), "metric coverage")
    facts = {}
    for key, ds in groups.items():
        options = [ds] + ([[d] for d in ds] if len(ds) > 1 else [])
        for m in rows_by_key.get(key, []):
            match = next((g for g in options if close(m["spend_usd"], sum(F(str(d["spend_usd"])) for d in g), 0.01)), None)
            if match is None:
                flag(False, "historical spend")
                continue
            f = group_metrics(match, r)
            facts.setdefault(key, f)
            p, s = m["primary"], m["secondary"]
            flag(p["name"] == r["objective"] and s["name"] == r["secondary_metric"], "objective binding")
            flag(m["qualifying_outcomes"] == f["n"], "qualifying count")
            if r["objective"] == "cost_per_outcome" and p["status"] != "projected":
                flag(close(p["value"], f["spend"] / f["n"] if f["n"] else None), "cost per outcome")
            if r["objective"] == "max_confirmed_outcomes":
                want = p.get("projected_outcomes") if p["status"] == "projected" else f["n"]
                flag(close(p["value"], want), "outcome count")
            if p["status"] == "projected":
                lim = next((x for d in match for x in d["limits"]), None)
                price = F(str(lim["max_spend_usd"])) if lim and lim["max_spend_usd"] is not None else None
                if price and f["n"]:
                    flag(p.get("projected_outcomes") == int(price * f["n"] // f["spend"]), "whole outcomes")
            if r["objective"] == "net_value" and f["n"] and p.get("value") is not None:
                count = p.get("projected_outcomes", f["n"])
                basis = F(str(p.get("booking_usd", f["spend"])))
                net = count * (F(str(p["contribution_usd"])) - F(str(r["incentive_cost_usd"] or 0))) - basis
                flag(close(p["value"], net), "net contribution")
            if s["status"] == "partial_window":
                bounds = audit_bounds(q, r)
                flag(
                    bounds is not None
                    and close(s["worst_case_pct"], bounds[1])
                    and close(s["best_case_pct"], bounds[0])
                    and s["meets_limit"] == (bounds[1] <= F(r["secondary_limit_pct"])),
                    "partial window bounds",
                )
            elif f["rate"] is not None:
                flag(close(s["value"], f["rate"]), "secondary ratio")
                flag(s["meets_limit"] == f["meets"], "secondary decision")
            else:
                flag(s["value"] is None and s["meets_limit"] is None, "pending distinction")

    # ---------------- obligations reconstructed from text
    binding, vague = ceilings(r, campaign_ads)
    floor = floor_rule(q)
    zeros = zero_rules(q, sorted({x["metric"] for d in lines for x in d["secondaries"]}))
    single = single_rule(q)
    options, local = option_legs(q)
    menu = len(options) >= 2

    # ---------------- allocations
    spent = Counter()
    by_ad = Counter()
    seen = set()
    funded = {}
    for a in row["allocations_json"]:
        key = (a["scope"]["scope_id"], a["ad_variant_id"])
        usd = F(str(a["allocation_usd"]))
        flag(key not in seen and usd > 0, "duplicate or nonpositive allocation")
        seen.add(key)
        funded[key] = usd
        ds = groups.get(key)
        if not ds:
            flag(False, "unknown allocation")
            continue
        d = ds[0]
        flag(d["eligible"] == 1 and d["campaign_id"] == r["campaign_id"], "ineligible")
        spent[d["scope_id"]] += usd
        by_ad[d["ad_id"]] += usd
        flag(d["scope_cap"] is None or spent[d["scope_id"]] <= F(str(d["scope_cap"])), "scope cap")
        lim = next((x for x in d["limits"]), None)
        if lim:
            flag(lim["limit_id"] in refs, "limit source")
            flag(lim["remaining_capacity"] != 0, "zero capacity")
            if lim["max_spend_usd"] is not None:
                flag(usd <= F(str(lim["max_spend_usd"])), "ad cap")
                if re.search(r"indivisible|full \$|no partial", lim["reason"], re.I):
                    flag(usd == F(str(lim["max_spend_usd"])), "partial block")
        f = facts.get(key) or group_metrics(ds, r)
        if not menu:
            partial = [m for m in rows_by_key.get(key, []) if m["secondary"]["status"] == "partial_window"]
            bounds = audit_bounds(q, r) if partial else None
            within = bool(bounds) and bounds[1] <= F(r["secondary_limit_pct"])
            flag(bool(f["n"]) and (f["meets"] is True or within), "unsupported spend")
            if floor:
                flag((f["n"] or 0) >= floor, "minimum outcomes")
            for metric in zeros:
                rec = next((x for x in d["secondaries"] if x["metric"] == metric), None)
                flag(settled(rec, "numerator", cut) and rec["numerator"] == 0, "zero tolerance")
            if r["objective"] == "net_value":
                m = rows_by_key[key][0]
                flag((m["primary"].get("value") or 0) > 0, "negative contribution")
    total = sum(funded.values(), F(0))
    flag(balance >= 0 and abs(total + balance - budget) < F(1, 200), "budget")
    for ads, cap in binding.items():
        flag(sum(by_ad[a] for a in ads) <= cap, "shared ceiling")
    for s, ads in vague:
        flag(not any(by_ad[a] for a in ads), "unverified spend constraint")
    if single:
        flag(len(row["allocations_json"]) <= 1, "single purchase")
    if menu:
        verify_menu(r, options, local, row, groups, flag)
    else:
        verify_optimality(r, row, trace, groups, facts, funded, binding, floor, zeros, single, balance, flag)

    # ---------------- comparisons
    tests = defaultdict(lambda: defaultdict(set))
    for d in lines:
        for a in d["arms"]:
            tests[a["comparison_id"]][a["arm_id"]].add(d["delivery_id"])
    analyzed = [c for c in row["comparisons_json"] if c["status"] == "analyzed"]
    for c in row["comparisons_json"]:
        flag(len(c["arms"]) >= 2 and c["varied"] and c["held_fixed"], "comparison design")
    for c in analyzed:
        arms = tests.get(c["comparison_id"])
        if not arms:
            flag(False, "unknown comparison")
            continue
        flag(set(c["arms"]) == set(arms), "arm coverage")
        verify_finding(c, arms, by_id, r, flag)
    flag(set(tests) <= {c["comparison_id"] for c in analyzed}, "missing comparison")
    notes = " ".join(x["reason"] for d in lines for x in d["limits"])
    for c in row["comparisons_json"]:
        if c["status"] == "proposed":
            verify_proposal(c, r, q, notes, balance, flag)

    # ---------------- creative
    verify_creative(row, r, lines, by_id, campaign_ads, funded, flag, raw)
    for t in trace:
        obs = t.get("perception") or {}
        d = by_id.get(t["deliveries"][0])
        if not d:
            continue
        ts = obs.get("timestamp_ms")
        if d["segments"]:
            flag(ts is not None and any(s["segment_start_ms"] <= ts < s["segment_end_ms"] for s in d["segments"]), "frame outside playback")
        if d["media_path"] and not obs.get("samples"):
            flag(False, "unsampled media")
        if not obs.get("eligible", True) and (d["scope_id"], d["ad_id"]) in funded:
            flag(False, "creative clearance")
        if obs.get("criterion") and obs.get("eligible") and obs.get("margin_from_best", 0) > 0:
            flag(False, "creative ranking")
        if (strategy := t.get("strategy", {})).get("brief_evidence") and strategy["brief_evidence"] not in raw.brief(r["campaign_id"]):
            flag(False, "unverified brief quote")
    if "currently approved cue" in q and row["allocations_json"]:
        flag(any(x["status"] == "proposed" for x in row["comparisons_json"]), "missing controlled follow-up")
        flag(
            any(x["ad_variant_id"] == a["ad_variant_id"] for x in row["creative_recommendations_json"] for a in row["allocations_json"]),
            "creative coverage",
        )

    # ---------------- rationale and claims
    verify_rationale(row, r, facts, groups, by_id, flag)

    return (
        errors,
        f"{len(lines)} deliveries, {len(row['decision_metrics_json'])} metric rows, {len(refs)} references, "
        f"${float(total):g} booked, ${float(balance):g} open",
    )


def audit_bounds(q, r):
    size = re.search(r"(\d+)-(?:\w+ )?cohort|denominator stays (\d+)", q)
    pending = re.search(r"\b(\w+) (?:are|is) (?:unresolved|pending)", q)
    each = re.search(r"at most (\w+) misroute", q)
    seen = re.search(r"records (\d+) misroutes?", q)
    if not (size and pending and seen):
        return None
    n = int(next(g for g in size.groups() if g))
    try:
        k = count_word(pending[1]) * (count_word(each[1]) if each else 1)
    except (KeyError, ValueError):
        return None
    low = int(seen[1])
    return F(100 * low, n), F(100 * (low + k), n)


def verify_menu(r, options, local, row, groups, flag):
    complete = all(all({"inst", "un"} <= set(leg) for leg in o) for o in options)
    if not complete:
        flag(not row["allocations_json"], "unverified fixed options")
        return
    budget = F(str(r["budget_usd"]))
    limit = F(r["secondary_limit_pct"])
    rooms = {}
    for (sid, ad), ds in groups.items():
        d = ds[0]
        if d["eligible"] != 1:
            continue
        caps = [F(str(x)) for x in [d["scope_cap"]] + [l["max_spend_usd"] for l in d["limits"][:1]] if x is not None]
        rooms[ad, (d["region"] or "").lower()] = min(caps) if caps else budget
    best, best_key = {}, None
    for k in range(1, len(options) + 1):
        for combo in combinations(options, k):
            legs = [leg for o in combo for leg in o]
            if len({leg["ad"] for leg in legs}) != len(legs):
                continue
            if sum(leg["price"] for leg in legs) > budget:
                continue
            ok = True
            for leg in legs:
                room = next((v for (ad, reg), v in rooms.items() if ad == leg["ad"] and (leg["market"].lower() in reg or reg in leg["market"].lower())), None)
                ok &= room is not None and leg["price"] <= room
            if not ok:
                continue
            if sum(l["un"] for l in legs) * 100 > limit * sum(l["inst"] for l in legs):
                continue
            if local is not None and any(l["un"] * 100 > local * l["inst"] for l in legs):
                continue
            key = (sum(l["n"] for l in legs), -sum(l["price"] for l in legs))
            if best_key is None or key > best_key:
                best_key, best = key, {l["ad"]: l["price"] for l in legs}
    got = {a["ad_variant_id"]: F(str(a["allocation_usd"])) for a in row["allocations_json"]}
    flag(got == best, "fixed option choice")


def verify_optimality(r, row, trace, groups, facts, funded, binding, floor, zeros, single, balance, flag):
    """Residual budget must be explained; cheaper feasible options come first."""
    cut = r["as_of"]
    claims = {}
    for t in trace:
        for did in t["deliveries"]:
            claims[did] = t.get("reason", [])
    budget = F(str(r["budget_usd"]))
    feasible = {}
    for key, ds in groups.items():
        d = ds[0]
        f = facts.get(key) or group_metrics(ds, r)
        reasons = []
        if d["eligible"] != 1 or d["campaign_id"] != r["campaign_id"]:
            reasons.append("outside")
        if not f["n"]:
            reasons.append("count")
        if f["meets"] is not True:
            reasons.append("secondary")
        if floor and (f["n"] or 0) < floor:
            reasons.append("floor")
        for metric in zeros:
            rec = next((x for x in d["secondaries"] if x["metric"] == metric), None)
            if not (settled(rec, "numerator", cut) and rec["numerator"] == 0):
                reasons.append("zero")
        lim = d["limits"][0] if d["limits"] else None
        room = budget
        if d["scope_cap"] is not None:
            room = min(room, F(str(d["scope_cap"])))
        if lim and lim["max_spend_usd"] is not None:
            room = min(room, F(str(lim["max_spend_usd"])))
        if lim and lim["remaining_capacity"] == 0:
            room = F(0)
        whole = bool(lim and re.search(r"indivisible|full \$|no partial", lim["reason"], re.I))
        if r["objective"] == "net_value" and f["n"]:
            m = next(iter(row_metric(row, key)), None)
            if m and (m["primary"].get("value") or 0) <= 0:
                reasons.append("value")
        claimed = [z for i in (x["delivery_id"] for x in ds) for z in claims.get(i, [])]
        feasible[key] = dict(f=f, reasons=reasons, room=room, whole=whole, claimed=claimed, ds=ds)
        # Rejection reasons that the records can check must match the records.
        for z in claimed:
            if z.startswith("secondary") and f["meets"] is True:
                flag(False, "rejection contradicts evidence")
            if z == "outside approved inventory" and d["eligible"] == 1 and d["campaign_id"] == r["campaign_id"]:
                flag(False, "rejection contradicts evidence")
            if z.startswith("need ") and floor and (f["n"] or 0) >= floor and f["n"]:
                flag(False, "rejection contradicts evidence")
    used_scope = Counter()
    for (sid, _), usd in funded.items():
        used_scope[sid] += usd

    def value_of(key, amount):
        """Objective value of spending `amount` on `key`, from records and signed terms."""
        x = feasible[key]
        f = x["f"]
        if not f["n"]:
            return None
        metric = next(iter(row_metric(row, key)), None)
        if x["whole"]:
            if metric is None:
                return None
            p = metric["primary"]
            return p.get("value") if r["objective"] == "net_value" else p.get("projected_outcomes")
        if r["objective"] == "net_value":
            if metric is None or metric["primary"].get("value") is None:
                return None
            return F(str(metric["primary"]["value"])) / f["spend"] * amount
        return F(f["n"]) / f["spend"] * amount

    open_keys = [k for k, x in feasible.items() if not x["reasons"] and not x["claimed"]]
    if (single or any(feasible[k]["whole"] for k in funded if k in feasible)) and open_keys:
        best = None
        for k in open_keys:
            x = feasible[k]
            amount = x["room"] if x["whole"] else min(x["room"], budget)
            for ads, cap in binding.items():
                if x["ds"][0]["ad_id"] in ads and not x["whole"]:
                    amount = min(amount, cap)
            if amount > budget or amount <= 0:
                continue
            v = value_of(k, amount)
            if v is not None and (r["objective"] != "net_value" or v > 0) and (best is None or v > best[0]):
                best = (v, k)
        got = [value_of(k, usd) for k, usd in funded.items() if k in feasible]
        if best and single:
            flag(len(funded) == 1 and got and got[0] is not None and got[0] >= best[0] - F(1, 100), "suboptimal single purchase")
        if best and not funded:
            flag(False, "unjustified hold")
    if single:
        return
    for key, x in feasible.items():
        if balance < F(1, 100):
            break
        if x["reasons"]:
            continue
        if x["claimed"]:
            continue  # an unverifiable reason (creative clearance, review) withholds it
        have = funded.get(key, F(0))
        d = x["ds"][0]
        room = x["room"] - have
        if d["scope_cap"] is not None:
            room = min(room, F(str(d["scope_cap"])) - used_scope[d["scope_id"]])
        for ads, cap in binding.items():
            if d["ad_id"] in ads:
                room = min(room, cap - sum(v for (s, a), v in funded.items() if a in ads))
        if x["whole"]:
            if have == 0 and x["room"] <= balance and room >= x["room"]:
                flag(False, "unjustified underallocation")
        elif room >= F(1, 100):
            flag(False, "unjustified underallocation")
    def spare(key):
        d = feasible[key]["ds"][0]
        room = feasible[key]["room"] - funded.get(key, F(0))
        if d["scope_cap"] is not None:
            room = min(room, F(str(d["scope_cap"])) - used_scope[d["scope_id"]])
        for ads, cap in binding.items():
            if d["ad_id"] in ads:
                room = min(room, cap - sum(v for (s, a), v in funded.items() if a in ads))
        return room

    if r["objective"] == "net_value":
        ranked_nv = [k for k, x in feasible.items() if not x["reasons"] and not x["claimed"] and not x["whole"]]
        for a in ranked_nv:
            for b in ranked_nv:
                va, vb = value_of(a, F(1)), value_of(b, F(1))
                if va is not None and vb is not None and va > vb and funded.get(b) and spare(a) >= F(1, 100):
                    flag(False, "suboptimal ranking")
    if r["objective"] in ("cost_per_outcome", "max_confirmed_outcomes"):
        ranked = [k for k, x in feasible.items() if not x["reasons"] and not x["claimed"] and x["f"]["n"]]

        def pools(key):
            d = feasible[key]["ds"][0]
            out = {("scope", d["scope_id"])} if d["scope_cap"] is not None else set()
            out |= {("ceiling", ads) for ads in binding if d["ad_id"] in ads}
            return out

        for a in ranked:
            for b in ranked:
                fa, fb = feasible[a]["f"], feasible[b]["f"]
                if not (fa["spend"] / fa["n"] < fb["spend"] / fb["n"] and funded.get(b) and not feasible[a]["whole"]):
                    continue
                own = feasible[a]["room"] - funded.get(a, F(0))
                shared = pools(a) & pools(b)
                if (own >= F(1, 100) and shared) or spare(a) >= F(1, 100):
                    flag(False, "suboptimal ranking")


def row_metric(row, key):
    return [m for m in row["decision_metrics_json"] if (m["scope"]["scope_id"], m["ad_variant_id"]) == key]


def verify_finding(c, arms, by_id, r, flag):
    text = c.get("finding", "")
    labels = sorted(arms)
    for arm in labels:
        flag(arm in text, "arm coverage")
    for m in re.finditer(r"\b(arm_\w+) \(((?:delivery_\d+(?:, )?)+)", text):
        arm, ids = m[1], set(re.findall(r"delivery_\d+", m[2]))
        flag(arm in arms and ids == arms[arm], "arm to delivery mapping")
    pieces = re.split(r"(?=\barm_\w+ \()", text)
    for piece in pieces:
        head = re.match(r"(arm_\w+) \(", piece)
        if not head or head[1] not in arms:
            continue
        ds = [by_id[i] for i in arms[head[1]] if i in by_id]
        stated = list(re.finditer(r"(ad_\d+) in ([^:]+?): \$([\d,.]+) for (\w+) outcomes", piece))
        for ad in {d["ad_id"] for d in ds}:
            mine = [d for d in ds if d["ad_id"] == ad]
            truth = [group_metrics(mine, r)] + [group_metrics([d], r) for d in mine]
            ok = any(
                s[1] == ad
                and any(close(F(s[3].replace(",", "")), g["spend"], 0.01) and s[4] == (str(g["n"]) if g["n"] is not None else "unconfirmed") for g in truth)
                for s in stated
            )
            flag(ok, "comparison misstates results")
        for s in stated:
            flag(s[1] in {d["ad_id"] for d in ds}, "comparison misstates results")
    flag(not CAUSAL.search(unquoted(text)) or controlled(c), "unsupported causal claim")


def controlled(c):
    varied = [v for v in c.get("varied", []) if not v.startswith("arm_")]
    return len(varied) == 1 and "randomized" in c.get("finding", "").lower()


def verify_proposal(c, r, q, notes, balance, flag):
    rule = c.get("decision_rule", "")
    flag(
        (r["objective"] in rule or r["success_event"].replace("_", " ") in rule)
        and r["secondary_metric"] in rule
        and re.search(rf"\b{re.escape(str(r['secondary_limit_pct']))}\b", rule)
        and re.search(r"settle", rule),
        "decision rule",
    )
    fixed = " ".join(c.get("held_fixed", [])).lower()
    flag(
        re.search(r"audience|cohort|users|eligible", fixed) and re.search(r"placement|slot|channel", fixed) and re.search(r"spend|budget|media", fixed),
        "missing controls",
    )
    flag(len(c.get("varied", [])) == 1, "more than one change")
    variation = " ".join(c.get("varied", [])).lower()
    if re.search(r"\b(?:larger|tighter|closer|bigger|enlarged) (?:product )?(?:crop|close[- ]?up)", q, re.I):
        flag(re.search(r"crop|zoom|enlarge", variation) and "caption" in fixed, "crop hypothesis not isolated")
    if re.search(r"\b(single|one)[ -]\w+ (framing|composition|shot)", q, re.I):
        flag(re.search(r"\b(one|single)\b", variation) and re.search(r"two|multiple", variation) and "scale" in fixed, "count hypothesis not isolated")
    for cue, required in [(r"cost.ownership example", r"cost|ownership"), (r"leading with compatibility", r"compatib|model"),
                          (r"size cue earlier", r"size|fit"), (r"clearer booking cue", r"book|reserv")]:
        if re.search(cue, q, re.I):
            flag(re.search(required, variation), "proposal misses requested change")
    if "estimated_cost_usd" not in c:
        return
    flag(close(c["available_for_test_usd"], balance, 0.01) and c["fits_budget"] == (F(str(c["estimated_cost_usd"])) <= balance), "test balance")
    alts = c.get("alternatives") or []
    if not alts:
        want = pricing(q + " " + notes)
        flag(want is not None and F(str(c["estimated_cost_usd"])) == want, "test cost")
        return
    top = next((x for x in alts if x.get("slot") == c.get("slot")), None)
    flag(top is not None and all(c.get(k) == top.get(k) for k in top), "test summary disagrees with slot terms")
    days_after = re.search(r"allow (\w+) (?:more |additional )?days? after delivery", notes, re.I)
    review = count_word(days_after[1]) if days_after else None
    for x in alts:
        name = x["slot"]
        s = next((s for s in split(notes) if s.startswith(name + " costs ")), None)
        if s:
            cost = F(re.search(r"costs \$(\d+(?:\.\d+)?)", s)[1])
            need = int(re.search(r"(?:needs|requires) (\d+)", s)[1])
            have = re.search(r"(?:has|with) (\d+) (?:approved unique users |eligible )?(?:available )?per arm|(\d+) approved unique users per arm", s)
            have = int(next(g for g in have.groups() if g))
            daily = re.search(r"(?:delivers|deliver) (\d+) per arm per day", s)
            daily = int(daily[1])
        else:
            cost = pricing(notes)
            need_m = re.search(r"(?:must book|takes|needs) (\d+)[^.]*?per arm", notes)
            have_m = re.search(r"(?:with|has) (\d+) available per arm", notes)
            daily_m = re.search(r"(\d+) assigned per arm per day|assign (\d+) per arm each day", notes)
            if not (cost and need_m and have_m and daily_m):
                flag(False, "test terms unverifiable")
                continue
            need, have = int(need_m[1]), int(have_m[1])
            daily = int(next(g for g in daily_m.groups() if g))
        flag(F(str(x["estimated_cost_usd"])) == cost, "test cost")
        flag(x["required_per_arm"] == need and x["available_per_arm"] == have and x["fits_roster"] == (need <= have), "test sample")
        days = ceil(need / daily)
        result = date.fromisoformat(x["start_date"]) + timedelta(days=days + (review if review is not None else x["review_days"]))
        flag(x["delivery_days"] == days and str(result) == x["result_date"] and x["fits_deadline"] == (x["result_date"] <= x["deadline"]), "test timeline")
        dl = re.search(r"by (?:the )?([A-Z][a-z]+ \d{1,2})|([A-Z][a-z]+ \d{1,2}) (?:readout|review|result)|review is on ([A-Z][a-z]+ \d{1,2})", q)
        if dl:
            flag(x["deadline"] == when(next(g for g in dl.groups() if g), r["as_of"]), "test deadline")


def verify_creative(row, r, lines, by_id, campaign_ads, funded, flag, raw):
    ads = {d["ad_id"]: d for d in lines}
    requirement_text = r["question"] + " " + " ".join(x["reason"] for d in lines for x in d["limits"])
    funded_ads = {a for _, a in funded}
    for cr in row["creative_recommendations_json"]:
        ad = cr.get("ad_variant_id")
        d = ads.get(ad)
        ref = cr.get("reference") or ""
        if ad is not None and d is None:
            flag(False, "creative for unknown ad")
            continue
        if d is None:
            flag(bool(ref.strip()) and bool((cr.get("proposed_change") or "").strip()), "ungrounded creative recommendation")
            continue
        flag(bool((cr.get("proposed_change") or "").strip()), "creative citation")
        anchors = 0
        for m in re.finditer(r"frame (\d+(?:\.\d+)?)s", ref + " " + cr.get("proposed_change", "")):
            t = float(m[1]) * 1000
            segs = [s for x in lines if x["ad_id"] == ad for s in x["segments"]]
            if segs:
                ok = any(s["segment_start_ms"] <= t < s["segment_end_ms"] for s in segs)
            else:
                files = [raw.root / p for p in (d["media_path"] or "").splitlines() if p.endswith(".mp4")]
                dur = media_seconds(files[0]) if files else None
                ok = dur is not None and t <= dur * 1000
            flag(ok, "creative timestamp outside served media")
            anchors += ok
        m = re.search(r"image (\d+) of (\d+)", ref)
        if m:
            n = len((d["media_path"] or "").splitlines())
            flag(int(m[2]) == n and 1 <= int(m[1]) <= n, "creative image reference")
            anchors += 1
        for quote in re.findall(r"Copy “([^”]{8,})”", ref):
            flag(quote.rstrip(".… ")[:60] in (d["ad_copy"] or ""), "creative copy quote")
            anchors += 1
        for quote in re.findall(r"Client requirement “([^”]{8,})”", ref):
            flag(quote.strip()[:80] in requirement_text, "creative requirement quote")
            anchors += 1
        if "caption without attached media" in ref and not d["media_path"]:
            anchors += 1
        if re.search(r"\d{2}:\d{2}|\d+(?:\.\d+)?–\d+(?:\.\d+)?s", ref):
            anchors += 1
        flag(anchors > 0, "ungrounded creative recommendation")
        if (cr.get("proposed_change") or "").startswith("Keep the approved presentation"):
            flag(ad in funded_ads, "keep advice for unfunded ad")


def allowed_percents(row, r, facts, lines):
    vals = {F(str(r["secondary_limit_pct"] or 0))}
    vals.update(F(x) for x in PCT.findall(r["question"]))
    for d in lines:
        for x in d["limits"]:
            vals.update(F(v) for v in PCT.findall(x["reason"]))
        for s in d["secondaries"]:
            if s["numerator"] is not None and s["denominator"]:
                vals.add(F(100 * s["numerator"], s["denominator"]))
    for f in facts.values():
        if f["rate"] is not None:
            vals.add(f["rate"])
    for m in row["decision_metrics_json"]:
        s = m["secondary"]
        for k in ("value", "best_case_pct", "worst_case_pct", "limit"):
            if isinstance(s.get(k), (int, float)):
                vals.add(F(str(s[k])))
        if "forecast" in m:
            pass
    fs = [m["forecast"] for m in row["decision_metrics_json"] if "forecast" in m]
    if fs and sum(f["installs"] for f in fs):
        vals.add(F(100 * sum(f["uninstalls"] for f in fs), sum(f["installs"] for f in fs)))
    return vals


def unquoted(text):
    """Quoted spans are citations of creative or client text, not claims."""
    return re.sub(r"“[^”]*”|\"[^\"]*\"", " ", text)


def verify_rationale(row, r, facts, groups, by_id, flag):
    text = row["rationale"]
    stated = sorted(F(m) for m in re.findall(r"Allocate \$(\d+(?:\.\d+)?)\.", text))
    actual = sorted(F(str(a["allocation_usd"])) for a in row["allocations_json"])
    if stated:
        flag(stated == actual, "rationale contradicts allocation")
    left = re.search(r"Leave \$(\d+(?:\.\d+)?) open", text)
    if left:
        flag(F(left[1]) == F(str(row["unallocated_budget_usd"])), "rationale contradicts balance")
    flag(("Hold the rollout" in text) == (not row["allocations_json"]) or "Hold the rollout" not in text, "rationale contradicts allocation")
    labels = {True: "pass", False: "fail", None: "unresolved"}
    for m in re.finditer(r"(ad_\d+) in ([^:]+?): \$([\d,.]+) for (\w+) outcomes,.*?\((pass|fail|unresolved)\)", text):
        rows = [x for x in row["decision_metrics_json"] if x["ad_variant_id"] == m[1] and close(x["spend_usd"], F(m[3].replace(",", "")), 0.01)]
        flag(bool(rows) and any(labels[x["secondary"]["meets_limit"]] == m[5] for x in rows), "rationale contradicts metrics")
    lines = [d for ds in groups.values() for d in ds] + [d for d in by_id.values() if d["ad_source"] != "campaign"]
    allowed = allowed_percents(row, r, facts, lines)
    findings = unquoted(" ".join(c.get("finding", "") for c in row["comparisons_json"]))
    for blob, label in ((unquoted(text), "unsupported figure in rationale"), (findings, "unsupported figure in finding")):
        for v in PCT.findall(blob):
            x = F(v)
            flag(any(abs(x - a) <= F(6, 1000) or abs(x - round(a)) == 0 or abs(x - round(a, 1)) < F(6, 100) for a in allowed), label)
    flag(not CAUSAL.search(unquoted(text)), "unsupported causal claim")

"""Loopback-only interactive API. All batch release inputs remain immutable."""

import csv
import io
import json
import re
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

import providers
from data import (
    HERE,
    Input,
    Scenario,
    calculate,
    connect,
    load,
    overview,
    parse_upload,
    save,
    validate,
)
from media import analyze

app = FastAPI(title="AdVerdict Studio", version="3.0")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])


@app.middleware("http")
async def local_only(request: Request, call_next):
    if request.method != "GET":
        origin = request.headers.get("origin")
        if origin and origin != "http://" + request.headers["host"]:
            return JSONResponse({"detail": "Local origin required"}, 403)
        if int(request.headers.get("content-length", 0)) > 34000000:
            return JSONResponse({"detail": "Maximum upload 32 MB."}, 413)
    return await call_next(request)


@app.exception_handler(ValueError)
async def invalid(request, exc):
    return JSONResponse({"detail": str(exc)}, 422)


@app.exception_handler(RequestValidationError)
async def validation(request, exc):
    return JSONResponse(
        {"detail": "; ".join(str(e["loc"][-1]) + " " + e["msg"] for e in exc.errors())}, 422
    )


@app.exception_handler(KeyError)
async def missing(request, exc):
    return JSONResponse({"detail": "Request or input field not found."}, 404)


@app.get("/api/engine")
def engine_version():
    return {"engine":"local-multimodal"}

@app.get("/api/versions")
def versions():
    with closing(connect()) as db:
        return [
            dict(r) for r in db.execute("SELECT id,label,created FROM versions ORDER BY id DESC")
        ]


@app.get("/api/overview/{version}")
def overview_api(version: int):
    return list(overview(version))


@app.get("/api/plan/{version}/{key}")
def decision(version: int, key: str):
    return calculate(version, key)


@app.post("/api/plan/{version}/{key}")
def simulate(version: int, key: str, params: Scenario):
    return calculate(version, key, params)


@app.post("/api/evaluate/{version}")
def evaluate(version: int):
    cases = list(overview(version))
    failures = []
    verified = 0
    groups = load(version) if version else None
    from data import BASE, sandbox

    expected = {}
    if not version:
        with (BASE / "output.csv").open(encoding="utf8", newline="") as f:
            expected = {r["case_id"]: r for r in csv.DictReader(f)}

    for c in cases:
        out = sandbox(groups[c["id"]]) if groups else calculate(0, c["id"])
        if expected:
            for field, original in expected[c["id"]].items():
                if field.endswith("_json") and json.loads(original) != out[field]:
                    out["issues"].append(field + " differs from scored batch")
                if field == "rationale" and original != out[field]:
                    out["issues"].append("rationale differs from scored batch")
        if out["issues"] or c["left"] != out["unallocated_budget_usd"]:
            failures.append(dict(id=c["id"], issues=out["issues"] or ["balance changed"]))
        else:
            verified += 1
    return dict(verified=verified, total=len(cases), failures=failures)


@app.get("/api/template")
def template():
    return Response(
        (HERE / "example.csv").read_bytes(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="campaigns.csv"'},
    )


@app.get("/api/export/{version}")
def export(version: int):
    stream = io.StringIO()
    w = csv.DictWriter(stream, fieldnames=[f.alias or k for k, f in Input.model_fields.items()])
    w.writeheader()
    for rows in load(version).values():
        w.writerows(rows)
    return Response(
        stream.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="version-{version}.csv"'},
    )


@app.post("/api/upload")
def upload(file: UploadFile = File(...)):
    blob = file.file.read(5000001)
    if len(blob) > 5000000:
        raise ValueError("Maximum dataset size 5 MB.")
    try:
        groups = parse_upload(file.filename or "", blob)
    except (sqlite3.Error, UnicodeError, csv.Error):
        raise ValueError("Unreadable database or UTF-8 CSV.") from None
    return {"id": save(file.filename, groups), "count": len(groups)}


class Edit(BaseModel):
    version: int = Field(ge=0)
    rows: list[Input] = Field(min_length=1, max_length=5000)
    label: str = Field(min_length=1, max_length=90)


@app.get("/api/rows/{version}/{key}")
def rows(version: int, key: str):
    return load(version)[key]


@app.post("/api/update")
def update(edit: Edit):
    groups = load(edit.version) if edit.version else {}
    groups.update(validate([r.model_dump(mode="json", by_alias=True) for r in edit.rows]))
    if len(groups) > 1000 or sum(map(len, groups.values())) > 5000:
        raise ValueError("Workspace limit is 1000 requests and 5000 placements.")
    return {"id": save(edit.label, groups)}


@app.get("/api/settings")
def get_settings():
    return providers.settings()


@app.post("/api/settings")
def settings(c: providers.Settings):
    return providers.configure(c)


@app.post("/api/probe")
def probe(service: str = ""):
    if service == "SerpAPI":
        _, left = providers.serp_account()
        return {"message": f"SerpAPI · {left} free searches remaining"}
    log = []
    if not providers.generate("Return exactly: Connected", only=service, log=log):
        raise ValueError(
            "No connection. Check the saved service, key, quota or model availability."
        )
    return {"message": log[-1] + " connected"}


class Query(BaseModel):
    text: str = Field(min_length=1, max_length=1500)
    online: bool = False


@app.post("/api/research")
def research(q: Query):
    if not q.online:
        raise ValueError("Confirm external research.")
    return providers.search(q.text)


@app.post("/api/creative")
def creative(file: UploadFile = File(...), online: bool = False, cloud_audio: bool = False):
    blob = file.file.read(32000001)
    if len(blob) > 32000000:
        raise ValueError("Maximum creative size 32 MB.")
    try:
        return analyze(blob, Path(file.filename or "").suffix.lower(), online, cloud_audio)
    except (subprocess.SubprocessError, OSError, StopIteration, KeyError):
        raise ValueError(
            "Could not decode this file. Check the audio or video format and FFmpeg."
        ) from None


def local_route(text):
    if re.search(r"hold|stop spending|unfunded|وقف|بدون تمويل", text, re.I):
        return {"tool": "holds"}
    match = re.search(r"(?:budget|ميزاني[ةه]|\$)[^\d]{0,20}(\d+(?:\.\d+)?)", text, re.I)
    limit = re.search(r"(?:limit|ceiling|حد|نسبة)[^\d]{0,20}(\d+(?:\.\d+)?)", text, re.I)
    minimum = re.search(r"(?:at least|minimum|على الأقل)[^\d]{0,20}(\d+)", text, re.I)
    if match or limit or minimum:
        args = {"tool": "simulate"}
        if match:
            args["budget"] = float(match[1])
        if limit:
            args["limit"] = float(limit[1])
        if minimum:
            args["minimum"] = int(minimum[1])
        return args
    if re.search("compar|experiment|تجرب|قارن", text, re.I):
        return {"tool": "compare"}
    if re.search("brief|موجز", text, re.I):
        return {"tool": "brief"}
    if re.search("evidence|دليل|مصدر", text, re.I):
        return {"tool": "evidence"}
    if re.search("replay|verify|تحقق", text, re.I):
        return {"tool": "verify"}
    return {"tool": "explain"}


@app.post("/api/copilot/{version}/{key}")
def chat(version: int, key: str, q: Query):
    log = []
    route = local_route(q.text)
    if q.online:
        answer = (
            providers.generate(
                'Choose exactly one read-only tool for this user question. Return only JSON {"tool":"explain|simulate|holds|evidence|brief|compare|verify","budget":number,"limit":number,"minimum":integer}. Omit unspecified numeric fields. Question: '
                + q.text,
                log=log,
            )
            or "{}"
        )
        try:
            candidate = json.loads(answer.strip().removeprefix("```json").removesuffix("```"))
            if isinstance(candidate, dict) and candidate.get("tool") in (
                "explain",
                "simulate",
                "holds",
                "evidence",
                "brief",
                "compare",
                "verify",
            ):
                route = candidate
        except ValueError:
            pass
    tool = route["tool"]
    if tool == "holds":
        ids = [r["id"] for r in overview(version) if r["count"] == 0]
        return dict(tool=tool, route=log, answer=f"{len(ids)} full holds: " + ", ".join(ids))
    params = None
    if tool == "simulate":
        meta = next((r for r in overview(version) if r["id"] == key), None)
        if not meta:
            raise ValueError("Unknown case.")
        params = Scenario(
            budget=route.get("budget", meta["budget"]),
            limit=route.get("limit", meta["limit"]),
            minimum=route.get("minimum", 0),
            cutoff=meta["cutoff"],
        )
    out = calculate(version, key, params)
    raw = {
        "compare": out["comparisons_json"] or out["decision_metrics_json"],
        "brief": out["brief"],
        "evidence": out["evidence_refs_json"],
        "verify": [out["verification"], out["issues"]],
        "simulate": out["rationale"],
        "explain": out["rationale"],
    }[tool]
    answer = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False, indent=2)
    if not q.online and re.search(r"[\u0600-\u06ff]", q.text) and tool in ("simulate", "explain"):
        buys = out["allocations_json"]
        answer = (
            (
                "التوصية: "
                + "، ".join(
                    f"{b['ad_variant_id']} في {b['scope']['scope_id']} بمبلغ {b['allocation_usd']:g} دولار"
                    for b in buys
                )
                if buys
                else "التوصية هي إيقاف الصرف حاليًا."
            )
            + f"\nالمتبقي {out['unallocated_budget_usd']:g} دولار.\n"
            + answer
        )
    if q.online:
        answer = (
            providers.generate(
                "Reply in the question's language. State only evidence supported by this tool result and cite IDs. Question: "
                + q.text
                + "\nTool: "
                + tool
                + "\n"
                + answer[:7000]
                + "\nRecorded decision: "
                + out["rationale"],
                log=log,
                complex_task=tool in ("verify", "compare", "explain") or len(q.text) > 120,
            )
            or answer
        )
    return dict(
        tool=tool,
        route=log,
        answer=answer,
        parameters=params,
        allocations=out["allocations_json"],
        issues=out["issues"],
    )


if (HERE / "dist").is_dir():
    app.mount("/", StaticFiles(directory=HERE / "dist", html=True))

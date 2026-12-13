"""Review one stored CSV row against its trace and regenerate it from original inputs."""

import argparse
import csv
import json
from pathlib import Path

from agent import plan
from evaluator import verify
from evidence import Evidence


def replay(case_id, output):
    db = Evidence()
    request = next(r for r in db.read("marketing_requests") if r["case_id"] == case_id)
    with output.open(encoding="utf8", newline="") as stream:
        row = next(r for r in csv.DictReader(stream) if r["case_id"] == case_id)
    for key in row:
        if key.endswith("_json"):
            row[key] = json.loads(row[key])
    row["unallocated_budget_usd"] = float(row["unallocated_budget_usd"])
    with (
        Path(__file__)
        .with_name("evaluation")
        .joinpath("traces.jsonl")
        .open(encoding="utf8") as stream
    ):
        trace = next(t for t in map(json.loads, stream) if t["case_id"] == case_id)
    issues, reason = verify(db, request, row, trace["candidates"])
    fresh, steps = plan(db, request)
    if fresh != row or steps != trace["candidates"]:
        issues.append("stored decision or trace differs from regeneration")
    print(request["question"], row["rationale"], reason, sep="\n\n")
    for c in row["comparisons_json"]:
        print(json.dumps(c, ensure_ascii=False, indent=2))
    print(
        "REVIEW " + str(issues)
        if issues
        else "PASS — arithmetic and deterministic replay"
    )
    return issues


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case_id")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "output.csv",
    )
    args = parser.parse_args()
    raise SystemExit(bool(replay(args.case_id, args.output)))

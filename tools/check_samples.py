"""Check the public examples. The agent never receives the answer rows."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from agent import plan
from evidence import Evidence
from evaluator import verify


def key(x):
    return x["ad_variant_id"], x["scope"]["scope_id"]


def buys(rows):
    return sorted((key(x), float(x["allocation_usd"])) for x in rows)


def proposed(rows):
    return any(x["status"] == "proposed" for x in rows)


def main():
    db = Evidence()
    examples = db.read("sample_marketing_requests")
    expected = {x["case_id"]: x for x in db.read("sample_output")}
    if not expected or set(expected) != {x["case_id"] for x in examples}:
        raise ValueError("Sample coverage mismatch")
    metrics = proposals = 0
    for request in examples:
        row, trace = plan(db, request)
        cid = request["case_id"]
        issues, _ = verify(db, request, row, trace)
        ref = expected[cid]
        if buys(row["allocations_json"]) != buys(json.loads(ref["allocations_json"])):
            issues.append("allocation")
        if float(row["unallocated_budget_usd"]) != float(ref["unallocated_budget_usd"]):
            issues.append("balance")
        actual = {key(m): m for m in row["decision_metrics_json"]}
        for metric in json.loads(ref["decision_metrics_json"]):
            metrics += 1
            match = actual.get(key(metric), {})
            for side in ("primary", "secondary"):
                for field in ("value", "status", "meets_limit"):
                    if field in metric[side] and match.get(side, {}).get(field) != metric[side][field]:
                        issues.append(f"{key(metric)} {side}.{field}")
        wants = proposed(json.loads(ref["comparisons_json"]))
        proposals += wants
        if proposed(row["comparisons_json"]) != wants:
            issues.append("proposal presence")
        if issues:
            raise ValueError((cid, issues))
    print(f"PASS | {len(examples)} allocation maps and balances | {metrics} reference metric rows | "
          f"{proposals} proposal requests | {len(examples)-proposals} negative controls")


if __name__ == "__main__":
    main()

"""Paired sensitivity test. Never writes output.csv or the release traces."""
import json
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
import creative
from agent import plan
from evidence import Evidence


def funding(row):
    return sorted((item["ad_variant_id"], item["scope"]["scope_id"], item["allocation_usd"])
                  for item in row["allocations_json"])


def main():
    store = Evidence()
    requests = store.read("marketing_requests")
    counts = {"requests": len(requests), "changed_allocations": 0,
              "changed_balances": 0, "only_full_funds": 0, "only_ablated_funds": 0}
    for request in requests:
        full, _ = plan(store, request)
        with patch.object(creative, "frames", return_value=[]):
            ablated, _ = plan(store, request)
        a, b = funding(full), funding(ablated)
        counts["changed_allocations"] += a != b
        counts["changed_balances"] += full["unallocated_budget_usd"] != ablated["unallocated_budget_usd"]
        counts["only_full_funds"] += bool(a) and not b
        counts["only_ablated_funds"] += bool(b) and not a
    print(json.dumps(counts, indent=2))


if __name__ == "__main__":
    main()

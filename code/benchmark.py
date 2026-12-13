"""Diagnostic allocation baseline only. Never reads worked answers during allocation."""

import json
from collections import Counter
from fractions import Fraction

from evidence import Evidence


def best_block(candidates, budget):
    choices = []
    for cost, _, d in candidates:
        if not d["limits"] or cost <= 0:
            continue
        quote = d["limits"][0]["max_spend_usd"]
        cap = d["max_spend_usd"]
        if quote and quote <= budget and (cap is None or quote <= cap):
            count = Fraction(str(quote)) // cost
            if count > 0:
                choices.append((count, -quote, (d["scope_id"], d["ad_id"])))
    if not choices:
        return {}
    _, price, key = max(choices)
    return {key: -price}


def baseline(case):
    r = case["request"]
    candidates = []
    for d in case["deliveries"]:
        if (
            not d["eligible"]
            or d["ad_source"] != "campaign"
            or d["campaign_id"] != r["campaign_id"]
        ):
            continue
        outcome = next(
            (
                x
                for x in d["outcome_reports"]
                if x["stage"] == "outcome" and x["event"] == r["success_event"]
            ),
            None,
        )
        secondary = next(
            (x for x in d["secondary_reports"] if x["metric"] == r["secondary_metric"]),
            None,
        )
        if any(
            not x or (x["settles_on"] or x["reported_on"]) > r["as_of"]
            for x in (outcome, secondary)
        ):
            continue
        if (
            not outcome["count"]
            or not secondary["denominator"]
            or secondary["numerator"] is None
        ):
            continue
        rate = Fraction(100 * secondary["numerator"], secondary["denominator"])
        limit = Fraction(r["secondary_limit_pct"])
        if not (rate <= limit if r["secondary_operator"] == "<=" else rate >= limit):
            continue
        candidates.append(
            (Fraction(str(d["spend_usd"])) / outcome["count"], d["delivery_id"], d)
        )
    remaining = float(r["budget_usd"])
    spent = Counter()
    plan = {}
    for _, _, d in sorted(candidates):
        scope = d["scope_id"]
        key = (scope, d["ad_id"])
        cap = d["limits"][0]["max_spend_usd"] if d["limits"] else None
        room = (
            remaining
            if d["max_spend_usd"] is None
            else d["max_spend_usd"] - spent[scope]
        )
        amount = min(remaining, room, cap if cap is not None else remaining)
        if amount > 0 and key not in plan:
            plan[key] = amount
            spent[scope] += amount
            remaining -= amount
    if (
        "no partial" in r["question"].lower()
        and r["objective"] == "max_confirmed_outcomes"
    ):
        return best_block(candidates, int(r["budget_usd"]))
    return plan


if __name__ == "__main__":
    store = Evidence()
    samples = store.read("sample_marketing_requests")
    plans = {r["case_id"]: baseline(store.case(r)) for r in samples}
    answers = store.read("sample_output")
    assert len(answers) == len(plans) == 37
    hits = Counter()
    for row in answers:
        key = row["case_id"]
        expected = {
            (x["scope"]["scope_id"], x["ad_variant_id"]): x["allocation_usd"]
            for x in json.loads(row["allocations_json"])
        }
        if plans[key] != expected:
            print(key, plans[key], "expected", expected)
        else:
            hits[next(r["objective"] for r in samples if r["case_id"] == key)] += 1
    print(sum(hits.values()), "exact allocation matches", hits)

"""Cutoff-aware accounting and constrained allocation."""

import re
from collections import Counter, defaultdict
from fractions import Fraction as F

from constraints import current, extract
from creative import review


def number(v):
    return F(str(v or 0))


def rounded(v):
    return None if v is None else round(float(v), 2)


def field(text, pattern, default=None):
    m = re.search(pattern, text, re.I)
    return m[1] if m else default


def state(record, cutoff, key):
    if not record:
        return "unavailable"
    if record[key] is None or (record["settles_on"] or "") > cutoff:
        return "pending"
    return "confirmed"


def select(d, r):
    outcomes = [
        x
        for x in d["outcome_reports"]
        if x["event"] == r["success_event"]
        and x["stage"] == "outcome"
        and not (x["measurement_definition"] or "").startswith("Operational")
    ]
    secondary = [
        x for x in d["secondary_reports"] if x["metric"] == r["secondary_metric"]
    ]
    return (outcomes or [None])[0], (secondary or [None])[0]


def plain(v):
    v = F(v)
    return int(v) if v.denominator == 1 else round(float(v), 4)


def indivisible(reason):
    return bool(
        re.search(
            r"signed indivisible|signed account finance terms for this full|no partial (?:placement|blocks?)|cannot be (?:split|prorated)|whole booking only",
            reason,
            re.I,
        )
    )


def analyze(ds, r, perception, obligations=()):
    d = ds[0]
    ad = d["ad_id"]
    q = r["question"]
    obj = r["objective"]
    limit = number(r["secondary_limit_pct"])
    op = r["secondary_operator"]
    note = d["limits"][0] if d["limits"] else {}
    reason = note.get("reason", "")
    spend = sum(number(x["spend_usd"]) for x in ds)
    reports = [select(x, r) for x in ds]

    def status(index, key):
        states = [state(pair[index], r["as_of"], key) for pair in reports]
        return next((s for s in states if s != "confirmed"), "confirmed")

    ps, ss = status(0, "count"), status(1, "numerator")
    n = sum(x["count"] for x, y in reports) if ps == "confirmed" else None
    num = sum(y["numerator"] for x, y in reports) if ss == "confirmed" else None
    den = sum(y["denominator"] or 0 for x, y in reports if y)
    if not den and ss == "confirmed":
        ss = "unavailable"
    rate = F(100 * num, den) if den and num is not None else None
    passed = None if rate is None else (rate <= limit if op == "<=" else rate >= limit)
    sec = dict(
        name=r["secondary_metric"],
        status=ss,
        operator=op,
        limit=float(limit),
        unit="percent",
        numerator=num,
        denominator=den or None,
        value=rounded(rate),
        meets_limit=passed,
    )
    bounds = next(iter(current(obligations, "worst_case")), None)
    if bounds and ss == "pending" and den == bounds["cohort"]:
        sec.update(
            status="partial_window",
            best_case_pct=plain(bounds["best_pct"]),
            worst_case_pct=plain(bounds["worst_pct"]),
            max_additional_misroutes=bounds["tolerance"],
            meets_limit=bounds["worst_pct"] <= limit if op == "<=" else bounds["best_pct"] >= limit,
            source=bounds["span"],
        )
    cap = note.get("max_spend_usd")
    budget = number(r["budget_usd"])
    room = min(
        [budget] + [number(x) for x in [d["max_spend_usd"], cap] if x is not None]
    )
    cost = spend / n if n else None
    projected = indivisible(reason)
    count = number(cap) // cost if projected and cost else n
    value = cost
    score = 1 / cost if cost else 0
    primary = dict(name=obj, unit="USD", status=ps)
    if obj == "net_value":
        unit = number(
            field(
                reason,
                r"Contribution is \$([\d.]+)",
                field(
                    q,
                    r"\$([\d.]+) (?:per qualifying unit )?for " + ad + r"\b",
                    r["outcome_value_usd"],
                ),
            )
        )
        credit = number(r["incentive_cost_usd"])
        basis = number(cap) if projected else spend
        value = count * (unit - credit) - basis if count is not None and unit else None
        score = (
            (value if projected else value / basis)
            if value is not None and basis
            else 0
        )
        primary.update(contribution_usd=float(unit), incentive_usd=float(credit))
    elif obj == "max_confirmed_outcomes":
        primary["unit"] = "outcomes"
        value = count
        if projected:
            score = count or 0
    if projected and value is not None:
        primary.update(status="projected", booking_usd=cap, projected_outcomes=count)
    if value is None and ps == "confirmed":
        primary["status"] = "unavailable"
    primary["value"] = rounded(value)
    m = dict(
        ad_variant_id=ad,
        scope={"scope_id": d["scope_id"]},
        spend_usd=float(spend),
        qualifying_outcomes=n,
        primary=primary,
        secondary=sec,
    )
    ok, ref = perception["eligible"], perception["reference"]
    why = []
    if (
        not d["eligible"]
        or d["ad_source"] != "campaign"
        or d["campaign_id"] != r["campaign_id"]
    ):
        why.append("outside approved inventory")
    if perception.get("suitability"):
        why.append("creative unsuitable: " + perception["suitability"])
    elif not ok:
        why.append("creative misses placement requirement")
    if not room or note.get("remaining_capacity") == 0:
        why.append("no spend room")
    if not sec["meets_limit"]:
        why.append("secondary " + ("fails" if sec["meets_limit"] is False else ss))
    for rule in current(obligations, "zero_tolerance"):
        extra = next(
            (x for line in ds for x in line["secondary_reports"] if x["metric"] == rule["metric"]),
            None,
        )
        if state(extra, r["as_of"], "numerator") != "confirmed" or extra["numerator"] != 0:
            why.append("zero " + rule["metric"].replace("_", " ") + " unproven")
    for rule in current(obligations, "unresolved"):
        if ad in rule.get("ads", [ad]):
            why.append("unresolved constraint: " + rule["reason"])
    floor_rule = next(iter(current(obligations, "min_outcomes")), None)
    floor = floor_rule["minimum"] if floor_rule else 1
    if not n or n < floor:
        why.append(f"need {floor} confirmed, have {n if n is not None else ps}")
    if projected and room < number(cap):
        why.append("incomplete booking")
    if score <= 0 and n:
        why.append("no positive return")
    return dict(
        d=d,
        ds=ds,
        m=m,
        ref=ref,
        perception=perception,
        why=why,
        room=room,
        score=score,
        projected=projected,
        reports=reports,
    )


def candidates(case, root):
    groups = defaultdict(list)
    for d in case["deliveries"]:
        pool = any(
            any(
                t in a["assignment_method"]
                for t in (
                    "disjoint subjects",
                    "passed deduplication",
                    "assigned treatment has multiple deliveries",
                )
            )
            for a in d["ab_tests"]
        )
        groups[d["scope_id"], d["ad_id"], "" if pool else d["delivery_id"]].append(d)
    evidence = review([group[0] for group in groups.values()], case["request"], root, case.get("brief", ""), case.get("briefs"))
    obligations = case.setdefault("obligations", extract(case["request"], case["deliveries"]))
    return [
        analyze(ds, case["request"], obs, obligations)
        for ds, obs in zip(groups.values(), evidence, strict=True)
    ]


def fixed_plan(items, r, menu):
    """Enumerate non-overlapping fixed options. Each option is bought at most once."""
    from itertools import combinations

    eligible = [x for x in items if x["d"]["eligible"] and x["d"]["ad_source"] == "campaign"]

    def find(leg):
        market = leg["market"].lower()
        hits = [
            x
            for x in eligible
            if x["d"]["ad_id"] == leg["ad"]
            and (market in (x["d"]["region"] or "").lower() or (x["d"]["region"] or "").lower() in market)
        ]
        return hits[0] if len(hits) == 1 else None

    options = []
    for o in menu["options"]:
        legs = [(find(leg), leg) for leg in o["legs"]]
        if all(x for x, _ in legs):
            options.append((o, legs))
    menu["unmapped"] = [o["name"] for o in menu["options"] if o["name"] not in {x["name"] for x, _ in options}]
    budget = number(r["budget_usd"])
    limit = number(r["secondary_limit_pct"])
    local = menu.get("local_limit_pct")
    best, best_key, chosen = [], None, []
    for k in range(1, len(options) + 1):
        for combo in combinations(options, k):
            ads = [leg["ad"] for _, legs in combo for _, leg in legs]
            if len(ads) != len(set(ads)):
                continue  # overlapping options draw on the same inventory
            legs = [(x, leg) for _, ls in combo for x, leg in ls]
            if sum(leg["price"] for _, leg in legs) > budget:
                continue
            if any(leg["price"] > x["room"] for x, leg in legs):
                continue
            if sum(leg["uninstalls"] for _, leg in legs) * 100 > limit * sum(leg["installs"] for _, leg in legs):
                continue
            if local is not None and any(leg["uninstalls"] * 100 > local * leg["installs"] for _, leg in legs):
                continue
            key = (sum(leg["outcomes"] for _, leg in legs), -sum(leg["price"] for _, leg in legs))
            if best_key is None or key > best_key:
                best, best_key, chosen = legs, key, [o["name"] for o, _ in combo]
    menu["chosen"] = chosen
    for x, leg in best:
        x["m"]["forecast"] = dict(
            orders=leg["outcomes"],
            installs=leg["installs"],
            uninstalls=leg["uninstalls"],
            allocation_usd=plain(leg["price"]),
        )
    return [(x, plain(leg["price"])) for x, leg in best]


def allocate(items, r, obligations=()):
    menu = next((o for o in obligations if o["kind"] == "option_menu"), None)
    if menu:
        return fixed_plan(items, r, menu)
    left = number(r["budget_usd"])
    ceilings = [
        (set(o["ads"]), F(o["amount_usd"]))
        for o in current(obligations, "shared_ceiling")
        if F(o["amount_usd"]) < left
    ]
    shared = [number(0) for _ in ceilings]
    single = bool(current(obligations, "single_purchase"))
    used = Counter()
    plan = []
    seen = set()
    for x in sorted(items, key=lambda x: (-x["score"], x["d"]["delivery_id"])):
        d = x["d"]
        scope = d["scope_id"]
        key = (scope, d["ad_id"])
        if x["why"] or key in seen:
            continue
        room = (
            left
            if d["max_spend_usd"] is None
            else number(d["max_spend_usd"]) - used[scope]
        )
        amount = min(x["room"], left, room)
        for i, (ads, cap) in enumerate(ceilings):
            if d["ad_id"] in ads:
                amount = min(amount, cap - shared[i])
        if amount <= 0 or (x["projected"] and amount < x["room"]):
            continue
        plan.append((x, float(amount)))
        seen.add(key)
        used[scope] += amount
        for i, (ads, _) in enumerate(ceilings):
            if d["ad_id"] in ads:
                shared[i] += amount
        left -= amount
        if x["projected"] or single:
            break
    return plan

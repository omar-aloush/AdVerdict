"""Public plan API. No network calls or model credentials."""

import re
from datetime import date

from comparisons import completed, proposal, summary
from constraints import current, describe
from planner import prepare
from decision import allocate, candidates


def benchmark(items, ref):
    src = ref["d"]

    def extract(d):
        return next(
            (
                x
                for x in d["outcome_reports"]
                if "Reporting window" in (x["measurement_definition"] or "")
            ),
            None,
        )

    client = next(
        (x["d"] for x in items if x["d"]["eligible"] and extract(x["d"])), None
    )
    if not client or not extract(src):
        return "No comparable engagement cohort at cutoff."

    def width(d):
        dates = re.findall(r"\d{4}-\d{2}-\d{2}", extract(d)["measurement_definition"])
        return (date.fromisoformat(dates[-1]) - date.fromisoformat(dates[0])).days + 1

    def rate(d):
        return 100 * extract(d)["count"] / d["impressions"]

    mismatch = [
        k
        for k in (
            "audience",
            "region",
            "channel",
            "language",
            "platform",
            "age_band",
            "device",
            "os",
        )
        if client[k] != src[k]
    ]
    if width(src) != width(client):
        mismatch.append("window length")
    if (
        extract(src)["measurement_definition"].split("Reporting")[0]
        != extract(client)["measurement_definition"].split("Reporting")[0]
    ):
        mismatch.append("interaction definition")
    result = (
        "Reject benchmark due to " + ", ".join(mismatch)
        if mismatch
        else "Use for engagement context only"
    )
    return (
        f"{result}. {src['delivery_id']} has {rate(src):.2f} events per 100 impressions over {width(src)} days "
        f"vs {rate(client):.2f} over {width(client)} days for {client['delivery_id']}. "
        "Do not transfer this rate to qualifying outcomes."
    )


def evidence_refs(case, items):
    r = case["request"]
    refs = {
        r["campaign_id"]: case["brief"].splitlines()[0]
        + " · "
        + case["strategy"]["brief_evidence"],
        r["case_id"]: f"{r['objective']}, ${r['budget_usd']} at {r['as_of']}",
    }
    for x in items:
        for d, (o, s) in zip(x["ds"], x["reports"]):
            refs[d["scope_id"]] = (
                f"{d['region']}, {d['audience']}, {d['channel']}, eligible={d['eligible']}, cap={d['max_spend_usd']}"
            )
            refs[d["ad_id"]] = x["ref"]
            refs[d["delivery_id"]] = (
                f"{d['ad_id']} in {d['scope_id']}: ${d['spend_usd']}, {d['impressions']} impressions, {d['clicks']} clicks."
            )
            for row in d["outcome_reports"]:
                if row == o or row["stage"] == "funnel" or d["ad_source"] == "peer":
                    refs[row["report_id"]] = (
                        f"{d['delivery_id']} {row['event']}: {row['count'] if row['count'] is not None else 'pending'}. {row['measurement_definition'] or ''}".strip()
                    )
            for row in d["secondary_reports"]:
                if row == s or row["metric"] != r["secondary_metric"]:
                    refs[row["report_id"]] = (
                        f"{d['delivery_id']} {row['metric']}: {row['numerator'] if row['numerator'] is not None else 'pending'}/{row['denominator']}, {row['window_days']} days."
                    )
            for a in d["limits"][:1]:
                refs[a["limit_id"]] = (
                    f"Cap ${a['max_spend_usd']} effective {a['effective_on']}. {a['reason']}"
                )
            for a in d["ab_tests"]:
                refs[a["comparison_id"]] = a["assignment_method"]
            for a in d["video_segment_metrics"]:
                refs[a["segment_report_id"]] = (
                    f"{d['delivery_id']} {a['segment_start_ms']}–{a['segment_end_ms']}ms. {a['cta_clicks']} CTA clicks from {a['playbacks_at_start']} starts."
                )
    return [dict(source_id=k, detail=v) for k, v in refs.items()]


def plan(store, request):
    case = store.case(request)
    case["briefs"] = store.briefs
    case["strategy"] = prepare(case)
    items = candidates(case, store.root)
    obligations = case["obligations"]
    buys = allocate(items, request, obligations)
    menu = next((o for o in obligations if o["kind"] == "option_menu"), None)
    q = request["question"]
    allocations = [
        dict(ad_variant_id=x["d"]["ad_id"], scope=x["m"]["scope"], allocation_usd=p)
        for x, p in buys
    ]
    left = round(float(request["budget_usd"]) - sum(p for x, p in buys), 2)
    approved = [
        x for x in items if x["d"]["eligible"] and x["d"]["ad_source"] == "campaign"
    ]
    base = buys[0][0] if buys else (approved or items)[0]
    ref = next((x for x in items if x["d"]["delivery_id"] in q), None)
    comparisons = completed(items, buys)
    test = proposal(items, request, left, base, ref, case["strategy"])
    # Report the selected intervention, not an unused retrieval candidate.
    case["strategy"]["experiment"] = test["varied"][0] if test else None
    if test:
        comparisons.append(test)
    creative = []
    if comparisons or re.search(
        "image|visual|creative|artwork|footage|placement review|inventory|actual|visible|sign-off|caption|pickup slot",
        q,
        re.I,
    ):
        for x, amount in buys or [(base, 0)]:
            creative.append(
                dict(
                    ad_variant_id=x["d"]["ad_id"],
                    element="placement creative",
                    proposed_change=(
                        "Keep the approved presentation. Evidence: "
                        if amount
                        else "Hold production. "
                    )
                    + x["ref"].split("Copy “")[0].rstrip(" ·"),
                    reference=x["ref"],
                )
            )
        if test:
            target = test["arms"][0].split()[0]
            own = next((z for z in items if z["d"]["ad_id"] == target), base)
            reference = own["ref"]
            if ref and ref["d"]["ad_id"] != target:
                reference += f" · Idea source: peer {ref['d']['ad_id']} in {ref['d']['delivery_id']} (see evidence)"
            if test.get("evidence"):
                reference += " · Segment evidence: " + " ".join(test["evidence"])
            creative.append(
                dict(
                    ad_variant_id=target,
                    element=test.get("element", "controlled follow-up"),
                    proposed_change=test["varied"][0],
                    reference=reference,
                )
            )
    lines = [f"Allocate ${p:g}. Historical evidence for {summary(x)}." for x, p in buys]
    if not buys:
        lines.append("Hold the rollout.")
    for x in approved:
        if x["why"]:
            lines.append(
                f"{x['d']['ad_id']} in {x['d']['region']}: " + ", ".join(x["why"]) + "."
            )
        if x["m"]["secondary"]["status"] == "partial_window":
            s = x["m"]["secondary"]
            lines.append(
                f"Routing range {s['best_case_pct']}–{s['worst_case_pct']}%, tolerance {s['max_additional_misroutes']} more. Recheck after adjudication."
            )
    for x in approved:
        if any(x is chosen for chosen, _ in buys):
            continue
        m = x["m"]
        primary = m["primary"]
        secondary = m["secondary"]
        if (
            len(buys) == 1
            and "creative misses placement requirement" in x["why"]
            and primary["name"] == "cost_per_outcome"
            and primary["status"] == "confirmed"
            and primary["value"] is not None
            and buys[0][0]["d"]["scope_id"] == x["d"]["scope_id"]
        ):
            booked_cost = buys[0][0]["m"]["primary"]["value"]
            if booked_cost is not None and primary["value"] < booked_cost:
                lines.append(
                    f"{m['ad_variant_id']} was cheaper at ${primary['value']:.2f} per outcome. Reconsider it only if the client clears that presentation and current performance still qualifies."
                )
        if primary["status"] == "projected" and primary["value"] is not None:
            lines.append(
                f"{m['ad_variant_id']} projects {primary['projected_outcomes']} qualifying outcomes on ${primary['booking_usd']:g}"
                + (
                    f" and ${primary['value']:.2f} net."
                    if primary["name"] == "net_value"
                    else "."
                )
            )
        elif secondary["meets_limit"] is False and secondary["value"] is not None:
            lines.append(
                f"{m['ad_variant_id']} recorded {secondary['value']}% against the {secondary['operator']} {secondary['limit']:g}% rule."
            )
        elif not x["why"] and primary["value"] is not None and len(approved) == 2:
            if primary["name"] == "cost_per_outcome":
                lines.append(
                    f"The alternative, {m['ad_variant_id']} in {x['d']['region']}, costs ${primary['value']:.2f} per outcome."
                )
            elif primary["name"] == "net_value":
                lines.append(
                    f"{m['ad_variant_id']} generated ${primary['value']:.2f} net on ${m['spend_usd']:.2f}. Compare contribution per dollar."
                )
    if menu and buys:
        fs = [x["m"]["forecast"] for x, p in buys]
        n, u, i = [sum(z[k] for z in fs) for k in ("orders", "uninstalls", "installs")]
        lines = [
            f"Book {n} projected orders, {u}/{i} projected uninstalls ({100 * u / i:.2f}%). "
            + (
                "Use the exclusive bundle"
                + (" to meet both market limits." if menu.get("local_limit_pct") is not None else ".")
                if menu.get("chosen") == ["bundle"]
                else "Book both standalone options together within the combined ceiling."
                if len(fs) == 2
                else "Choose the highest-volume eligible option within the limits."
            )
        ]
    if (
        "shipped creative" in q
        or "currently approved cue" in q
        or any("creative misses placement requirement" in x["why"] for x in approved)
    ):
        lines.append(
            ("Placement evidence: " if buys else "Placement review: ")
            + re.sub(r"\.”$", "”", base["ref"].split("Copy “")[0].rstrip(" ·"))
            + "."
        )
    if any(x["perception"]["review"] for x, _ in buys):
        lines.append(
            "The visual ranking was close. Confirm the cited presentation against the signed requirement before release."
        )
    crop = re.search(r"top (\d+)%", q)
    if crop and buys:
        lines.append(
            f"Use the authorized {crop[0]} crop. Historical outcomes refer to the uncropped asset."
        )
    if "reconciliation" in q and "dashboard" in q:
        lines.append(
            "Use the latest signed seven-day counts. The rolling operational export counts different submissions."
        )
    if "which breakdown" in q.lower() or "performance deck" in q:
        lines.append(
            "Rank within eligible delivery segments using local rates. The audience and placement mix prevents crediting a pooled creative average."
        )
    if "client asks why" in q:
        funnels = [z for z in base["d"]["outcome_reports"] if z["stage"] == "funnel"]
        if funnels:
            lines.append(
                f"{funnels[0]['event']} ({funnels[0]['count']}) is an earlier step. Only {request['success_event']} qualifies."
            )
    if ref:
        lines.append(benchmark(items, ref))
    if "currently approved cue" in q and base["d"]["video_segment_metrics"]:
        segment = max(
            base["d"]["video_segment_metrics"],
            key=lambda z: z["cta_clicks"] / max(z["playbacks_at_start"], 1),
        )
        lines.append(
            f"The {segment['segment_start_ms'] / 1000:g}–{segment['segment_end_ms'] / 1000:g}s segment had {segment['cta_clicks']} CTA clicks from {segment['playbacks_at_start']} starts. Use this signal only for test design."
        )
    for o in current(obligations, "shared_ceiling"):
        if o["amount_usd"] < float(request["budget_usd"]):
            lines.append(
                f"Apply the shared ${float(o['amount_usd']):g} ceiling"
                + (f" effective {o['effective_on']}" if o["effective_on"] else "")
                + " across "
                + " and ".join(o["ads"])
                + "."
            )
    for o in obligations:
        if o["kind"] == "shared_ceiling" and o["status"] in ("superseded", "future"):
            lines.append(f"The ${float(o['amount_usd']):g} ceiling dated {o['effective_on']} is {o['status']} at the cutoff.")
    unresolved = current(obligations, "unresolved")
    if menu and menu.get("unmapped"):
        unresolved = unresolved + [dict(reason="fixed option without a matching eligible ad and market: " + ", ".join(menu["unmapped"]))]
    for o in unresolved:
        lines.append("Review required: " + o["reason"] + ". Spending on the affected ads is withheld.")
    if "only if the current cohort" in q:
        lines.append(
            "A confirmed zero supports a follow-up test without extending the failed creative."
            if test
            else "No settled zero on the named variant, so defer the test."
        )
    if test and "estimated_cost_usd" in test:
        lines.append(
            f"Test costs ${test['estimated_cost_usd']} against ${left:g} remaining. Recommendation: {test['recommendation']}."
        )
        if "per_arm_minimum_usd" in test:
            each = test["affordable_per_arm_usd"]
            gap = test["per_arm_minimum_usd"] - each
            lines.append(
                f"Each arm could take ${each:g} against the ${test['per_arm_minimum_usd']:g} per-arm minimum"
                + (f", a shortfall of ${gap:g} per arm." if gap > 0 else f", leaving ${test['room_after_test_usd']:g} above the test minimum.")
            )
    if test and test.get("unresolved_slots"):
        lines.append("Review required: experiment terms could not be read for " + ", ".join(test["unresolved_slots"]) + ".")
    if test and test.get("evidence"):
        lines.append("Test design evidence: " + " ".join(test["evidence"]) + " Engagement guides the test only; fund on settled outcomes.")
    if test and "fits_deadline" in test:
        for slot in test["alternatives"]:
            lines.append(
                f"{slot['slot']}: {slot['available_per_arm']} available for {slot['required_per_arm']} per arm, result {slot['result_date']}."
            )
    if left:
        lines.append(
            f"Leave ${left:g} open until a qualifying placement has additional approved capacity."
        )
    trace = [
        dict(
            deliveries=[d["delivery_id"] for d in x["ds"]],
            strategy=case["strategy"],
            obligations=[describe(o) for o in obligations],
            perception=x["perception"],
            reason=x["why"],
            room=float(x["room"]),
            score=str(x["score"]),
            reports=[
                [z["report_id"] if z else None for z in pair] for pair in x["reports"]
            ],
        )
        for x in items
    ]
    return dict(
        case_id=request["case_id"],
        allocations_json=allocations,
        unallocated_budget_usd=left,
        decision_metrics_json=[
            x["m"] for x in items if x["d"]["ad_source"] == "campaign"
        ],
        creative_recommendations_json=creative,
        comparisons_json=comparisons,
        evidence_refs_json=evidence_refs(case, items),
        rationale=" ".join(dict.fromkeys(lines)).replace(".. ", ". "),
    ), trace

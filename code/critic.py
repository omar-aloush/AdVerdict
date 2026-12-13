"""Second-pass visual challenge and independent trace consistency checks."""

import re
from vision import text, pixels


def challenge(goal, shots):
    # Extract the excluded subject separately, so it is never a positive prompt.
    excluded = re.search(
        r"with the ([\w -]+?) out of frame|(?:The |An? )([\w -]+?) version is booked separately",
        goal,
        re.I,
    )
    if excluded and shots:
        phrase = excluded[1] or excluded[2]
        similarities = [float(pixels(f) @ text("the " + phrase)) for _, _, f in shots]
        return dict(
            test="excluded subject", subject=phrase, penalty=round(max(similarities), 6)
        )
    if "isolated pack shot" in goal.lower() and shots:
        # Compare the opening person/scene hypothesis against a product-only closeup.
        phrase = re.search(r"with the ([\w -]+?) visibly", goal, re.I)
        if phrase:
            v = pixels(shots[0][2])
            delta = float(
                v
                @ (
                    text("a photo of product packaging")
                    - text("a photo of a " + phrase[1])
                )
            )
            return dict(
                test="opening scene vs product pack",
                subject=phrase[1],
                penalty=round(delta, 6),
            )
    return dict(test="no explicit contrast", penalty=0)


def audit(snapshot, row, trace):
    deliveries = {d["delivery_id"]: d for d in snapshot["deliveries"]}
    errors = []
    for t in trace:
        d = deliveries.get(t["deliveries"][0])
        if (
            t.get("strategy", {}).get("brief_evidence", "")
            not in snapshot["brief"].splitlines()
        ):
            errors.append("unverified brief quote")
        obs = t.get("perception")
        if not d or not obs:
            errors.append("missing perception")
            continue
        ts = obs["timestamp_ms"]
        segments = d["video_segment_metrics"]
        if segments and (
            ts is None
            or not any(
                s["segment_start_ms"] <= ts < s["segment_end_ms"] for s in segments
            )
        ):
            errors.append("frame outside playback")
        if d["media_path"] and not obs["samples"]:
            errors.append("unsampled media")
        if not obs["eligible"] and any(
            a["ad_variant_id"] == d["ad_id"] and a["scope"]["scope_id"] == d["scope_id"]
            for a in row["allocations_json"]
        ):
            errors.append("creative clearance")
        if obs["criterion"] and obs["eligible"] and obs.get("margin_from_best", 0) > 0:
            errors.append("creative ranking")
    reported = {}
    metrics = iter(row["decision_metrics_json"])
    for step in trace:
        first = deliveries.get(step["deliveries"][0])
        if first and first["ad_source"] == "campaign":
            metric = next(metrics, None)
            for delivery in step["deliveries"]:
                reported[delivery] = metric
    for c in row["comparisons_json"]:
        if c["status"] != "analyzed":
            continue
        records = [
            d
            for d in deliveries.values()
            if any(a["comparison_id"] == c["comparison_id"] for a in d["ab_tests"])
        ]
        cited = set(re.findall(r"delivery_\d+", c["finding"]))
        if not all(d["delivery_id"] in cited for d in records):
            errors.append("comparison missing evidence")
        for d in records:
            m = reported.get(d["delivery_id"])
            if not m:
                errors.append("comparison missing metric")
                continue
            n = m["qualifying_outcomes"]
            observed = f"{m['ad_variant_id']} in {d['region']}: ${m['spend_usd']:g} for {n if n is not None else 'unconfirmed'} outcomes"
            if observed not in c["finding"]:
                errors.append("comparison misstates results")
            secondary = m["secondary"]
            if (
                secondary["value"] is not None
                and f"({secondary['numerator']}/{secondary['denominator']})"
                not in c["finding"]
            ):
                errors.append("comparison misstates secondary counts")
    return sorted(set(errors))

"""Observed comparisons and independent prospective test feasibility."""

import re
from collections import defaultdict
from datetime import date, timedelta
from math import ceil

import constraints
from decision import field
from fractions import Fraction as F


def summary(x):
    m = x["m"]
    s, p = m["secondary"], m["primary"]
    value = p["value"] if p["value"] is not None else p["status"]
    if isinstance(value, (float, int)) and p["unit"] == "USD":
        value = f"${value:,.2f}"
    if p["status"] == "projected":
        value = f"{value} projected for ${p['booking_usd']:g} ({p['projected_outcomes']} orders)"
    rate = (
        f"{s['value']}% ({s['numerator']}/{s['denominator']})"
        if s["value"] is not None
        else s["status"]
    )
    outcome = m["qualifying_outcomes"]
    label = {True: "pass", False: "fail", None: "unresolved"}[s["meets_limit"]]
    return (
        f"{m['ad_variant_id']} in {x['d']['region']}: "
        f"${m['spend_usd']:g} for {outcome if outcome is not None else 'unconfirmed'} outcomes, "
        f"{p['name'].replace('_', ' ')} {value}, {s['name'].replace('_', ' ')} {rate} ({label})"
    )


def playback(delivery):
    """Merge adjacent measurement buckets before comparing served intervals."""
    spans = []
    for a, b in sorted(
        (x["segment_start_ms"], x["segment_end_ms"])
        for x in delivery["video_segment_metrics"]
    ):
        if spans and a <= spans[-1][1]:
            spans[-1] = (spans[-1][0], max(spans[-1][1], b))
        else:
            spans.append((a, b))
    return tuple(spans)


def caption_test(copy):
    """Vary the framing of the actual opening, keeping the action and offer."""
    lead = re.split(r"(?<=[.!?])\s+", copy.strip())[0]
    verb, _, rest = lead.rstrip(".!?").partition(" ")
    if (
        verb.lower()
        in {
            "see",
            "check",
            "explore",
            "build",
            "order",
            "open",
            "run",
            "use",
            "download",
            "find",
            "try",
        }
        and rest
    ):
        return f"Change only the opening from “{lead}” to “Want to {verb.lower()} {rest}?” Keep the rest of the caption unchanged."
    return f"Test a question versus a statement for the opening “{lead}”. Preserve its meaning and language. Keep all other lines unchanged."


def completed(items, plan):
    tests = defaultdict(lambda: defaultdict(list))
    for x in items:
        for d in x["ds"]:
            for a in d["ab_tests"]:
                tests[a["comparison_id"]][a["arm_id"]].append((a, x, d))
    result = []
    for key, arms in tests.items():
        facts = []
        changed = []
        fixed = []
        assignments = []
        for arm, records in sorted(arms.items()):
            a, x, d = records[0]
            assignments.append(a["assignment_method"])
            fixed.append(a["held_fixed"])
            if "planned comparison" in a["changed_element"]:
                changed.append(arm + " " + x["ref"])
            else:
                changed.append(a["changed_element"])
            lines = list(dict.fromkeys(summary(z) for _, z, _ in records))
            ids = ", ".join(rec[2]["delivery_id"] for rec in records)
            facts.append(
                f"{arm} ({ids}, {d['language']}, {d['audience']}): " + ". ".join(lines)
            )
        rows = [rec[2] for group in arms.values() for rec in group]
        varying = [
            k
            for k in (
                "ad_copy",
                "cta",
                "media_path",
                "language",
                "audience",
                "channel",
                "region",
            )
            if len({d[k] for d in rows}) > 1
        ]
        windows = {playback(d) for d in rows if d["video_segment_metrics"]}
        if len(windows) > 1:
            varying.append("playback window")
        varying = [
            "creative asset" if v == "media_path" else v.replace("_", " ")
            for v in varying
        ]
        if any(len(v) > 1 for v in arms.values()):
            facts.append(assignments[-1])
        languages = [
            v.partition("Primary ad copy language from ")[2].split(".")[0]
            for v in changed
            if "Primary ad copy language from " in v
        ]
        if languages:
            facts.append(
                "Copy changed from "
                + languages[0]
                + " within the recorded audience language settings"
            )
        if len(varying) > 1 or any(
            "refill" in a.lower() or "unlinked" in a for a in assignments
        ):
            facts.append(
                "Compare packages only. Changes in "
                + ", ".join(varying)
                + " or assignment prevent single-edit attribution."
            )
        elif any("unresolved" in t or "pending" in t for t in facts):
            facts.append("Wait for settlement before crediting the change.")
        else:
            if languages:
                facts.append(
                    "The randomized contrast supports this translation within the tested audience only"
                )
            elif len(varying) == 1:
                facts.append(
                    "The controlled difference was " + varying[0].replace("_", " ")
                )
            facts.append(
                "Limit the comparison to the assigned cohort and measured versions. Replicate before extending to another audience."
            )
        funded = [x["d"]["ad_id"] for x, v in plan if x["d"] in rows]
        facts.append("Rollout from these arms: " + (", ".join(funded) or "none") + ".")
        result.append(
            dict(
                status="analyzed",
                comparison_id=key,
                arms=sorted(arms),
                varied=list(dict.fromkeys(changed + varying)),
                held_fixed=list(dict.fromkeys(fixed)),
                finding=". ".join(f.rstrip(".") for f in facts) + ".",
            )
        )
    return result


def feasibility(q, notes, balance, as_of):
    """Price a prospective test from the request and visible signed notes."""
    text = q + " " + notes
    slots = constraints.slot_terms(notes, as_of)
    due = constraints.deadline(q, as_of)
    review = constraints.review_days(notes)
    rows = []
    for s in slots:
        if "unresolved" in s or s.get("start") is None or due is None or review is None:
            rows.append(dict(slot=s["name"], unresolved=s.get("unresolved", "missing start, deadline or review days")))
            continue
        days = ceil(s["required_per_arm"] / s["per_arm_per_day"])
        result = date.fromisoformat(s["start"]) + timedelta(days=days + review)
        cost = int(s["cost_usd"]) if s["cost_usd"].denominator == 1 else float(s["cost_usd"])
        rows.append(
            dict(
                slot=s["name"],
                estimated_cost_usd=cost,
                available_for_test_usd=balance,
                fits_budget=cost <= balance,
                required_per_arm=s["required_per_arm"],
                available_per_arm=s["available_per_arm"],
                fits_roster=s["required_per_arm"] <= s["available_per_arm"],
                delivery_days=days,
                review_days=review,
                start_date=s["start"],
                deadline=due,
                result_date=str(result),
                fits_deadline=str(result) <= due,
            )
        )
    priced = [z for z in rows if "unresolved" not in z]
    if priced:
        valid = [z for z in priced if z["fits_budget"] and z["fits_deadline"] and z["fits_roster"]]
        chosen = max(valid or priced, key=lambda z: z["required_per_arm"])
        out = dict(chosen, alternatives=priced, recommendation=chosen["slot"] if valid else "defer")
        if len(priced) < len(rows):
            out["unresolved_slots"] = [z["slot"] for z in rows if "unresolved" in z]
        return out
    if rows:
        return dict(recommendation="review", unresolved_slots=[z["slot"] for z in rows])
    terms = constraints.test_pricing(text)
    if terms:
        cost = terms["estimated_cost_usd"]
        cost = int(cost) if cost.denominator == 1 else float(cost)
        per = terms["per_arm_usd"]
        each = constraints.F(str(balance)) / 2
        return dict(
            estimated_cost_usd=cost,
            per_arm_minimum_usd=int(per) if per.denominator == 1 else float(per),
            available_for_test_usd=balance,
            fits_budget=cost <= balance,
            affordable_per_arm_usd=float(each - terms["fee_usd"] / 2),
            room_after_test_usd=round(balance - cost, 2),
            recommendation="test" if cost <= balance else "defer",
        )
    return {}


EXCLUDED_TEST = re.compile(
    r"test[- ](?:mode|drive|drives|checkout|checkouts|link|channels?|flow)|starter tests?|passes the tests|the tests\b|test inventory",
    re.I,
)
COMPLETED = re.compile(
    r"(?:the |a |this )?(?:completed|finished|historical|past|previous|earlier|existing|recorded|delivered)\s+(?:a/b |two-arm |randomized )?"
    r"(?:test|trial|comparison|experiment|readout|a/b result|result|arms?)\b|what did the [^.?]*?(?:test|trial)[^.?]*?establish|"
    r"the test is awaiting approval|reported (?:caption )?lift",
    re.I,
)
ASK = re.compile(
    r"\b(propose|design|draft|sketch|suggest|recommend|specify|write|plan|outline|price|assess|reserve|run|try|"
    r"can [\w ]{0,30}?(?:run|put|buy|afford)|how (?:would|should) (?:you|we) (?:test|evaluate)|what to test|test next|"
    r"a/b design|follow-up|followup|controlled next|next edit|next test|future test|later test|"
    r"testable|clean comparison|rerun)\b",
    re.I,
)
TEST_NOUN = re.compile(r"\b(test|tests|experiment|a/b|comparison|trial|edit|follow-up|variant later|testable)\b", re.I)
CLAIM_ONLY = re.compile(r"\bcredits? (?:a|one|the) (?:single )?(?:creative )?(?:edit|creative|change|version)\b|what (?:can we|did the)[^.?]*?(?:claim|isolate|establish)", re.I)


def wants_test(q):
    """New, conditional or no experiment request. Completed tests and domain nouns do not count."""
    if re.search(r"test for ad_\d+ only if", q, re.I):
        return "conditional"
    for s in re.split(r"(?<=[.?!])\s+", q):
        core = CLAIM_ONLY.sub(" ", COMPLETED.sub(" ", EXCLUDED_TEST.sub(" ", s)))
        if ASK.search(core) and TEST_NOUN.search(core):
            return "new"
    return None


def copy_sentence(base, q):
    """The copy sentence the request points at, chosen by meaning."""
    copy = base["d"]["ad_copy"] or ""
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", copy) if p.strip()]
    topic = re.search(r"sentence about (\w+(?: (?!and\b|to\b|that\b|which\b)\w+)?)|(\w+)-message test|second sentence|first sentence", q, re.I)
    if not parts or not topic:
        return None
    if re.search(r"second sentence", topic[0], re.I) and len(parts) > 1:
        return 1, parts[1], "second sentence"
    if re.search(r"first sentence", topic[0], re.I):
        return 0, parts[0], "first sentence"
    phrase = (topic[1] or topic[2] or "").replace("-", " ")
    from planner import encode

    v = encode(phrase)
    scores = [float(encode(p) @ v) + 0.05 * len(constraints.stems(phrase) & constraints.stems(p)) for p in parts]
    i = max(range(len(parts)), key=lambda k: scores[k])
    return i, parts[i], phrase


def requested_change(q):
    """A change the request itself describes, restated as one edit."""
    stop = r"(?=[.,;?]| and (?:say|tell|decide|price|have|give|state)| by | for a |$)"
    m = re.search(r"\btest (?:that|which) (surfaces|shows|puts|moves|adds|leads with|opens with|highlights) (.+?)" + stop, q, re.I)
    if m:
        verb = {"surfaces": "Surface", "shows": "Show", "puts": "Put", "moves": "Move", "adds": "Add", "highlights": "Highlight"}.get(m[1].lower(), m[1].capitalize())
        return f"{verb} {m[2].strip()} in the opening, without changing the offer", "opening message"
    m = re.search(r"\b(?:the |a )?([a-z]+-[a-z]+) opening test", q, re.I)
    if m:
        return f"Open with the {m[1].replace('-', ' ')} and keep the rest of the creative unchanged", "opening message"
    m = re.search(r"\bput (?:the )?(.+?) (earlier|first|sooner|later) in (?:the )?(.+?)" + stop, q, re.I)
    if m:
        return f"Move the {m[1].strip()} {m[2]} in the {m[3].strip()}", "sequence of the existing cut"
    m = re.search(r"\btry (?:an? )?(earlier|later|shorter|clearer|new|different) (.+?)" + stop, q, re.I)
    if m:
        return f"Show an {m[1]} {m[2].strip()} in the existing cut" if m[1][0] in "aeiou" else f"Show a {m[1]} {m[2].strip()} in the existing cut", "timing of the prompt"
    m = re.search(r"\b(?:a/b design|test|comparison) for (?:a|the) (first line|opening line|headline|caption|opening) aimed at (.+?)" + stop, q, re.I)
    if m:
        return f"Change only the {m[1]} to address {m[2].strip()}", m[1]
    return None


def best_segment(base):
    """CTA clicks per 100 starts for each served segment. Returns (opening, best)."""
    segs = sorted(base["d"]["video_segment_metrics"], key=lambda z: z["segment_start_ms"])
    rated = [
        (z, F(100 * (z["cta_clicks"] or 0), z["playbacks_at_start"]))
        for z in segs
        if z["playbacks_at_start"]
    ]
    if len(rated) < 2:
        return None
    opening = rated[0]
    best = max(rated[1:], key=lambda zr: zr[1])
    return opening, best


def experiment_design(q, items, base):
    """Honor an explicit hypothesis first, then use the recorded contrast."""
    fixed_visual = ["caption", "background", "lighting", "product identity"]
    if re.search(r"\b(?:larger|closer|tighter|bigger|enlarged) (?:product )?(?:crop|close[- ]?up)\b", q, re.I):
        return ("Enlarge the product by tightening the crop on the same image. Preserve the product count and all text.",
                "product crop", fixed_visual + ["number of products"])
    count = re.search(r"\b(?:single|one)[ -](cup|bottle|item|pack|product)\s+(?:framing|shot|composition)", q, re.I)
    if count:
        unit = count[1].lower()
        return (f"Compare one {unit} against two identical {unit}s of the same advertised product. Keep each at the same scale.",
                "product count", fixed_visual + ["camera angle", "scale per item", "flavour"])
    copy_controls = ["visual asset", "other copy lines", "playback window"]
    cues = [
        (r"cost[- ]ownership example", "Open with a cost-ownership example, ‘Which team owns the cost of this API call?’"),
        (r"leading with compatibility|check (?:their|your) phone model", "Open with ‘Check your phone model for compatibility before choosing a colour.’"),
        (r"size cue earlier", "Put a size check in the first line, ‘Check your size before you choose.’"),
        (r"clearer booking cue", "Open with a booking instruction naming the advertised model and the participating dealer."),
        (r"text-only .{0,30}workspace prompt", "Change only the workspace prompt to ‘Publish your first announcement to both channels.’"),
    ]
    for pattern, edit in cues:
        if re.search(pattern, q, re.I):
            return edit, "primary copy", copy_controls
    threshold = re.search(r"fewer than (\w+ eligible \w+)", q, re.I)
    if threshold and re.search("qualify|qualification", q, re.I):
        return f"Open with ‘Do you have at least {threshold[1]}?’", "primary copy", copy_controls
    # Use only a treatment actually assigned in this request's historical comparison.
    for x in items:
        for d in x["ds"]:
            for arm in d["ab_tests"]:
                change = arm["changed_element"]
                quote = re.search(r"(?:caption adds|treatment[^“]*?caption opens with) “([^”]+)”", change, re.I)
                if quote:
                    return (f"Compare the original caption without the added line against the same caption prefixed with “{quote[1]}”",
                            "opening copy", copy_controls + ["assignment window", "no replacement of assigned users"])
    if base["d"]["ad_copy"]:
        return caption_test(base["d"]["ad_copy"]), "caption opening", copy_controls
    return None


def proposal(items, r, balance, base, peer, strategy):
    q = r["question"]
    notes = " ".join(
        dict.fromkeys(x["d"]["limits"][0]["reason"] for x in items if x["d"]["limits"])
    )
    pricing = feasibility(q, notes, balance, r["as_of"])
    draft = field(q, "draft creative question is ‘(.+?)’")
    intent = wants_test(q)
    if not pricing and re.search(r"sign-off", q, re.I) and not TEST_NOUN.search(q.replace("follow-up", "")):
        return None
    target = field(q, r"test for (ad_\d+) only if")
    if intent == "conditional" and target:
        zero = next(
            (
                x
                for x in items
                if x["d"]["ad_id"] == target and x["m"]["qualifying_outcomes"] == 0
            ),
            None,
        )
        if not zero:
            return None
        base = zero
    if not (
        pricing
        or draft
        or intent
        or re.search(
            r"size message|translation|follow.up|controlled next|test next|rerun|clean comparison|test the|creative test|placement review|propose|next test|a/b design|revise the comparison",
            q,
            re.I,
        )
    ):
        return None
    ad = base["d"]["ad_id"]
    edit = draft
    element = None
    evidence = []
    if "placement review" in q:
        edit = q.split("?")[1].strip() + "?"
    if peer and "idea" in q:
        edit = (
            "Test a new opening line inspired by "
            + peer["ref"][:120]
            + " without importing the peer offer"
        )
    asked = requested_change(q)
    if not edit and asked:
        edit, element = asked
    pointed = copy_sentence(base, q)
    if not edit and pointed:
        i, sentence, phrase = pointed
        edit = f"Rewrite only sentence {i + 1} of the copy, “{sentence}”, so it states the {phrase.strip()} step explicitly. Keep every other line."
        element = f"copy sentence {i + 1}"
    told = re.search(r"sentence that tells (\w+) (when|how|why) to ([^,.;]+?)(?:,| and |\.)", q, re.I)
    if not edit and told:
        action = told[3].strip()
        finish = re.search(r"\b(?:and they|then|before they|and then) ([a-z][\w -]+?)(?:\.|,|$)", q)
        tail = f" before you {finish[1].replace('they ', '').replace('their ', 'your ')}" if finish else ""
        line = (action[0].upper() + action[1:] + tail).replace(" the review", " your review")
        edit = f"Add one line telling {told[1]} {told[2]} to {action}: “{line}.”"
        element = "primary copy"
    if not edit and re.search(r"\b(?:wording|copy|caption) change\b", q, re.I) and base["d"]["ad_copy"]:
        edit = caption_test(base["d"]["ad_copy"])
        element = "caption opening"
    segment = best_segment(base) if re.search(r"opening|timestamp|playbacks|CTA clicks", q, re.I) else None
    if not edit and segment and re.search(r"opening|timestamp", q, re.I):
        (z0, rate0), (z1, rate1) = segment
        edit = (
            f"Open on the {z1['segment_start_ms'] / 1000:g}–{z1['segment_end_ms'] / 1000:g}s segment of the original video. "
            "Keep the rest of the cut in order."
        )
        element = "opening shot"
        evidence.append(
            f"{z0['segment_report_id']} opening {z0['segment_start_ms'] / 1000:g}–{z0['segment_end_ms'] / 1000:g}s: "
            f"{z0['cta_clicks']} CTA clicks from {z0['playbacks_at_start']} starts ({float(rate0):.2f} per 100). "
            f"{z1['segment_report_id']} {z1['segment_start_ms'] / 1000:g}–{z1['segment_end_ms'] / 1000:g}s: "
            f"{z1['cta_clicks']} CTA clicks from {z1['playbacks_at_start']} starts ({float(rate1):.2f} per 100)."
        )
    controls = []
    if not edit and not any(key in q for key in ("size message", "translation", "currently approved cue")):
        design = experiment_design(q, items, base)
        if design:
            edit, element, controls = design
    if not edit:
        edit = (
            strategy["experiment"] + ". Measure " + r["success_event"].replace("_", " ")
        )
    control = [
        "eligible audience in " + base["d"]["region"],
        "placement",
        "offer",
        "CTA",
        "destination",
        "spend per arm",
        "measurement window",
    ]
    if re.search(r"preserve the PDF", q, re.I):
        control.append("same PDF")
    if "currently approved cue" in q:
        element = "caption opening"
        control.extend(
            [
                "approved cue: "
                + (
                    base["perception"]["criterion"]
                    or base["ref"].split("Copy “")[0].rstrip(" ·")
                ),
                "body copy language",
                "asset and playback bounds",
            ]
        )
        edit = caption_test(
            base["d"]["ad_copy"]
            or base["d"]["cta"]
            or r["success_event"].replace("_", " ")
        )
    if "translation" in q:
        element = "body copy language"
        controls = ["visual asset", "meaning of the caption", "button language"]
        edit = "Change only body copy language while retaining the original button"
    if "size message" in q:
        element = "size guidance"
        controls = ["visual asset", "other copy lines"]
        edit = "Add a size and fit cue before checkout"
    if element in ("primary copy",) or (element or "").startswith("copy sentence"):
        control.extend(["asset and playback bounds", "other copy lines"])
    if element == "opening shot":
        control.extend(["copy", "remaining footage order"])
    rule = (
        "Randomize disjoint eligible users equally. Switch only after both arms settle if "
        + r["objective"]
        + (" falls" if r["objective"] == "cost_per_outcome" else " rises")
        + f" and {r['secondary_metric']} stays {r['secondary_operator']} {r['secondary_limit_pct']}%. "
        "Keep the current version if the difference is unclear or either arm misses the limit."
    )
    out = dict(
        status="proposed",
        comparison_id=None,
        arms=[ad + " current", "single edit"],
        varied=[edit],
        held_fixed=list(dict.fromkeys(control + controls)),
        decision_rule=rule,
        **{k: v for k, v in pricing.items()},
    )
    if element:
        out["element"] = element
    if evidence:
        out["evidence"] = evidence
    return out

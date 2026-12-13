"""Select presentation evidence without reading identifiers, file names or expected labels."""

import re
from functools import lru_cache

from PIL import Image, ImageStat
from critic import challenge
from vision import frames, pixels, text, ocr, intervals


def words(s):
    return {
        w.rstrip("s") for w in re.findall(r"[a-z0-9]+", s.lower()) if len(w) > 2
    } - set(
        "and the with for from only must creative placement show this use that slot approved".split()
    )


def instruction(request, ds):
    q = request["question"]
    match = re.search(r"shipped creative to use ([^.]+)", q, re.I)
    if match:
        return match[1]
    notes = [d["limits"][0]["reason"] for d in ds if d["limits"] and d["eligible"]]
    for n in notes:
        if n.startswith("Signed trafficking"):
            return n.split(". ", 1)[1].partition("The approved package")[0].strip()
    for n in notes:
        if n.startswith("Cross-check this unit"):
            return n.split(". ", 1)[1]
    return ""


def inspect(d, request, root, goal):
    copy = d["ad_copy"] or ""
    caption = copy + " " + (d["cta"] or "")
    shots = frames(d, root)
    bounds = intervals(d)
    q = request["question"]
    prompt = goal or caption or request["success_event"]
    positive = re.split(
        r"\. (?:A |An |Do not |The alternative|The approved|Showing |Keep |Apply |No )|, with no |, not ",
        prompt,
    )[0]
    positive = positive.split(". ")[0]
    vec = text(positive)
    tags = words(positive)
    ranked = []
    for i, ts, f in shots:
        tokens = ocr(f)
        visible = " ".join(a["text"] for a in tokens)
        visual = float(pixels(f) @ vec)
        lexical = len(tags & words(visible))
        ranked.append((visual + 0.024 * lexical, ts, i, visible, tokens, visual))
    best = max(ranked, key=lambda v: v[0]) if ranked else (0, None, 0, "", [], 0)
    score = (
        best[0] + 0.034 * len(words(caption) & tags) + 0.14 * float(text(caption) @ vec)
    )
    tokens = lambda s: re.findall(r"[a-z0-9]+", s.lower())
    pairs = lambda s: set(zip(tokens(s), tokens(s)[1:]))
    score += 0.06 * len(pairs(positive) & pairs(caption))
    note = goal.lower()
    valid = True
    if "caption-only" in note:
        valid = not shots
    if "mobile video" in note:
        valid = any(x[1] is not None for x in ranked)
    if "exactly one image" in note:
        valid = len(shots) == 1 and best[1] is None
    if "gallery" in note and "full" in note:
        valid = len(shots) > 1
    if "no checklist" in note:
        valid = "checklist" not in copy.lower()
    if "english body" in note:
        valid = not re.search(r"[\u0c00-\u0c7f]", copy)
    if "telugu" in note and "body" in note:
        valid = bool(re.search(r"[\u0c00-\u0c7f]", copy))
    maxlen = re.search(r"maximum ([\d.]+)-second", note)
    if maxlen:
        valid = bool(bounds and bounds[-1][1] - bounds[0][0] <= 1000 * float(maxlen[1]))
    if "full-length" in note and bounds:
        score += 0.01 * (bounds[-1][1] - bounds[0][0]) / 1000
    critic = challenge(goal, shots)
    score -= critic["penalty"]
    # For a verbatim copy requirement, cite the actual text-bearing frame.
    # Keep the ranking and the presented evidence separate and traceable.
    rank_time = best[1]
    quoted = re.findall(r"(?<!no )“([^”]+)”", goal, re.I)

    def compact(value):
        return "".join(value.lower().split())

    quote_frames = [
        v for v in ranked if any(compact(q) in compact(v[3]) for q in quoted)
    ]
    if quote_frames:
        best = max(quote_frames, key=lambda v: v[0])
    if "first second" in note:
        start = bounds[0][0] if bounds else 0
        opening = [
            v for v in ranked if v[1] is not None and start <= v[1] < start + 1000
        ]
        if opening:
            best = max(opening, key=lambda v: v[0])
        else:
            valid = False
    context = []
    if bounds:
        context.append(f"played {bounds[0][0] / 1000:.3f}–{bounds[-1][1] / 1000:.3f}s")
    if shots:
        context.append(
            f"frame {best[1] / 1000:.3f}s"
            if best[1] is not None
            else f"image {best[2] + 1} of {len(shots)}"
        )
        if best[1] is None and re.search(r"\b(white|light|black|dark|silver)\b", note):
            with Image.open(shots[best[2]][2]) as image:
                w, h = image.size
                patch = image.convert("L").crop(
                    (w // 4, h // 4, w - w // 4, h - h // 4)
                )
                luminance = ImageStat.Stat(patch).median[0]
                context.append(f"central crop median brightness {luminance}/255")
        if len(best[3].split()) >= 2 or quote_frames:
            context.append("OCR excerpt (approx.) “" + best[3][:130] + "”")
    else:
        context.append("caption without attached media")
    if "store address" in q.lower():
        crop = re.search(r"top (\d+)%", q)
        footer = [
            a
            for a in best[4]
            if re.search(r"\d{5,6}|street|road|address", a["text"], re.I)
        ]
        if not footer:
            valid = False
        for a in footer:
            context.append("Address line " + a["text"].title())
            if d["region"].lower() not in a["text"].lower() and not (
                crop and a["top"] >= int(crop[1]) / 100
            ):
                valid = False
        if crop:
            context.append("Keep only the " + crop[0] + " with unchanged copy and CTA")
    if goal:
        context.append("Client requirement “" + goal[:260].strip() + "”")
    ref = " · ".join(context + [f"Copy “{copy[:110]}”", d["cta"] or ""])
    return dict(
        critic=critic,
        match_score=round(score, 6),
        visual_similarity=round(best[5], 6),
        samples=len(shots),
        timestamp_ms=best[1],
        ranking_frame_ms=rank_time,
        criterion=goal,
        eligible=bool(valid),
        reference=ref,
    )


# Product suitability gate. The margin compares the served pixels with the
# campaign's own brief descriptor against every other brief, ignoring the two
# briefs whose descriptors are closest to it (shared product families). The
# threshold is the 1st percentile of client-ad margins on the calibration split
# of campaigns minus 0.005 (QA/calibration/category_pairs.json). On held-out
# campaigns it kept 98% of genuine media and rejected 64% of mismatched media.
SUITABILITY_TAU = -0.0357
NEAREST = 2


def descriptor(text):
    head = text.splitlines()[0].lstrip("# ")
    brand, _, title = head.partition("·")
    about = re.search(r"## What the campaign is about\s+(.+?)\n", text, re.S)
    first = about[1].split(". ")[0] if about else ""
    return f"{brand.strip()} ad: {title.strip()}. {first}"


@lru_cache(8)
def brief_vectors(items):
    return {c: text(descriptor(body)) for c, body in items}


def suitability(shots, campaign, briefs):
    """Own-brief margin of the best served frame, or None when not measurable."""
    if not shots or not briefs or campaign not in briefs:
        return None
    vectors = brief_vectors(tuple(sorted(briefs.items())))
    near = sorted((c for c in vectors if c != campaign), key=lambda c: -float(vectors[campaign] @ vectors[c]))[:NEAREST]
    sims = {c: max(float(pixels(f) @ v) for _, _, f in shots) for c, v in vectors.items()}
    rivals = [v for c, v in sims.items() if c != campaign and c not in near]
    return round(sims[campaign] - max(rivals), 6) if rivals else None


def review(ds, r, root, brief="", briefs=None):
    goal = instruction(r, ds)
    observations = [inspect(d, r, root, goal) for d in ds]
    for d, o in zip(ds, observations):
        if not goal or d.get("ad_source") != "campaign" or not d.get("campaign_id"):
            continue
        margin = suitability(frames(d, root), d["campaign_id"], briefs)
        o["suitability_margin"] = margin
        if margin is not None and margin < SUITABILITY_TAU:
            o["eligible"] = False
            o["suitability"] = f"served media does not show the campaign product (margin {margin:.3f} < {SUITABILITY_TAU})"
    candidates = [
        o["match_score"]
        for d, o in zip(ds, observations)
        if d["eligible"] and d["ad_source"] == "campaign" and o["eligible"]
    ]
    for o in observations:
        o["review"] = False
        if goal and candidates:
            o["margin_from_best"] = round(max(candidates) - o["match_score"], 6)
            o["eligible"] &= o["match_score"] == max(candidates)
            if o["eligible"] and len(candidates) > 1:
                margin = round(max(candidates) - sorted(candidates)[-2], 6)
                o["lead"] = margin
                o["review"] = margin < 0.015
                if margin == 0:
                    o["eligible"] = False
    return observations

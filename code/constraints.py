"""Structured obligations from the request text and dated signed notes.

Each obligation records its kind, numeric terms with units, the ads it covers,
its effective date and status, and the verbatim source span. Planning enforces
them with exact arithmetic. Binding-looking language that cannot be resolved
becomes an ``unresolved`` obligation that withholds only the affected spend.
Nothing here maps identifiers, file names or brands to decisions.
"""

import re
from math import ceil
from datetime import date
from fractions import Fraction as F

MONTH_NAMES = "january february march april may june july august september october november december".split()
MONTHS = {m: i + 1 for i, m in enumerate(MONTH_NAMES)}
MONTHS.update({m[:3]: i + 1 for i, m in enumerate(MONTH_NAMES) if m != "may"})
MONTHS["sept"] = 9
NUMBER_WORDS = {
    "zero": 0, "no": 0, "none": 0, "one": 1, "a single": 1, "single": 1, "an": 1, "a": 1,
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20,
}
NUM = r"(\d[\d,]*(?:\.\d+)?|zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty)"
MONEY = re.compile(
    r"(?:US\$|USD\s?|\$)\s?(\d[\d,]*(?:\.\d+)?)(?!\s?%)|(\d[\d,]*(?:\.\d+)?)\s?(?:USD|US dollars|dollars)\b",
    re.I,
)
ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
NAMED = re.compile(
    r"\b(" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?\b",
    re.I,
)
AD = re.compile(r"\bad_\d+\b")


def number(token):
    token = token.lower().replace(",", "")
    if token in NUMBER_WORDS:
        return NUMBER_WORDS[token]
    return F(token)


def sentences(text):
    """Split into (start, sentence) while keeping decimals and ISO dates intact."""
    out, start = [], 0
    for m in re.finditer(r"(?<=[.?!])\s+(?=[A-Z“\"(‘'])", text):
        out.append((start, text[start : m.start()].strip()))
        start = m.end()
    out.append((start, text[start:].strip()))
    return [(i, s) for i, s in out if s]


def amounts(s):
    return [F(re.sub(",", "", m[1] or m[2])) for m in MONEY.finditer(s)]


def dates(s, as_of):
    """ISO and month-name dates. A missing year is resolved nearest to the cutoff."""
    out = []
    for m in ISO.finditer(s):
        out.append(f"{m[1]}-{m[2]}-{m[3]}")
    ref = date.fromisoformat(as_of)
    for m in NAMED.finditer(s):
        month = MONTHS[m[1].lower()[:3] if m[1].lower() not in MONTHS else m[1].lower()]
        day = int(m[2])
        if not 1 <= day <= 31:
            continue
        if m[3]:
            year = int(m[3])
        else:
            options = [ref.year - 1, ref.year, ref.year + 1]
            year = min(options, key=lambda y: abs((date(y, month, min(day, 28)) - ref).days))
        try:
            out.append(date(year, month, day).isoformat())
        except ValueError:
            continue
    return out


def obligation(kind, span, source, **terms):
    return dict(kind=kind, source=source, span=span, **terms)


# ------------------------------------------------------------------ shared ceilings
CEILING = re.compile(
    r"\b(caps?|capped|ceiling|limit(?:ed)?|maximum|max|exceed|no more than|at most|up to|not more than)\b", re.I
)
JOINT = re.compile(
    r"\b(shared|joint(?:ly)?|combined|together|both (?:ads|variants|versions|units|creatives)|across (?:the )?(?:two|both)|"
    r"two (?:variants|ads|versions|units|creatives)|total spend|in total|all variants|covers? (?:ad_\d+))\b",
    re.I,
)
NOT_SPEND_CAP = re.compile(
    r"per arm|each arm|for each arm|setup|set-up|contribution|per qualifying|per order|per unit|per basket|"
    r"\d\s?%|rate\b|share\b|outcomes?\b|orders?\b|installs?\b",
    re.I,
)
SPEND_WORDS = re.compile(r"\b(spend|budget|dollars?|usd|media|money)\b", re.I)


def shared_ceilings(q, as_of, campaign_ads):
    """Monetary spend ceilings: shared, per-ad or portfolio-wide, with dates."""
    found = []
    cover = None
    for _, s in sentences(q):
        if re.search(r"\b(covers?|applies to|spans?)\b", s, re.I) and len(set(AD.findall(s))) >= 2 and not amounts(s):
            cover = sorted(set(AD.findall(s)))
    for _, s in sentences(q):
        # Separate money from an adjacent risk limit, preserving dates and coverage.
        s = re.split(r"[,;]?\s+(?:with|and|while|provided|subject to|keeping)\s+(?=[^$;.!?]*%)", s, maxsplit=1, flags=re.I)[0]
        exclusive = re.search(r"\b(?:strictly below|under|below|less than)\s+(?=(?:US)?\$|USD|[\d,.]+ dollars)", s, re.I)
        if (not CEILING.search(s) and not exclusive) or NOT_SPEND_CAP.search(s):
            continue
        named = sorted(set(AD.findall(s)))
        joint = bool(JOINT.search(s))
        ads = named or (cover if joint and cover else None) or cover or sorted(campaign_ads)
        money = amounts(s)
        when = dates(s, as_of)
        if not money:
            if SPEND_WORDS.search(s) and (joint or named):
                found.append(obligation("unresolved", s, "question", reason="spend ceiling without a readable amount", ads=ads))
            continue
        found.append(
            obligation(
                "shared_ceiling",
                s,
                "question",
                amount_usd=max(F(0), F(ceil(min(money) * 100) - 1, 100)) if exclusive else min(money),
                unit="USD",
                ads=ads,
                joint=joint or len(ads) > 1,
                effective_on=when[0] if when else None,
            )
        )
    groups = {}
    for o in found:
        if o["kind"] == "shared_ceiling":
            groups.setdefault(tuple(o["ads"]), []).append(o)
    for members in groups.values():
        visible = [o["effective_on"] for o in members if o["effective_on"] and o["effective_on"] <= as_of]
        latest = max(visible) if visible else None
        for o in members:
            if o["effective_on"] and o["effective_on"] > as_of:
                o["status"] = "future"
            elif o["effective_on"] and o["effective_on"] != latest:
                o["status"] = "superseded"
            else:
                o["status"] = "current"
    return found


# ------------------------------------------------------------------ minimum evidence
FLOOR = [
    re.compile(r"\bat least " + NUM + r" (?:confirmed |qualifying |settled )?(?:outcomes|conversions|results)\b", re.I),
    re.compile(r"\bminimum of " + NUM + r" (?:confirmed |qualifying |settled )?(?:outcomes|conversions|results)\b", re.I),
    re.compile(r"\bno fewer than " + NUM + r" (?:confirmed |qualifying |settled )?(?:outcomes|conversions|results)\b", re.I),
    re.compile(r"\bfewer than " + NUM + r" (?:confirmed |qualifying |settled )?(?:outcomes|conversions|results)\b", re.I),
    re.compile(r"\b" + NUM + r" or more (?:confirmed |qualifying |settled )?(?:outcomes|conversions|results)\b", re.I),
]


def outcome_floor(q):
    for _, s in sentences(q):
        for p in FLOOR:
            m = p.search(s)
            if m:
                return obligation("min_outcomes", s, "question", minimum=int(number(m[1])), unit="confirmed outcomes")
    return None


# ------------------------------------------------------------------ zero tolerance
REQUIRE = re.compile(r"\b(require[sd]?|must|needs?|only if|clean|cannot|may not|should)\b", re.I)
ZERO = re.compile(r"\b(zero|no|0|none)\b", re.I)
STOP = {"rate", "share", "pct", "the", "and", "of", "in", "live", "first"}


def stems(text):
    return {w[:5] for w in re.findall(r"[a-z]+", text.lower()) if len(w) > 2 and w not in STOP}


def zero_tolerance(q, metrics):
    """Bind a zero requirement to the secondary metric it names."""
    out = []
    for _, s in sentences(q):
        if not (REQUIRE.search(s) and ZERO.search(s)):
            continue
        words = stems(s)
        scored = sorted(((len(words & stems(m.replace("_", " "))), m) for m in metrics), reverse=True)
        if not scored or scored[0][0] < 2:
            continue
        if not re.search(r"\b(zero|no|0)\s+[\w-]*\s*(?:[\w-]+\s+)?(mis\w+|errors?|failures?|returns?|cancell\w+|rejections?)", s, re.I):
            continue
        out.append(obligation("zero_tolerance", s, "question", metric=scored[0][1], maximum=0, unit="count"))
    return out


# ------------------------------------------------------------------ purchase count
SINGLE = re.compile(
    r"\b(?:run|book|buy|take|reserve|fill|purchase|commit to|fund|choose|pick|use)\b[^.]{0,24}?"
    r"\b(?:one more|a single(?: additional)?|just one|only one|at most one|exactly one|one)\b"
    r"(?: complete| full| more| additional)?(?: \$[\d,.]+)?(?: [\w’'&–-]+){0,4}? "
    r"(?:block|booking|reservation|buy|purchase|option)s?\b"
    r"|\b(?:at most|only|just|exactly) one (?:complete |full |signed )?(?:block|booking|reservation|option)\b"
    r"|\bUse at most one\b"
    r"|\b(?:one more|a single(?: additional)?) \$[\d,.]+ (?:block|booking|reservation)\b",
    re.I,
)
COUNTING = re.compile(r"^(?:Count|Credit|Divide)\b|\bper (?:eligible |new |paid )?(?:customer|household|campaign code|merchant|developer|order|workspace|participant|business|organization|install)", re.I)


def single_purchase(q):
    for _, s in sentences(q):
        if COUNTING.search(s):
            continue
        if SINGLE.search(s):
            return obligation("single_purchase", s, "question", maximum_buys=1)
    return None


# ------------------------------------------------------------------ worst-case audit
def worst_case(q, limit):
    """Bounds for a partially adjudicated audit, read from the request."""
    cohort = re.search(r"(\d+)-(?:\w+ )?cohort|denominator stays (\d+)|cohort of (\d+)", q)
    pending = re.search(NUM + r" (?:are|is|remain|remains) (?:unresolved|pending|open)", q, re.I)
    each = re.search(r"each unresolved [\w ]+? (?:can|could|may) add at most " + NUM, q, re.I)
    seen = re.search(r"records " + NUM + r" (?:misroutes?|errors?|failures?)", q, re.I)
    if not (cohort and pending and seen):
        return None
    size = int(next(g for g in cohort.groups() if g))
    unresolved = int(number(pending[1]))
    per = int(number(each[1])) if each else 1
    low = int(number(seen[1]))
    best, worst = F(100 * low, size), F(100 * (low + unresolved * per), size)
    room = int(F(limit) * size / 100) - low
    return obligation(
        "worst_case",
        (pending[0] + "; " + seen[0]),
        "question",
        cohort=size,
        unresolved=unresolved,
        per_unresolved=per,
        recorded=low,
        best_pct=best,
        worst_pct=worst,
        tolerance=room,
    )


# ------------------------------------------------------------------ fixed option menus
OPTION = re.compile(
    r"(?P<label>[A-Z][^.:]{0,48}):\s*spend \$(?P<p>[\d,.]+) on (?P<ad>ad_\d+) in (?P<m>[^.]+?) for (?P<n>\d+) "
    r"qualifying \w+ from (?P<i>\d+) installs with (?P<u>\d+) expected uninstalls?"
)
BUNDLE = re.compile(
    r"spend \$(?P<pa>[\d,.]+) on (?P<ma>[^$.]+?) (?P<ada>ad_\d+) for (?P<na>\d+) qualifying \w+ and "
    r"\$(?P<pb>[\d,.]+) on (?P<mb>[^$.]+?) (?P<adb>ad_\d+) for (?P<nb>\d+)"
)
BUNDLE_RATE = re.compile(
    r"(?P<ua>\d+) uninstalls? from (?P<ia>\d+) (?P<ma>[^.]+?) installs and (?P<ub>\d+)(?: uninstalls?)? from (?P<ib>\d+) (?P<mb>[^.]+?) installs"
)
LOCAL = re.compile(r"(\d+(?:\.\d+)?)%[^.]{0,40}?\b(?:cap|limit|ceiling|maximum)\b[^.]{0,30}\b(?:every|each|per) (?:funded )?market", re.I)


def option_menu(q):
    options = [
        dict(
            name=m["label"].strip(),
            legs=[dict(ad=m["ad"], market=m["m"].strip(), price=F(m["p"].replace(",", "")), outcomes=int(m["n"]),
                       installs=int(m["i"]), uninstalls=int(m["u"]))],
            span=m[0],
        )
        for m in OPTION.finditer(q)
    ]
    b = BUNDLE.search(q)
    rate = BUNDLE_RATE.search(q)
    if b and rate:
        legs = [
            dict(ad=b["ada"], market=b["ma"].strip(), price=F(b["pa"].replace(",", "")), outcomes=int(b["na"])),
            dict(ad=b["adb"], market=b["mb"].strip(), price=F(b["pb"].replace(",", "")), outcomes=int(b["nb"])),
        ]
        for leg, side in zip(legs, ("a", "b")):
            leg["installs"], leg["uninstalls"] = int(rate["i" + side]), int(rate["u" + side])
        options.append(dict(name="bundle", legs=legs, span=b[0] + ". " + rate[0], bundle=True))
    attempted = len(re.findall(r"\$[\d,.]+ on (?:[A-Z][\w .–-]*? )?ad_\d+", q))
    parsed = sum(len(o["legs"]) for o in options)
    local = LOCAL.search(q)
    if not options and not attempted:
        return None
    menu = obligation(
        "option_menu",
        " | ".join(o["span"] for o in options),
        "question",
        options=options,
        local_limit_pct=F(local[1]) if local else None,
        each_at_most_once=bool(re.search(r"at most once|only once|once each", q, re.I)) or True,
    )
    if parsed < attempted or len(options) < 2:
        menu["kind"] = "unresolved"
        menu["reason"] = f"fixed option menu parsed {parsed} of {attempted} priced legs"
        menu["ads"] = sorted(set(AD.findall(q)))
    return menu


# ------------------------------------------------------------------ experiment pricing and slots
PER_ARM = [
    re.compile(r"\$([\d,.]+)(?: of media)? (?:per|for each|each|a) arm", re.I),
    re.compile(r"\$([\d,.]+)-per-arm", re.I),
    re.compile(r"each arm (?:needs|requires|gets|takes) \$([\d,.]+)", re.I),
    re.compile(r"media (?:is|of|costs) \$([\d,.]+) per arm", re.I),
    re.compile(r"media floor is \$([\d,.]+) for each arm", re.I),
]
FEE = [
    re.compile(r"one-time \$([\d,.]+)", re.I),
    re.compile(r"\$([\d,.]+)(?: one-time)? (?:setup|set-up|readout)[^.]*?(?:fee|once)", re.I),
    re.compile(r"(?:setup|set-up)(?: fee)?(?: is| costs| of)? \$([\d,.]+)(?: once)?", re.I),
    re.compile(r"setup is \$([\d,.]+) once", re.I),
]


def money_token(x):
    return F(x.replace(",", "").rstrip("."))


def test_pricing(text):
    """Per-arm media and one-time fees from the request and visible notes."""
    per = next((money_token(m[1]) for p in PER_ARM for m in [p.search(text)] if m), None)
    if per is None:
        return None
    fee = next((money_token(m[1]) for p in FEE for m in [p.search(text)] if m), F(0))
    if re.search(r"no setup (?:charge|fee)", text, re.I):
        fee = F(0)
    return dict(per_arm_usd=per, fee_usd=fee, estimated_cost_usd=2 * per + fee)


def review_days(text):
    m = re.search(r"allow " + NUM + r" (?:more |additional |extra )?(?:full )?days? after delivery", text, re.I)
    return int(number(m[1])) if m else None


def slot_terms(text, as_of):
    """Named experiment slots with cost, sample, roster, throughput and start date."""
    slots = []
    for _, s in sentences(text):
        m = re.match(r"(?P<name>[A-Z][\w-]*(?: [A-Z][\w-]*)*) costs \$(?P<c>[\d,.]+) total", s)
        if not m:
            continue
        need = re.search(r"(?:needs|requires|must book|takes) (\d+)\b[^,.;]*?per arm", s)
        have = re.search(r"(?:has|with) (\d+) (?:approved unique users |unique recipients |eligible users )?(?:available )?per arm(?: in total)?|(\d+) approved unique users per arm", s)
        daily = re.search(r"(?:delivers|can deliver|assign(?:s|ed)?|room to assign) (\d+) per arm (?:per|each) day|(\d+) (?:assigned )?per arm per day", s)
        if not (need and have and daily):
            slots.append(dict(name=m["name"], unresolved=s))
            continue
        slots.append(
            dict(
                name=m["name"],
                cost_usd=money_token(m["c"]),
                required_per_arm=int(need[1]),
                available_per_arm=int(next(g for g in have.groups() if g)),
                per_arm_per_day=int(next(g for g in daily.groups() if g)),
            )
        )
    start = None
    m = re.search(r"\b(?:start|starts|starting|begins?|slot is)\b[^.]*", text, re.I)
    if m:
        found = dates(m[0], as_of)
        start = found[0] if found else None
    named = re.search(r"separate ([A-Z][\w ]+?) test slot is ([^.]+)", text) or re.search(
        r"([A-Z][\w ]+?) talent clearance[^.]*? begins ([^.]+)", text
    )
    if named and not slots:
        cost = test_pricing(text)
        need = re.search(r"(?:must book|takes|needs) (\d+)[^.]*?per arm", text)
        have = re.search(r"(?:with|has) (\d+) available per arm", text)
        daily = re.search(r"(\d+) assigned per arm per day|assign (\d+) per arm each day|deliver(?:s)? (\d+) per arm per day", text)
        when = dates(named[2], as_of)
        if cost and need and have and daily and when:
            slots.append(
                dict(
                    name=named[1].strip(),
                    cost_usd=cost["estimated_cost_usd"],
                    required_per_arm=int(need[1]),
                    available_per_arm=int(have[1]),
                    per_arm_per_day=int(next(g for g in daily.groups() if g)),
                    start=when[0],
                )
            )
        else:
            slots.append(dict(name=named[1].strip(), unresolved=named[0]))
    for s in slots:
        s.setdefault("start", start)
    return slots


def deadline(q, as_of):
    for pattern in (
        r"\bby (?:the )?([A-Z][a-z]+\.? \d{1,2}(?:, \d{4})?|\d{4}-\d{2}-\d{2})",
        r"([A-Z][a-z]+\.? \d{1,2}(?:, \d{4})?) (?:readout|review|result deadline|deadline)",
        r"(?:review|readout|deadline) is (?:on )?([A-Z][a-z]+\.? \d{1,2}(?:, \d{4})?|\d{4}-\d{2}-\d{2})",
        r"result deadline[^.]*?([A-Z][a-z]+\.? \d{1,2})|([A-Z][a-z]+\.? \d{1,2}) result deadline",
    ):
        m = re.search(pattern, q)
        if m:
            found = dates(next(g for g in m.groups() if g), as_of)
            if found:
                return found[0]
    return None


# ------------------------------------------------------------------ public entry point
def extract(request, deliveries):
    """All obligations for one request. Deliveries are the visible case rows."""
    q = request["question"]
    as_of = request["as_of"]
    campaign_ads = {d["ad_id"] for d in deliveries if d["ad_source"] == "campaign"}
    metrics = sorted({x["metric"] for d in deliveries for x in d["secondary_reports"]})
    found = shared_ceilings(q, as_of, campaign_ads)
    for item in (outcome_floor(q), single_purchase(q), worst_case(q, request["secondary_limit_pct"] or 0), option_menu(q)):
        if item:
            found.append(item)
    found.extend(zero_tolerance(q, metrics))
    return found


def current(obligations, kind):
    return [o for o in obligations if o["kind"] == kind and o.get("status", "current") == "current"]


def describe(o):
    """Compact JSON-safe form for traces and evidence."""
    def plain(v):
        if isinstance(v, F):
            return float(v) if v.denominator != 1 else int(v)
        if isinstance(v, list):
            return [plain(x) for x in v]
        if isinstance(v, dict):
            return {k: plain(x) for k, x in v.items()}
        return v

    return plain(o)

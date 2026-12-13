"""Exercise the two real limit readers on a synthetic brief using only Python."""
from fractions import Fraction
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from constraints import current, shared_ceilings
from evaluator import ceilings

ADS = {"ad_1", "ad_2"}
BRIEF = (
    "The shared cap covers ad_1 and ad_2 together. "
    "The shared cap effective on 2026-01-01 is $125. "
    "The shared cap effective on 2026-01-05 is $110, with the failure rate capped at 12%."
)


def check_day(day, expected):
    terms = shared_ceilings(BRIEF, day, ADS)
    active = current(terms, "shared_ceiling")
    limits, unresolved = ceilings({"question": BRIEF, "as_of": day}, ADS)
    if unresolved or len(active) != 1 or set(active[0]["ads"]) != ADS:
        raise ValueError("Unresolved or incomplete coverage")
    planner = active[0]["amount_usd"]
    verifier = limits[tuple(sorted(ADS))]
    if planner != verifier or planner != expected:
        raise ValueError((day, planner, verifier, expected))
    # Both ads have enough room. This only demonstrates the joint cap.
    proposed = Fraction(75) + Fraction(50)
    print(f"{day}   ${float(proposed):.0f} proposed   ${float(planner):.0f} allowed   "
          f"${float(proposed - planner):.0f} withheld   "
          f"{'REJECT excess' if proposed > verifier else 'PASS'}")


if __name__ == "__main__":
    print(BRIEF)
    check_day("2026-01-04", 125)
    check_day("2026-01-05", 110)

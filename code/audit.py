"""Offline development inventory. No predictions or submission files written."""

import json
from collections import Counter
from pathlib import Path

from benchmark import baseline
from evidence import Evidence


def main():
    db = Evidence()
    scored = db.read("marketing_requests")
    samples = db.read("sample_marketing_requests")
    answers = db.read("sample_output")
    assert {x["case_id"] for x in samples} == {x["case_id"] for x in answers}
    ids = {r["case_id"] for r in scored}
    assert len(ids) == len(scored) == 500
    assert ids.isdisjoint(a["case_id"] for a in answers)
    assert {r["campaign_id"] for r in scored} == set(db.briefs)
    print(
        "# Input audit\n\nRun `python3 audit.py` from code/. Counts below describe the supplied inputs."
    )
    print("\n## SQLite inventory\n")
    for file in sorted(db.root.glob("*.sqlite")):
        table = file.stem
        size = db.rows(f"SELECT count(*) AS n FROM {table}")[0]["n"]
        print(f"- {table} — {size} records")
    files = sorted(
        {
            p
            for x in db.rows("SELECT distinct media_path FROM ads")
            if x["media_path"]
            for p in x["media_path"].splitlines()
        }
    )
    print(
        "\nMedia by extension",
        dict(Counter(Path(x).suffix for x in files)),
        "Missing paths",
        sum(not (db.root / x).is_file() for x in files),
    )
    print("\n## Worked plans\n")
    for field in answers[0]:
        if field.endswith("_json"):
            cells = [json.loads(a[field]) for a in answers]
            assert all(isinstance(c, list) for c in cells)
            print(
                f"- {field} — {sum(map(bool, cells))} populated, {sum(map(len, cells))} entries"
            )
    print("\n## Scored cases\n")
    flags = Counter()
    campaigns = Counter()
    for r in scored:
        case = db.case(r)
        ds = case["deliveries"]
        campaigns[r["campaign_id"]] += 1
        flags[r["objective"]] += 1
        flags["No funding under diagnostic baseline"] += not baseline(case)
        flags["Eligible scope with no numeric cap"] += any(
            s["eligible"] and s["max_spend_usd"] is None for s in case["scopes"]
        )
        flags["Repeated ad within scope"] += len(ds) > len(
            {(d["scope_id"], d["ad_id"]) for d in ds}
        )
        flags["Multiple outcome snapshots"] += any(
            sum(x["stage"] == "outcome" for x in d["outcome_reports"]) > 1 for d in ds
        )
        flags["Secondary floor"] += r["secondary_operator"] == ">="
        for key in [
            "ab_tests",
            "video_segment_metrics",
            "limits",
            "secondary_reports",
            "outcome_reports",
        ]:
            flags["Visible " + key] += any(d[key] for d in ds)
            for d in ds:
                assert all(x["reported_on"] <= r["as_of"] for x in d[key])
        for phrase in [
            "signed",
            "test",
            "no partial",
            "at least",
            "reference extract",
            "placement review",
            "only if",
        ]:
            flags["Question contains “" + phrase + "”"] += (
                phrase in r["question"].lower()
            )
    for k, v in flags.items():
        print(f"- {k} — {v}")
    print("\n## Brief coverage\n\nCampaign | Requests | Brief goal\n---|---:|---")
    for k, n in sorted(campaigns.items()):
        goal = next(
            (
                x.split("**Primary metric**")[-1]
                for x in db.briefs[k].splitlines()
                if "**Primary metric**" in x
            ),
            "Review brief",
        )
        print(f"{k} | {n} | {goal.strip()}")


if __name__ == "__main__":
    main()

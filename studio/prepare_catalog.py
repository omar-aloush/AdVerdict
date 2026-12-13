"""Build local display metadata and copy only the referenced campaign media."""

import json
import shutil
import sqlite3
from pathlib import Path
from contextlib import closing

root = Path(__file__).resolve().parent
dataset = root.parent / "dataset"
destination = root / "public" / "campaigns"
destination.mkdir(parents=True, exist_ok=True)


def read(table, fields):
    with closing(
        sqlite3.connect((dataset / (table + ".sqlite")).as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        return {
            row[0]: dict(row) for row in db.execute(f"SELECT {fields} FROM {table}")
        }


ads = read("ads", "ad_id, ad_copy, cta, media_path, brand")
for ad in ads.values():
    ad["media"] = []
    for path in (ad.pop("media_path") or "").splitlines():
        source = (dataset / path).resolve()
        source.relative_to((dataset / "media").resolve())
        if source.suffix.lower() not in (".jpg", ".jpeg", ".mp4", ".png", ".webp"):
            raise ValueError(source.name)
        target = destination / source.parent.name / source.name
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(source, target)
        ad["media"].append("/campaigns/" + target.relative_to(destination).as_posix())

catalog = dict(
    ads=ads,
    markets=read(
        "case_scopes",
        "scope_id, country, region, audience, platform, channel, os, age_band, eligible",
    ),
    reports=read(
        "delivery_report", "delivery_id, impressions, clicks, scope_id, ad_id"
    ),
)
traces=dataset.parent/"code"/"evaluation"/"traces.jsonl"
if traces.exists():
    with traces.open(encoding="utf8") as stream:
        catalog["reviews"]=[
            case["case_id"]
            for case in map(json.loads,stream)
            if any(step.get("perception",{}).get("review") or step.get("perception",{}).get("suitability") for step in case["candidates"])
            or "Review required" in case.get("rationale","")
        ]
(destination / "catalog.json").write_text(
    json.dumps(catalog, ensure_ascii=False), encoding="utf8"
)
print(
    len(ads),
    "ads,",
    len(catalog["markets"]),
    "placements,",
    len(catalog["reports"]),
    "reports",
)

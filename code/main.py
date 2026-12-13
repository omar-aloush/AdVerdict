"""Reproduce a scored batch via agent.plan and replay independently."""

import csv
import json
from pathlib import Path

from agent import plan
from vision import calls
from evaluator import verify
from evidence import ROOT, Evidence


def compact(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def run(root=ROOT):
    calls.clear()
    store = Evidence(root)
    replay = Evidence(root)
    requests = store.read("marketing_requests")
    assert len(set(x["case_id"] for x in requests)) == len(requests) == 500
    folder = Path(__file__).resolve().parent / "evaluation"
    folder.mkdir(exist_ok=True)
    report = [
        "# Independent batch replay",
        "",
        "PASS covers record selection, arithmetic, eligibility, budget, comparison coverage and reference IDs. "
        "It does not certify optimality, creative interpretation or causal validity. See README for limits.",
        "",
        "Case | Verdict | Retrieval → calculations → decision",
        "---|---|---",
    ]
    failures = 0
    reviews = []
    with (store.root / "output.csv").open() as f:
        fields = next(csv.reader(f))
    records = []
    with (folder / "traces.jsonl").open("w", encoding="utf8") as traces:
        for r in requests:
            row, steps = plan(store, r)
            issues, reason = verify(replay, r, row, steps)
            failures += bool(issues)
            if any(t["perception"]["review"] for t in steps):
                reviews.append(r["case_id"])
            check = "REVIEW" if issues else "PASS"
            report.append(f"{r['case_id']} | {check} | {reason}. " + ", ".join(issues))
            traces.write(
                compact(
                    dict(
                        case_id=r["case_id"],
                        as_of=r["as_of"],
                        campaign=r["campaign_id"],
                        candidates=steps,
                        allocations=row["allocations_json"],
                        comparisons=row["comparisons_json"],
                        creative=row["creative_recommendations_json"],
                        rationale=row["rationale"],
                        issues=issues,
                    )
                )
                + "\n"
            )
            records.append(
                {k: compact(v) if k.endswith("_json") else v for k, v in row.items()}
            )
    report.extend(
        ["", "## Close visual decisions for human review", ", ".join(reviews) or "None"]
    )
    (folder / "evaluation.md").write_text("\n".join(report) + "\n", encoding="utf8")
    tokens = calls["tokens"] + calls["semantic_tokens"]
    n = len(records)
    rows = [
        ("Local ONNX Runtime", "all-MiniLM-L6-v2 (Xenova int8)", "text embedding", calls["semantic"], calls["semantic_tokens"], 0, "per-process memo"),
        ("Local ONNX Runtime", "CLIP ViT-B/32 text (Xenova int8)", "text embedding", calls["text"], calls["tokens"], 0, "per-process memo"),
        ("Local ONNX Runtime", "CLIP ViT-B/32 vision (Xenova int8)", "image embedding", calls["vision"], 0, 0, "per-process memo"),
        ("Local ONNX Runtime", "RapidOCR 1.4.4 (det + rec)", "OCR", calls["ocr"], 0, 0, f"{calls['ocr_cache']} disk hits"),
        ("Local FFmpeg", "ffmpeg frame decode", "frame extraction", calls["frame_extract"], 0, 0, f"{calls['frame_cache']} disk hits"),
    ]
    table = "\n".join(
        f"{p} | {m} | {k} | {c} | {i} | {o} | {i + o} | {(i + o) / n:.2f} | 0 | {cache}" for p, m, k, c, i, o, cache in rows
    )
    (folder / "usage_report.md").write_text(
        f"""# Final batch usage

{n} independent requests through `agent.plan`. Offline CPU inference only. No hosted model, API key or paid service is used.
All model outputs are embeddings or OCR strings, so every output-token count is zero. API cost is USD 0 per model; local compute and model downloads are excluded.

Provider | Model | Role | Calls | Input tokens | Output tokens | Total tokens | Tokens per request | Estimated USD | Cache
---|---|---|---:|---:|---:|---:|---:|---:|---
{table}
**Total** | | | {sum(r[3] for r in rows)} | {tokens} | 0 | {tokens} | {tokens / n:.2f} | 0 |

Estimated cost: USD 0 total and USD 0 per request.
Image encoders and OCR consume pixels, not tokens. CLIP token counts include start and end tokens.
Embedding memos last for one process. The OCR and frame caches live under AV_MODELS and are keyed by the media SHA-256 and timestamp, so a warm rerun reuses them and reports disk hits instead of fresh reads.
Close visual rankings sent to human review: {len(reviews)}. These are review prompts, not proof of creative correctness.
""",
        encoding="utf8",
    )
    output = Path(root).absolute().parent / "output.csv"
    with output.open("w", encoding="utf8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)
    with output.open(encoding="utf8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert [x["case_id"] for x in rows] == [r["case_id"] for r in requests]
    assert all(
        isinstance(json.loads(x[k]), list)
        for x in rows
        for k in fields
        if k.endswith("_json")
    )
    print(f"{len(rows)} rows, {failures} review flags")
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    run()

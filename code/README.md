# AdVerdict · Campaign funding agent

Each request is one independent buying decision. The public API is `agent.plan(Evidence(), request)`. It returns the eight `output.csv` fields and a structured trace. The scored path runs offline on CPU. It needs no hosted inference, API key or paid service.

## Prerequisites

- Python 3.13 with SQLite. Tested on Apple Silicon macOS.
- FFmpeg and ffprobe on PATH. They decode video frames at the reported playback times and read media duration.
- About 170 MB of disk space for the pinned model weights, plus a writable cache directory.

## Setup and pinned models

Place the supplied `dataset/` beside `code/`. Keep the CSV, SQLite, brief and media files together. From the release root:

```sh
python3.13 -m venv .agent-env
.agent-env/bin/python -m pip install -r code/requirements.txt
.agent-env/bin/python code/setup_models.py
```

`setup_models.py` downloads only fixed revisions of two public ONNX exports and verifies their SHA-256 checksums: CLIP ViT-B/32 and all-MiniLM-L6-v2, both Xenova int8. No campaign data leaves the machine. The RapidOCR package ships its own detection and recognition weights. Weights and caches go to `.models/` beside `code/`, or to the absolute path in `AV_MODELS`. Cached frames and OCR text can contain client creative, so keep that directory private.

## Reproduce `output.csv`

```sh
.agent-env/bin/python code/main.py
```

The runner calls `agent.plan` for every row of `dataset/marketing_requests.csv` in input order. It writes `output.csv` in the release root and refreshes `code/evaluation/` (`evaluation.md`, `traces.jsonl`, `usage_report.md`). Any evaluator violation exits nonzero. For a cold run with fresh OCR and frame caches, point `AV_MODELS` at a new directory holding only the five weight files.

Diagnostics:

```sh
.agent-env/bin/python -m unittest discover -s code   # 34 tests
.agent-env/bin/python code/benchmark.py              # separate numeric baseline, not the agent
.agent-env/bin/python code/replay.py case_520        # re-verify one stored row and its trace
.agent-env/bin/python code/audit.py                  # input inventory
```

Only the tests and these diagnostics read the worked sample answers. The batch never does.

## Architecture

1. **Evidence** (`evidence.py`). Read-only SQLite views of the case scopes, client deliveries and any named peer delivery. Each report family is fetched separately so joins cannot multiply counts. Records published or effective after `as_of` are invisible.
2. **Obligations** (`constraints.py`). Constraints are extracted from the request text and the visible signed notes into typed records. Each record keeps its numbers, units, covered ads, effective date, status and verbatim source span. Covered types:
   - shared or per-ad spend ceilings, marked current, superseded or future by date
   - minimum confirmed outcomes and zero-tolerance audits
   - single-purchase rules and worst-case partial audits
   - fixed option menus with overlapping bundles, plus local and portfolio guardrails
   - test pricing and fees, and experiment slots with roster, throughput, start date, review days and deadline

   Dates may be ISO or month names, and amounts may be written as `$`, `USD` or `dollars`. Rate caps ("caps the no-show rate at 18%") and per-arm fees are not spend ceilings. Binding-looking language that cannot be read becomes an `unresolved` obligation. That withholds spend on the affected ads only and adds a "Review required" line.
3. **Creative perception** (`vision.py`, `creative.py`, `critic.py`).
   - FFmpeg samples two timestamps per reported playback segment, or six positions across an unsegmented video. Galleries use every attached image.
   - CLIP compares pixels with the signed placement requirement. RapidOCR reads visible text and its position. Copy and caption overlap are added on top.
   - The critic scores explicitly excluded subjects with the same CLIP model.
   - A suitability gate runs before relative ranking. It holds an ad whose served media does not show the campaign product (details below).
   - Exact ties on a required presentation are held. A lead below 0.015 score units is flagged for human review.
4. **Allocation** (`decision.py`).
   - Arithmetic stays in exact fractions until display. Divisible buys are ranked by return per dollar and consume shared scope room, ad caps and current shared ceilings.
   - Indivisible signed blocks compete on whole projected outcomes or net contribution.
   - Fixed menus are enumerated over non-overlapping options. Each option is bought at most once, and the budget, ad caps, portfolio and local rates are all checked.
   - Residual budget stays open. Test costs are compared with the residual, never deducted from it.
5. **Comparisons** (`comparisons.py`).
   - Completed A/B tests are bound to their assigned deliveries. The finding reports what changed and the confounders.
   - Experiment intent is separate from domain nouns such as test mode or test drive. It tells completed comparisons, new requests and conditional requests ("only if the settled count is zero") apart.
   - A proposal makes one concrete edit grounded in the request, the recorded treatment line, the ad copy sentence it points at (chosen with MiniLM) or the best CTA segment of the served video. It also states controls, a settlement-based switch rule and stop condition, and the cost, affordability, roster and timeline derived from the notes.
6. **Independent evaluator** (`evaluator.py`). It opens its own read-only database connection and imports nothing from the planner. It re-reads the raw request, brief, dated records and media, and reconstructs obligations with a separate, most-restrictive parser. It checks:
   - citations, and every number in the evidence details
   - recomputed metrics, eligibility, caps, ceilings, menu choice and single purchase
   - residual-budget justification, ranking optimality and arm-to-delivery mapping
   - that stated arm results match the records
   - causal language and unsupported percentages
   - experiment cost, roster, timeline, controls, explicit crop/count hypotheses and switch rule
   - that creative timestamps fall inside the served windows or the media duration, and that quoted copy and requirements exist
   - that the rationale agrees with the allocations

   The trace is treated as claims to verify. Legitimate abstention is not an error.

### Visual suitability gate

The margin is the CLIP similarity between the best served frame and the campaign's own brief descriptor, minus the best similarity to any other brief. The two briefs whose descriptors sit closest to the campaign's own are excluded, so related product families do not count against it. An ad below the threshold is held.

The threshold, −0.0357, is the 1st percentile of client-ad margins on a calibration split of campaigns (odd brief index), minus 0.005. On the held-out campaigns it kept 98% of genuine media and rejected 64% of mismatched media. The close visual cases and expected answers were not used. The calibration data and script are kept outside this archive.

No code path maps identifiers, file names, brands or expected answers to a decision.

## Evaluation outputs

- `evaluation/evaluation.md` gives one verdict per scored request, its retrieval-to-decision summary and the list of close visual decisions for human review.
- `evaluation/traces.jsonl` records, per candidate, the retrieved brief passage, the extracted obligations with source spans, perception (samples, timestamps, scores, suitability margin, exclusions), the selected reports, the rejection reasons and the final actions.
- `evaluation/usage_report.md` records per-model calls, input and output tokens, cache hits, totals, per-request averages and cost for the batch that wrote `output.csv`.

## Limits

- **Hybrid system.** Exact arithmetic and typed parsers enforce money, dates and counts. There is no generative language model and no audio transcription in the scored path.
- **Paraphrases.** The parsers cover the paraphrases tested in `test_constraints.py`. Some unparsed limits trigger a review hold. Constraints phrased with no recognizable cue can still be missed.
- **Visual signals.** OCR can misread stylized lettering, and sampled frames can miss very short events. The ranking picks the best of the eligible presentations. The suitability gate filters only clear product mismatches; it does not certify that a creative satisfies every requirement.
- **Close calls.** Score margins under 0.015 are not calibrated probabilities and are routed to human review.
- **No causal inference.** Engagement and segment CTA rates guide test design only. Funding uses settled qualifying outcomes.
- **Platform drift.** Model outputs and video timestamp decoding can vary slightly across platforms. On the same machine and inputs the batch is byte-for-byte reproducible.

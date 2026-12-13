# AdVerdict

**Which ad should get the next dollar, where should it run, and when should the money stay unspent?**

AdVerdict reads the client brief, checks what viewers actually saw and allocates budget against confirmed outcomes. Every plan includes the evidence behind it and a separate evaluator’s verdict.

[Run a 10-second demo](#try-the-budget-check) · [Reproduce all 500 decisions](docs/reproduce.md) · [Inspect the agent](code/agent.py#L111) · [Open Studio](studio/README.md)

## One address changes a $150 decision

Two requests cover the same market. A strong ad shows a different store’s address near the bottom of the image. The client’s permission to crop it changes the recommendation.

| Client instruction | Decision | Why |
|---|---:|---|
| Top 76% crop allowed · `case_638` | **Fund $150** | The approved crop removes the conflicting address. Historical cost was $4.28 per qualifying outcome. |
| Full image required · `case_639` | **Hold $150** | Neither supplied image clears the placement requirement. Obtain an approved local asset before spending. |

The $4.28 comes from the original image. The cropped version still needs a test to measure its effect.

**How much does vision matter?** Removing image and video frames changed **32 of 500** allocation maps. In 28 of those requests the agent withheld the entire budget without visual evidence. The other four changed the allocation while preserving the balance. [Repeat the paired experiment](tools/measure_media.py) to measure sensitivity to media. The experiment does not establish which decisions were correct.

## Try the budget check

Run from the repo root with Python 3.13. This small synthetic example uses the actual constraint reader and the evaluator’s separate limit parser. It needs no data, packages or keys.

```sh
python3 tools/demo.py
```

```text
2026-01-04   $125 proposed   $125 allowed   $0 withheld   PASS
2026-01-05   $125 proposed   $110 allowed   $15 withheld   REJECT excess
```

The new shared cap takes effect on January 5. The same sentence includes a 12% failure limit. The two readers must distinguish dollars from percentages and apply the cap once across both ads.

## Follow a dollar through the agent

| Decision | Evidence and implementation |
|---|---|
| What was known on the review date? | [Evidence retrieval](code/evidence.py) keeps report families separate to avoid multiplying counts. [Constraint extraction](code/constraints.py) retains dates and source text for signed terms. |
| Does the creative qualify here? | [CLIP, OCR and FFmpeg](code/vision.py) inspect images and served video windows. The [visual critic](code/critic.py) checks excluded subjects. Close rankings go to human review. |
| Which purchase fits? | [Allocation](code/decision.py) applies scope limits, shared caps and the client’s protected metric. Fixed booking options compete on whole outcomes. Divisible buys use a ranked allocation. |
| What would change the plan? | [Comparison design](code/comparisons.py) checks assigned arms and proposes a controlled change with a switch rule. A product crop and a change in product count are different experiments. |
| Can the decision survive a second check? | The [evaluator](code/evaluator.py) opens its own read-only database connection and checks the plan against source records. [Regression tests](code/test_constraints.py) inject overspend and irrelevant edits. |

## What we verified locally

| Check | Result |
|---|---|
| Scored run across 30 campaigns | **500** independent requests, **500** internal passes, **11** close visual decisions flagged |
| Public examples | **37/37** allocation maps and balances, **270/270** reference metric rows |
| Follow-up tests | Proposals present in **7/7** expected examples and **0/30** negative controls |
| Automated tests | **34** agent tests and **15** Studio tests passed |
| Reproduction | The regenerated CSV matched the release byte for byte on the reference machine |
| Hosted inference | **$0** for the batch · [local model usage](docs/run-cost.md) |

These are local checks. Hidden-test accuracy is unknown. Proposal presence alone cannot establish that a test answers the client’s question.

## Choose a review path

- **Marketing reviewer** · In [Studio](studio/README.md), open `case_520`. Reduce the budget from $130 to $100. The $123 block stops fitting, leaving a $60 booking and $40 unspent. The simulator makes no live purchases.
- **Engineer** · [Reproduce the batch](docs/reproduce.md), then replay the two crop cases. The full run requires the [official dataset](https://github.com/interviewstreet/hackerrank-orchestrate-december26) and locally cached model weights.
- **Evaluator** · Start at [`agent.plan`](code/agent.py#L111), [`verify`](code/evaluator.py) and the [sample checker](tools/check_samples.py). See [machine-readable results](docs/results.json) and [method limits](code/README.md#limits).

The scored path runs on CPU with CLIP, MiniLM and RapidOCR. Studio adds an optional React and FastAPI interface. Hosted assistants and audio transcription are outside the scored path. This repository excludes campaign data, media, raw traces, credentials and submission archives.

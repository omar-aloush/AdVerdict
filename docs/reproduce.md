# Reproduce the decisions

Run from the repository root. The [official starter repository](https://github.com/interviewstreet/hackerrank-orchestrate-december26) supplies the campaign files. Place its complete `dataset/` directory next to `code/`. Keep its structure intact, including SQLite tables, campaign briefs, media, sample requests and the blank CSV header. The generated CSV belongs at the project root.

## Setup

The reference run used Python 3.13, macOS on Apple Silicon, FFmpeg and ffprobe. Keep both executables on PATH. Initial setup needs internet access to install packages and retrieve pinned weights. The batch runs locally afterward.

```sh
python3.13 -m venv .agent-env
source .agent-env/bin/activate
python -m pip install -r code/requirements.txt
python code/setup_models.py
python code/main.py
```

The batch refreshes `output.csv` and `code/evaluation/`. A nonzero exit indicates a problem. Review any failing rows in `evaluation.md` before using the output. Human review flags for close visual matches are tracked separately.

## Inspect a decision

```sh
python code/replay.py case_638
python code/replay.py case_639
python code/replay.py case_520
```

Replay checks a stored plan against the underlying records and then regenerates the plan and trace. Inspect the evidence in `code/evaluation/traces.jsonl` or use [Studio](../studio/README.md). For the crop pair, check the address in the lower band of the original image. The historical performance belongs to the original asset. The crop has no measured lift.

## Run the checks

```sh
python -m unittest discover -s code
python tools/check_samples.py
python tools/measure_media.py
```

The sample checker matches allocation amount, ad, scope and balance. It checks available primary and secondary values, statuses and limit compliance against the public examples. The proposal check tests presence. Read the actual proposed change and controls to assess relevance. The media experiment runs the planner twice per request and does not rewrite batch artifacts.

For the optional UI, build [Studio](../studio/README.md) after generating the batch. Run `npm test` from `studio/` with its virtual environment installed. Use a fresh server on loopback. Whisper weights are optional for video previews and required for local transcription.

## Reproduction boundaries

- The batch imports no hosted generation services. Optional Studio connections can send selected inputs externally. Leave them disabled for local review.
- `AV_MODELS` can point to an absolute cache directory. Use an empty directory before model setup to reproduce cold inference counts. Warm runs reuse decoded imagery and OCR, so usage counters can differ.
- The cutoff and ordering checks depend on the supplied records. Different model runtimes or media decoders may affect close calls. An unfamiliar budget clause can evade both English parsers.
- Keep inputs, generated media, traces, local caches, output files and chat transcripts outside Git. The source repository and competition upload have different contents.

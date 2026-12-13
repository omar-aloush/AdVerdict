# AdVerdict Studio

Open **start.command** on macOS, then visit http://127.0.0.1:8765. The local API schema is at /docs and /openapi.json. The server is a single-user tool. Keep it bound to loopback.

## Rebuild from source

Keep studio beside code, dataset and output.csv in the release folder. If output.csv is missing, run python3 code/main.py from the parent first. The frontend uses React, TypeScript, Vite, Tailwind CSS, Recharts and Radix-based components. Install Node 24, uv and FFmpeg with ffprobe. From this directory run

```sh
uv venv --python 3.13 .venv
uv pip install -r requirements.lock
uv pip install -r ../code/requirements.txt
.venv/bin/python ../code/setup_models.py
npm ci
npm run build
npm start
```

The prebuilt client requires no separate development server. If developing the frontend, run npm run dev with the API running. Use the built version for same-origin writes. Stop the server with Ctrl+C. Studio is separate from the original batch archive.

## Five-minute review

1. Open Simulator with case_520. Reduce the budget from 130 to 100 and run. The $123 ad_13 booking no longer fits, leaving the $60 ad_12 option and $40 unspent.
2. In Decisions choose Full holds. Compare case_639 with case_638 to inspect the crop requirement. In Copilot try “budget $500”, “show evidence”, “compare ads”, “verify” or “غير الميزانية إلى 100”.
3. In Data manager import example.csv. Open the new version, change the failure limit to 8% in Simulator, then compare against the original 6%. Edit the request and save a second version. Reopen the original from version history or the header. A simulation alone never saves a version.
4. In Creative lab inspect a JPG or a short local MP4. Local mode shows pixels, frame timestamps and brightness. Local Whisper processes speech in video or audio files. Cloud options are independent. Observations are for review only.
5. Return to Competition and run Evaluation. It checks recomputed decisions against every JSON field, rationale and balance in output.csv alongside the core verifier. Agreement is a regression test, not a hidden score.

## Data contract

Use UTF-8 CSV or an SQLite database with a regular campaigns table. Column names and an example are in example.csv. Use one row per (case_id, region, ad_id). Settings shared across a case include campaign, objective, budget, as_of and limit_pct. Monetary values are USD with up to two decimal places. failures / reviewed is the protected failure rate, limit_pct is in percentage points and cap is the maximum new spend per placement. reported_on is optional and defaults to as_of. net_value requires a positive unit_value after incentives. Subsequent edits replace all placements of the same case in a new version. Imports create independent datasets. Limits are 5 MB, 1,000 requests and 5,000 placements. Use trusted local data.

The sandbox assumes divisible spend and constant per-dollar returns. It does not infer contracts or test designs from imported copy. Competition mode applies the supplied release rules and preserves the original request text for comparison. Time shifts change record visibility, not a contract's wording. The simulator restricts changes to signed fixed forecasts. Each official request represents a separate decision, so portfolio totals are illustrative sums.

## Free routing and Whisper

Start with all connections disabled. In Settings enter each key separately, enable only free accounts with billing off, confirm and save. The app keeps keys only in server memory. Blank input retains an existing key. Remove and save to forget it. Restarting discards keys. A test sends a request to that service. The service-side billing status of Groq and Gemini cannot be guaranteed from the key. Stay offline for guaranteed zero API charges.

- Copilot uses Groq GPT-OSS 20B for tool selection and simple questions, 120B for complex explanations and comparisons. Gemini 3.1 Flash-Lite is the alternate route. Each stage can try another enabled service if one fails.
- Creative lab uses Gemini first for sampled frames, then Groq Qwen with up to three frames. Model interpretation can include transcripts. Sending raw audio to Groq Whisper Turbo requires a separate checkbox. Without that switch or on transcription failure, Whisper Base runs on the CPU. Local time-aligned transcripts can contain errors, especially for music or silence.
- The optional final model route is a local Ollama installation on port 11434. Without a working model, local rules and visual previews remain available.
- Research sends only explicit user queries to SerpAPI after checking for a free plan with quota. No searches feed scored decisions.

On a new installation run `./setup-whisper.sh` once to install the multilingual Base model (~142 MiB) with checksum verification. The macOS launcher does this automatically. For existing environments run `uv pip install -r requirements.lock` and rebuild the client. Do not include model weights in submissions.

References: [Groq free limits](https://console.groq.com/docs/rate-limits), [Whisper](https://console.groq.com/docs/speech-to-text), [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing), [SerpAPI account](https://serpapi.com/account-api).

## Verification

```sh
npm test
.venv/bin/playwright install chromium
./check-browser.sh
python3 -m unittest discover -s ../code
```

Browser checks use an isolated temporary database on port 8766. The suite exercises budget changes, offline chat, creative upload, history, evaluation, search and mobile layout. Provider fixtures never send external requests. Keep the full workspace, database, virtual environment and node_modules out of competition uploads.

### Local campaign previews

The build and dev scripts run `prepare_catalog.py` using Python 3. They read the competition's SQLite files in read-only mode and stage catalog metadata and referenced media under `public/campaigns/`. Keep this generated directory and the built site local. Rebuild after replacing a dataset. Imported versions use their own copy and regions and never borrow media from the competition by matching an ID.

The overview names are display labels derived from media filenames or ad copy. Open **View evidence** for the original identifiers. Historical cost per outcome uses reported spend divided by qualifying outcomes. The funding recommendation and any booking projections come from the plan API.

### Local review

The decision page uses the live plan and trace. The review queue is indexed by prepare_catalog.py from the scored run. Rebuild after regenerating the batch. Each review has a selected frame when video is present, a method section and an evidence view. Local-only Studio imports follow the separate sandbox calculation. Hosted Copilot or Whisper requests are optional and separate from scoring.

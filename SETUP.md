# Run VeriClaim locally

## API and review UI

Install Python 3.12 or later, uv, and the Node version required by `web/package.json`. From the repository root, run the API in one PowerShell terminal.

```powershell
uv sync --locked
uv run --locked uvicorn src.vericlaim.api:app --host 127.0.0.1 --port 8000
```

Run the review UI in another terminal.

```powershell
npm.cmd --prefix web ci
npm.cmd --prefix web run dev
```

Open the [review UI](http://127.0.0.1:3000) or [API docs](http://127.0.0.1:8000/docs). Choose `CLM-SYN-001` for the €1,550 fixture decision or `CLM-SYN-003` for the review flow. Native PDF text extraction comes with the Python dependencies. Scanned PDF OCR needs a local Tesseract installation with an appropriate language pack.

## Replay photo and PDF together on a CPU

The delivery includes matching files. For a CPU-only demonstration, set `$env:VERICLAIM_MODEL_MODE = "off"` in the API terminal before starting it. In the dashboard select `CLM-SYN-001` and upload all three files in one evaluation.

| Photo | Estimate | Vision result | Expected saved case |
| --- | --- | --- | --- |
| [Clear synthetic photo](web/public/damage-sample.webp) | [Native PDF](demo/estimate.pdf) | [Two annotated regions](demo/vision-replay.json) | Automatic, €1,550, two clickable regions |
| [Blurred photo](demo/photo-low-quality.webp) | [Same PDF](demo/estimate.pdf) | [Low-quality result](demo/vision-low-quality.json) | Human review, no payout |

The [alternate-label estimate](demo/estimate-semantic.pdf) and [saved assisted decision](demo/accepted-case.json) document a separate run with local Qwen enabled. Replaying a photo on CPU uses the supplied annotations. A fresh run gets its own case ID.

To regenerate these synthetic inputs locally, use the bundled generator.

```powershell
uv run --locked python -m src.vericlaim.vision_smoke
```

1. Open the dashboard and select `CLM-SYN-001`. Use **Choose File** to select `photo.webp`, `estimate.pdf`, and `vision-replay.json` from `data/raw/vision-replay-demo`.
2. Run the evaluation. Open the saved photo evidence and inspect its two annotated boxes, the estimate citations, and the verified €1,550 payout.
3. Return to the dashboard and repeat with `photo-low-quality.webp`, `estimate.pdf`, and `vision-low-quality.json`. The saved case should show **Photo quality is insufficient**, human review, and no payout. Open it in the review queue to request another photo.

The replay uses hand-authored boxes on a synthetic dashboard photo and a deliberately blurred copy. The required detector scores are placeholders for testing the data contract. The run labels these results as replay.

With the API already running and model mode set to `off`, run this local smoke check to save case IDs, API latency, verification results, vision status, and the verifier mode in `data/raw/vision-replay-demo/smoke-report.json`.

```powershell
uv run --locked python -m src.vericlaim.vision_smoke --api http://127.0.0.1:8000 --semantic fallback
```

The additional semantic-estimate case confirms the safe review fallback when the alternate field labels need a text model. Runtime files and generated examples stay under the ignored `data/raw/` directory.

## Run the integrated vision adapter

The application and adapter are together on `BRANCH_Innovators`. The [GPU guide](eval/vision/README.md) lists the model setup and capture commands. The [workstation rehearsal](eval/vision/B4_B5.md) checks the API, browser and saved results.

Run the CPU replay first. Then run YOLO on one permitted synthetic vehicle photo, map its candidate regions back to the EXIF-oriented original, and pass the full image and targeted crops to Qwen-VL. Export one `VisionResult` v1 JSON alongside the exact image used to create it. Link each targeted observation to its detector `region_index`. Use original image dimensions and normalized `[x_min, y_min, x_max, y_max]` coordinates.

Upload through **Choose File** or send multipart data to `POST /api/claims/upload`.

| Part | Contents |
| --- | --- |
| `claim_json` | JSON string with `fixture_id`. Include matching `vision_run_id` and `vision_attachment_id` when supplying a vision result. |
| `photo` | One JPG, PNG, or WEBP image up to 10 MiB. |
| `estimate` | One PDF up to 5 MiB. Omitting it uses the selected claim’s bundled estimate, if available. |
| `vision_json` | VisionResult v1 JSON string with `run_id` and `attachment_id` matching `claim_json`. Include `image_sha256` with the lowercase SHA-256 of the exact uploaded file to verify the sidecar belongs to that photo. Use `live` for an actual execution and `replay` for saved output. |

Use at least one photo or estimate. A newly uploaded photo without a result is recorded as unavailable vision. The API checks the box geometry and photo dimensions. Its `X-Run-Id` response header identifies the saved claim at `GET /api/claims/{run_id}`. The saved response includes `photo.attachment_id` for the run-scoped image and `photo.vision` for the supplied result. The vision provider’s own IDs remain in the sidecar. [Contract examples](contracts/examples) · [VisionResult implementation](src/vericlaim/vision.py)

The browser sends an `Idempotency-Key` on both intake endpoints. API clients can send one key per submission and reuse it after interruption. A completed retry returns the original run and attachment IDs. A duplicate still running returns HTTP 409 with `Retry-After`. Reusing the key for changed input also returns HTTP 409 and requires a new key.

The separate `python -m src.vericlaim CLM-DEMO-001` smoke command exercises the original TXT and SVG bundle. The sample lacks verified policy effective dates, so its decision is held for review. New verified decisions expose an evidence snapshot ID in the API and claim detail.

## Enable the text model

On the machine that will run the API, install and start Ollama, then pull the model once. The Python lockfile installs the client libraries. Ollama manages the weights.

```powershell
ollama pull qwen3.5:4b
uv sync --locked --group models
$env:VERICLAIM_MODEL_MODE = "local"
$env:VERICLAIM_SEMANTIC_ASSESSMENT = "1"
uv run --locked --group models uvicorn src.vericlaim.api:app --host 127.0.0.1 --port 8000
```

The API connects to Ollama at `127.0.0.1:11434` by default. The text model is opt-in. Live YOLO and Qwen-VL inference requires the separate vision environment and local weights. [Runtime settings](.env.example)

On the machine running Ollama, warm the model before the timed run. Open a second terminal and verify source-grounded extraction and arbitration with the same synthetic photo and a PDF that uses alternate labels.

```powershell
uv run --locked python -m src.vericlaim.vision_smoke --api http://127.0.0.1:8000 --semantic verified --output-dir data/raw/vision-model-smoke
```

This check passes the semantic case when the saved stages report document `validated`, contract `grounded`, and proposal `verified`, with a matching decision receipt. If the provider is unavailable or grounding fails, the case records the stage outcome and uses the verified fallback. Capture the observed stages before reporting a live pass.

## Offline container verification

For the local single-workstation rehearsal, set the API terminal's `VERICLAIM_OLLAMA_BASE_URL` to `http://127.0.0.1:11435` when using the measured RTX service. Set `VERICLAIM_VERIFIER_MODE=container` after building the verifier, then restart the API before the verified semantic smoke. From an open review, request additional evidence, choose a corrected PDF and enter the reason. The app preserves the original claim, carries forward the photo, reruns extraction and verification, and links both decision versions. A concurrent or stale replacement returns HTTP 409.

Build the verifier once, then set its mode in the API terminal before launching Uvicorn.

```powershell
docker compose -f compose.verifier.yaml build verifier
$env:VERICLAIM_VERIFIER_MODE = "container"
```

The default verifier mode uses a separate local process. The container mode has networking disabled and needs the built image. [Public fixture benchmark](results/REPORT.md)

### Run the isolated local proposer and verifier

Use Docker Desktop with Linux containers. The text-only proposal worker has a read-only filesystem, a non-root user and a single socket to a relay for Ollama. The verifier runs independently. The API still performs document and contract calls locally. The following PowerShell commands use the RTX workstation's Ollama port. Set the two port settings to match if your service runs on a different port. Ollama must be reachable from Docker Desktop at `host.docker.internal` on that port.

The relay starts only once the network sidecar has installed its IPv4 and IPv6 firewall rules. The sidecar resolves the selected provider at startup and allows TCP only to those IPv4 addresses and the provider port. The relay has no capability to change the rules. Restart the relay and sidecar when switching providers or refreshing the approved DNS addresses.

```powershell
$env:VERICLAIM_MODEL_MODE = "local"
$env:VERICLAIM_OLLAMA_MODEL = "qwen3.5:4b"
$env:VERICLAIM_SEMANTIC_ASSESSMENT = "1"
$env:VERICLAIM_OLLAMA_BASE_URL = "http://127.0.0.1:11435"
$env:VERICLAIM_RELAY_OLLAMA_PORT = "11435"
$env:VERICLAIM_PROPOSER_MODE = "container"
$env:VERICLAIM_VERIFIER_MODE = "container"
docker compose -f compose.verifier.yaml build verifier
docker compose -f compose.proposer.yaml build proposer relay-network
docker compose -f compose.proposer.yaml up -d --no-build model-relay
uv run --locked --group models uvicorn src.vericlaim.api:app --host 127.0.0.1 --port 8000
```

In another terminal run the `--semantic verified` check above. Open its saved run at `GET /api/claims/{run_id}` to inspect the verification receipt, model-stage outcomes and content-free provider call records. Stop the relay after the demo with `docker compose -f compose.proposer.yaml stop model-relay relay-network`.

## Compare the deterministic and assisted APIs

Start two APIs from the same checkout and with the same verifier mode. Use separate data stores and reserve ports 8000 and 8001 for these commands. In the first terminal, start the deterministic API.

```powershell
$env:VERICLAIM_MODEL_MODE = "off"
$env:VERICLAIM_RUNTIME_DIR = "$PWD/data/raw/evaluation-baseline"
uv run --locked uvicorn src.vericlaim.api:app --host 127.0.0.1 --port 8000
```

In the second terminal, start the assisted API with the warmed text model.

```powershell
$env:VERICLAIM_MODEL_MODE = "local"
$env:VERICLAIM_SEMANTIC_ASSESSMENT = "1"
$env:VERICLAIM_RUNTIME_DIR = "$PWD/data/raw/evaluation-assisted"
uv run --locked --group models uvicorn src.vericlaim.api:app --host 127.0.0.1 --port 8001
```

Run the comparison from a third terminal.

```powershell
uv run --locked python -m src.vericlaim.compare_profiles --assisted http://127.0.0.1:8001
```

This compares decisions on the four public cases using fixture evidence. Run the photo and PDF smoke separately for the multimodal path. For an independently labeled synthetic pack, set `VERICLAIM_DATA_ROOT` to the same pack directory in both API terminals. Supply its labels to the comparison process only with `--labels <manifest.json>`. Use a JSON array with one row per claim ID, as in this example.

To reproduce the published 40-case diagnostic, run `python eval/claims/scenario_matrix.py data/raw/scenario-matrix` from the repository root with a fresh output directory. Set both API data roots to the absolute path of `data/raw/scenario-matrix/challenge-data` and pass `--labels data/raw/scenario-matrix/challenge-labels.json` only to the comparison command.

```json
[
  {
    "claim_id": "CLM-SYN-001",
    "decision": "covered",
    "route": "automatic",
    "fraud_risk": "low",
    "eligible_amount_cents": 155000,
    "required_citations": ["C-01", "C-05"]
  }
]
```

Use `null` for the expected amount when the decision has no payout. The runner sends each fixture ID to both APIs and keeps the expected labels local. The report includes both profiles, saved decision receipts, stage counts, errors, and latency through the saved-run readback. Use the stage counts to distinguish verified model outputs from fallbacks. The citation metrics measure ID resolution and whether expected clauses appear. Review the semantic support of citations separately. The default report is `data/raw/profile-comparison.json`.

## Full hybrid profile

This profile adds three integrations. The deterministic engine and the offline verifier still decide every claim.

- **Hosted reasoning.** Muse Wonder 1.0 runs the contract and proposal stages. Local Qwen3.5-4B keeps document extraction and is the fallback on a hosted timeout, outage or exhausted call budget.
- **Clause retrieval.** BM25, multilingual E5-small and reciprocal rank fusion pick the policy excerpts the model reads. If retrieval misses a starter clause the engine cites, the model reads the five starter clauses instead.
- **Voice notes.** Muse Voice Transcribe turns a WAV voice note into timestamped claimant statements. A date, amount or event that contradicts an otherwise eligible claim sends it to human review under C-03. The API withholds payment (`eligible_amount_cents: null`) until review. The verified estimate stays in the evidence record, and the fraud score stays unchanged.

Send synthetic claims and synthetic recordings only. Keep `META_API_KEY` in the shell or in a gitignored `.env` file, never in a tracked file.

### Install and start

```powershell
uv sync --locked --group models --group retrieval
npm.cmd --prefix web ci
```

Start Ollama with `qwen3.5:4b` as in [Enable the text model](#enable-the-text-model). In the API terminal, set the hybrid profile and start the API.

```powershell
$env:META_API_KEY = "<your Muse key>"
$env:VERICLAIM_MODEL_MODE = "hosted"
$env:VERICLAIM_ALLOW_HOSTED = "1"
$env:VERICLAIM_HOSTED_PROVIDER = "meta"
$env:VERICLAIM_HOSTED_REASONING_EFFORT = "high"
$env:VERICLAIM_HOSTED_MAX_CALLS = "200"
$env:VERICLAIM_SEMANTIC_ASSESSMENT = "1"
$env:VERICLAIM_RETRIEVAL = "hybrid"
$env:VERICLAIM_ALLOW_HOSTED_AUDIO = "1"
$env:VERICLAIM_RUNTIME_DIR = "$PWD/data/raw/evaluation-hosted"
uv run --locked --group models --group retrieval uvicorn src.vericlaim.api:app --host 127.0.0.1 --port 8002
```

The first retrieval call downloads E5-small (about 470 MB) into the Hugging Face cache. It then caches the clause index under `data/raw/retrieval-cache`. Point the UI at this API with `$env:VERICLAIM_API_URL = "http://127.0.0.1:8002"` before `npm.cmd --prefix web run dev`.

For the isolated proposer, also set `$env:VERICLAIM_PROPOSER_MODE = "container"` and `$env:VERICLAIM_VERIFIER_MODE = "container"`. Rebuild both images, because the verifier projection and the proposer files changed. Start the relay with the hosted provider. The relay is the only container that receives the key, and it forwards only a validated proposal request to `api.meta.ai`. The proposer keeps `network_mode: none`. In container mode a hosted failure does not fall back to Qwen; the deterministic decision stands.

```powershell
docker compose -f compose.verifier.yaml build verifier
docker compose -f compose.proposer.yaml build proposer relay-network
$env:VERICLAIM_RELAY_PROVIDER = "meta"
docker compose -f compose.proposer.yaml up -d --no-build --force-recreate model-relay
```

### Tests for Mounim

Run these from the repository root. The Python suite stubs every provider and makes no network call. Clear the hosted variables in the test terminal first, because API tests honour `VERICLAIM_MODEL_MODE`.

```powershell
Get-ChildItem Env:VERICLAIM_* | Remove-Item; Remove-Item Env:META_API_KEY -ErrorAction SilentlyContinue
uv run --locked --group models --group retrieval pytest
npm.cmd --prefix web run typecheck
npm.cmd --prefix web run build
```

Compare the three profiles on the same claims. Start the deterministic API on port 8000 and the local assisted API on port 8001 as described above, and the hybrid API on port 8002. Then run:

```powershell
uv run --locked python -m src.vericlaim.compare_profiles --assisted http://127.0.0.1:8001 --hosted http://127.0.0.1:8002 --output data/raw/profile-comparison-hybrid.json
```

Add `--labels data/raw/scenario-matrix/challenge-labels.json` and the matching `VERICLAIM_DATA_ROOT` in all three API terminals for the 40-case matrix. The report adds `provider_call_counts`, which show how many calls Muse answered (`meta:ok`) and how many fell back to Qwen (`ollama:*`).

Score clause retrieval. It writes `results/retrieval.json`, which the benchmark page reads.

```powershell
uv run --locked --group retrieval python -m src.vericlaim.retrieval_eval
```

The [Darija WAVs and transcripts](demo/darija/README.md) cover all four claim fixtures. Attach a claimant WAV to the matching claim to test voice-note intake. The paired assistant WAV is a playback reference for testing text to speech.

Upload the synthetic voice notes in `demo/audio` with claim `CLM-SYN-001`, in the UI or with this request:

```powershell
curl.exe -s -F "claim_json=<demo/audio/claim-syn-001.json" -F "audio=@demo/audio/vn-001-date-conflict-fr.wav;type=audio/wav" http://127.0.0.1:8002/api/claims/upload
```

| File | Expected route | Expected conflict |
| --- | --- | --- |
| `vn-001-consistent-fr.wav` | automatic | none |
| `vn-001-date-conflict-fr.wav` | human review | statement date conflict |
| `vn-001-amount-conflict-fr.wav` | human review | statement amount conflict |
| `vn-001-no-collision-fr.wav` | human review | statement event conflict |
| `vn-001-consistent-ar.wav` | automatic | none |
| `vn-001-date-conflict-ar.wav` | human review | statement date conflict |

The RTX rehearsal matched the expected route and conflict on 4 of 4 French notes and 1 of 2 Darija notes. On the Darija date-conflict recording, Muse returned three turns without a usable date. The saved decision approved €1,550 automatically. Preserve this recording when testing a fix. [Saved transcripts and decisions](results/hybrid-voice-notes.json)

The retry used the same six WAV hashes. All six reached the expected routes, and all nine transcript turns played. Five of six had the expected conflict codes. On the 9 November Darija recording, Muse omitted the date and transcribed €50. The date turn went to the reviewer, and the claim held payment under C-03 with an amount conflict. [Retry evidence](results/hybrid-voice-notes-retry.json)

The voice-note panel displays each recognized amount in its spoken currency. Dirham amounts get the informational issue `statement_currency_mismatch` on a euro claim. To compare those amounts, configure all three settings in the API process: `VERICLAIM_FX_MAD_PER_EUR` (positive MAD per EUR), `VERICLAIM_FX_RATE_DATE` (YYYY-MM-DD) and `VERICLAIM_FX_RATE_SOURCE`. The app records the supplied rate, date and source in the evidence and applies the existing euro conflict thresholds. Rial and a standalone `مليون` remain quoted speech with the issue `statement_amount_unit_ambiguous`.

When the first transcript leaves a Darija incident date unclear or finds a date or amount conflict, the app asks the same Muse service for an Arabic-only reading of the original WAV and an excerpt of up to 5.2 seconds around the date turn. If the readings still disagree on the day or month, the app tries one shorter excerpt from the same recording. No claim-form date or amount is included in these requests. Two readings can confirm a day and month while leaving the year open for review. The source words are cited at their original playback time. An amount recovered from the original transcript is marked unconfirmed if the full Arabic reading does not corroborate it.

If the date remains unclear, the reviewer can play the flagged turn and record the date they heard or mark it unclear. The observation is saved in review history. Recording it keeps the case with the reviewer. A temporary transcription failure gets one retry. If enabled transcription still fails or returns no usable speech, the app holds payment for review and keeps the original WAV playable.

The four French files use synthetic Windows speech. Regenerate them with `demo/audio/generate_tts.ps1`. The two Darija files use local Piper speech from the same manifest. With the [Darija voice and runtime](demo/darija/README.md#regenerate-locally) installed, run `python demo/darija/generate.py <model.onnx> demo/audio --voice-notes`. All six fixtures contain synthetic speech. Open each saved run, play each turn from the voice-note panel, and check the cited date, amount and route against the script.

## Record live results after the merge

- Record the Git revision, verifier mode, hardware, model versions or checkpoint digests, prompt versions, and whether each measured run is fixture, replay, or live.
- Run the protected split with the labels held out of inference. Compare the deterministic and AI-assisted paths on the same inputs. For the vision comparison, run YOLO alone, full-image Qwen-VL, and Qwen-VL with YOLO crops on the same photo IDs.
- Report case counts, failures and fallbacks, joint decision and routing accuracy, unsafe automatic decisions, supported citations, and p95 latency. For vision, report applicable box metrics, vehicle part and damage correctness, and peak GPU memory. Keep the public benchmark separate from the protected results. [Results checklist](RESULTS_EXPECTATIONS.md) · [Public fixture benchmark](results/REPORT.md)

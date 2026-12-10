# VeriClaim · Team Innovators

VeriClaim is an automobile insurance claim prototype for HackShield Graduate Hackathon 2026, Data & AI. It reconciles a declaration, policy, repair PDF and photo, with optional French or Moroccan Darija voice notes. The saved decision cites the applicable policy and the source evidence. Evidence conflicts can hold payout and route a case to ordinary or fraud review.

## Install and run locally

Install Python 3.12 or later, [uv](https://docs.astral.sh/uv/getting-started/installation/) and Node.js 20.9 or later with npm. Run these commands from the repository root in PowerShell.

Start the API in one terminal.

```powershell
uv sync --locked
$env:VERICLAIM_MODEL_MODE = "off"
uv run --locked uvicorn src.vericlaim.api:app --host 127.0.0.1 --port 8000
```

Start the reviewer interface in a second terminal.

```powershell
npm.cmd --prefix web ci
npm.cmd --prefix web run dev
```

Open the [reviewer interface](http://127.0.0.1:3000) or [API docs](http://127.0.0.1:8000/docs). The CPU profile needs no model downloads or credentials. On Unix shells, use `export VERICLAIM_MODEL_MODE=off` and replace `npm.cmd` with `npm`. Scanned PDF OCR requires Tesseract. [Setup, live GPU adapter, optional models and isolated workers](SETUP.md)

## Run the demonstration

1. Select `CLM-SYN-001` in the dashboard. Upload the [synthetic photo](web/public/damage-sample.webp), [repair estimate](demo/estimate.pdf) and [matching vision replay](demo/vision-replay.json). The saved decision shows €1,550 and two clickable regions. The replay uses hand-authored annotations.
2. Try the [blurred photo](demo/photo-low-quality.webp) and [its matching replay](demo/vision-low-quality.json) with the same PDF. The case goes to ordinary human review with payout held.
3. Run `CLM-SYN-003` to inspect the material estimate date and amount conflicts. The fraud-review trigger fires at a displayed index of 0.60 and holds payout.
4. Open a saved case to trace the decision back to the clauses and source evidence. The reviewer can request a replacement or clarification and inspect the subsequent evidence snapshot.

[Main demonstration (7:21)](submission/VeriClaim-Demo.mp4) · [English captions](submission/VeriClaim-Demo.en.srt) · [Short demonstration (2:50)](submission/VeriClaim-Demo-Short.mp4) · [Darija voice test](demo/darija/README.md) · [Saved decision](demo/accepted-case.json) · [Presenter notes](results/DEMO.md)

## Supplied cases and tests

| Organizer case | Expected coverage and route | Verification |
| --- | --- | --- |
| `CLM-SYN-001` | Covered, automatic, €1,550 | C-01 and C-05 |
| `CLM-SYN-002` | Undetermined, ordinary review | C-03, missing estimate |
| `CLM-SYN-003` | Undetermined, fraud review | C-04, score 0.60, payout held |
| `CLM-SYN-004` | Not covered, automatic | C-02, mechanical exclusion |

```powershell
uv run --locked python -m pytest -q
uv run --locked python -m src.vericlaim.evaluate --verifier process --output data/raw/submission-fixtures.json
npm.cmd --prefix web run build
npm.cmd --prefix web run typecheck
```

The offline Docker evidence records 4/4 organizer routes, 3/3 degraded cases and 45/45 resolved citation references. All three decision profiles matched the four supplied cases and the 40 cases in the single-author scenario matrix. The matrix is a controlled regression cohort. [Offline Docker results](results/common.json) · [Submission branch rerun](results/submission-fixtures.json) · [Experimental protocol, comparison and limits](results/REPORT.md) · [Detector benchmarks](eval/vision/results/STATUS.md)

## Implementation

- FastAPI and Pydantic validate inputs and structured fields. SQLite stores evidence snapshots, decisions and review events. Native PDF text or OCR goes through field, source-span and amount checks.
- A VehiDE-trained YOLOv8s-seg detector localizes candidate regions. Qwen3-VL can interpret the whole image and selected crops. Optional Muse Voice Transcribe supplies timed segments for statement reconciliation.
- BM25 and multilingual E5-small retrieve policy excerpts. The application checks the applicability of retrieved clauses and falls back to the five starter clauses when needed.
- An optional evidence-only Qwen or Muse proposal is checked by a deterministic verifier. Policy, payout, citations and review gates are enforced before publication. The Docker verifier operates offline.

[Setup profiles](SETUP.md) · [EvidenceStore schema](contracts/evidence-store.schema.json) · [Dataset and artifact policy](DATASETS.md) · [Submission package](SUBMISSION.md)

Place full videos, captions, and production assets under `demo/video/` locally. The organizers receive the registration copy of the PDF separately. The public report and the 7:21 walkthrough are in the submission folder. [Submission files](submission/README.md)

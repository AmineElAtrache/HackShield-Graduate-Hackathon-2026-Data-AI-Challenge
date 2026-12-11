# VeriClaim · Team Innovators

**HackShield Graduate Hackathon 2026 · Data & AI**

VeriClaim is an auto insurance claims prototype that reconciles declarations, policies, repair PDFs, vehicle photos and optional French or Moroccan Darija voice notes. Each saved decision cites its policy clauses and source evidence. Conflicting or incomplete evidence can hold payout and send a claim to review.

**[Watch the full demo (7:21)](https://drive.google.com/file/d/1N3b-sCKGd4-rlHshwCEZaZ6KnWQW_Djh/view?usp=sharing)** · [English captions](submission/VeriClaim-Demo.en.srt) · [Short demo (2:50)](https://drive.google.com/file/d/13zaKuEY7FafDQQxwgusQGmK4yFWWWY-Y/view?usp=sharing) · [Submission report (PDF)](submission/VeriClaim-Innovators-Report.pdf) · [Submission folder](submission/)

![VeriClaim decision showing a covered claim, a €1,550 eligible payout, and citations to clauses C-01 and C-05](submission/claim-decision.png)

*Synthetic claim `CLM-SYN-001` in the reviewer UI. This run includes a transcribed French voice note and a locally verified decision.*

## Quick start

Install Python 3.12 or later, [uv](https://docs.astral.sh/uv/getting-started/installation/) and Node.js 20.9 or later with npm. From the repository root, start the API in one PowerShell terminal.

```powershell
uv sync --locked
$env:VERICLAIM_MODEL_MODE = "off"
uv run --locked uvicorn src.vericlaim.api:app --host 127.0.0.1 --port 8000
```

Start the reviewer UI in a second terminal.

```powershell
npm.cmd --prefix web ci
npm.cmd --prefix web run dev
```

Open the [reviewer UI](http://127.0.0.1:3000) or [API docs](http://127.0.0.1:8000/docs). The CPU demo needs no model downloads or credentials. On Unix, use `export VERICLAIM_MODEL_MODE=off` and replace `npm.cmd` with `npm`. Scanned PDF OCR requires Tesseract. [Setup and live inference profiles](SETUP.md)

## Try the demo

1. Select `CLM-SYN-001` and upload the [synthetic photo](web/public/damage-sample.webp), [repair estimate](demo/estimate.pdf), and [matching vision replay](demo/vision-replay.json). The saved decision shows **€1,550** and two clickable photo regions from the hand-authored replay. Open a citation to inspect its source.
2. Upload the [blurred photo](demo/photo-low-quality.webp) with [its matching replay](demo/vision-low-quality.json) and the same estimate. The case goes to human review with payout held.
3. Run `CLM-SYN-003`. The estimate predates the incident and its amount conflicts with the declaration. **C-04 requires fraud review and holds payout.** The displayed risk index is **0.60**. The general threshold for score-based routing is **0.65**.

[Saved decision JSON](demo/accepted-case.json) · [Darija voice demo](demo/darija/README.md) · [Presenter notes](results/DEMO.md)

## Architecture

```mermaid
flowchart TB
    intake["Claim intake<br/>Declaration · repair PDF · photo · optional voice"]
    extract["Validate, extract and reconcile<br/>Structured fields, observations and conflicts"]
    evidence["EvidenceStore<br/>Versioned snapshot and source IDs"]
    rules["Policy and risk rules<br/>Baseline decision, payout and route"]
    model["Optional Qwen or Muse proposal<br/>Structured evidence and approved clauses"]
    verify["Deterministic verifier<br/>Checks citations, payout and route"]
    outcome["Saved decision<br/>Automatic outcome or review queue"]

    intake --> extract --> evidence
    evidence --> rules --> verify --> outcome
    evidence -.-> model -.-> verify

    classDef source fill:#F2F5FC,stroke:#9BAAC9,color:#172545,stroke-width:1.5px
    classDef record fill:#E6EEFF,stroke:#5477C4,color:#162E66,stroke-width:1.5px
    classDef optional fill:#F4EDFF,stroke:#8D69B5,color:#3B235B,stroke-width:1.5px,stroke-dasharray:5 3
    classDef verified fill:#E1F4ED,stroke:#4C987D,color:#123E31,stroke-width:1.5px
    class intake,extract,rules source
    class evidence record
    class model optional
    class verify,outcome verified
```

FastAPI validates intake and SQLite stores evidence snapshots, decisions and review events. If the optional proposal fails verification, the system uses the verified rules baseline. [EvidenceStore schema](contracts/evidence-store.schema.json) · [Model and worker setup](SETUP.md) · [Data and artifact policy](DATASETS.md)

## Results and tests

The offline Docker run matched **4/4 organizer cases** and **3/3 degraded cases**, and resolved **45/45 citation references**. The four organizer fixtures averaged **1.24 s per case** with **1.31 s p95**, including verifier startup and with zero hosted model calls. The separate 40-case regression set was written by one author and awaits independent review. [Raw results](results/common.json) · [Protocol and limitations](results/REPORT.md) · [Detector benchmarks](eval/vision/results/STATUS.md)

| Organizer case | Expected outcome | Policy |
| --- | --- | --- |
| `CLM-SYN-001` | Covered automatically, €1,550 eligible payout | C-01, C-05 |
| `CLM-SYN-002` | Coverage undetermined, human review for a missing estimate | C-03 |
| `CLM-SYN-003` | Coverage undetermined, fraud review with payout held | C-04 |
| `CLM-SYN-004` | Automatically excluded for mechanical failure | C-02 |

```powershell
uv run --locked python -m pytest -q
uv run --locked python -m src.vericlaim.evaluate --verifier process --output data/raw/submission-fixtures.json
npm.cmd --prefix web run build
npm.cmd --prefix web run typecheck
```

[Submission package](submission/README.md) · [Submission branch test results](results/submission-fixtures.json)

# Amine’s workstation and review handoff

The local release checks exercised both technical roles on Mounim’s laptop. Use the portable source archive for the synthetic CPU check and the separate B4–B5 protocol for authorized private photo captures. [Release audit](RELEASE_AUDIT.md) · [Final end-to-end checks](darija-release-check.json) · [Private capture protocol](../eval/vision/B4_B5.md)

After adding the blind-review and export-policy regressions, the local suite passed **242 of 242 tests** and **10 of 10 subtests**.

## Run the portable synthetic check

Extract the source ZIP into a short Windows path such as `C:\vc\app`. Use Python 3.12, uv, Node and npm. No model weights or hosted credentials are needed for the synthetic check. Open PowerShell in the extracted directory.

```powershell
uv sync --locked --python 3.12
npm.cmd --prefix web ci
uv run --locked python -m src.vericlaim.evaluate --verifier process --output data/raw/amine-claim-check.json
```

In the API terminal start the deterministic profile.

```powershell
$env:VERICLAIM_MODEL_MODE = 'off'
$env:VERICLAIM_ALLOW_HOSTED_AUDIO = '0'
uv run --locked uvicorn src.vericlaim.api:app --host 127.0.0.1 --port 8000
```

In a second terminal start the reviewer UI.

```powershell
$env:VERICLAIM_API_URL = 'http://127.0.0.1:8000'
npm.cmd --prefix web run dev
```

Open the reviewer dashboard at `http://127.0.0.1:3000`. Use the bundled clear and blurred images, estimate and sidecars from the setup guide. Check the two region links on the clear case, the held payment on the blurred case, and the original evidence links. The four organizer cases and three degraded cases are written to the local JSON above. The portable ZIP includes the synthetic video backup. [Upload files and expected results](../SETUP.md#replay-photo-and-pdf-together-on-a-cpu)

## Review results to return

| Item | Record |
| --- | --- |
| Amine’s second workstation | Source revision or ZIP digest, four-case and degraded-case results, and any setup exception. For the authorized private B4–B5 test, also return its `api-report.json` and `ui-report.json`. |
| Export policy | Record acceptance of v1 or specify changes. The regression checks cover the 24-item limits, stable confidence ties, uncertain or duplicate crops, and label disagreements. [Vision policy](../eval/vision/B4_B5.md#acceptance-and-sign-off) |
| Independent label review | Fill the blank answers for the 40 claims and 42 retrieval queries before seeing reference labels. Protected vision photos are indexed locally by hash for an authorized reviewer. Record notes before viewing the author’s overlays. [Review protocol](../eval/claims/INDEPENDENT_REVIEW.md) |
| Joint rehearsal | Run both presenter sections, record elapsed time and one failure explained by each person. [Five-minute walkthrough](DEMO.md) |

The team still needs ML2 redistribution and VehiDE display clearance, the organizer’s participant rules on AI assistance, the exact SecDojo submission target and the receipt. Preserve the private review data and keep raw media out of Git. [Delivery guide](../SUBMISSION.md)

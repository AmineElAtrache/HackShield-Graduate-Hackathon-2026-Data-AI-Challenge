# Mounim's integrated MVP rehearsal

The integration starts at `origin/MVP` commit `01efb7d`. The real ML2/Qwen result now passes Amine's strict `VisionResult` validator and can be reopened in the claim viewer. The synthetic claim form and estimate exercise the application with a real VehiDE damage photograph. Use this case for demonstrating evidence handling. Its claim decision has no real insurance ground truth.

## API boundary

Run `python -m src.vericlaim.specialists.vision.export TRACE.json SIDECAR.json` in the locked API environment. Upload the original photo with this sidecar and the matching run and attachment IDs. The full trace stays private. The public contract carries the photo SHA-256, EXIF-oriented dimensions, canonical class, normalized geometry, detector confidence and model revisions.

The exporter selects up to 24 highest-confidence regions and preserves the numeric IDs assigned by the detector. Input order resolves ties. It excludes observations for omitted regions. Because v1 has no uncertainty flag and accepts one crop observation per region, uncertain observations and multiply described crop regions stay solely in the trace. Full-image observations use a null region index. The exporter normalizes part text into lower-case labels. Distinct detector and interpreter damage labels remain available to the verifier, which can record disagreement. This conservative policy is proposed for Amine's review.

## Rehearse on a workstation

For Amine's independent B4–B5 check, use the [portable workstation handoff](B4_B5.md). It exercises the captured live and replay results, degraded input, wrong-photo rejection and browser region clicks using the CPU application.

1. Install the API and web dependencies from the [merged setup](../../SETUP.md). Prepare the pinned photograph, checkpoint and replay as described in the [vision guide](README.md). Run the live and offline backup commands in that guide. To test the exact same captured output on the second machine, use the authorized original photo and both private traces with the manifest from this revision.
2. Start the baseline API on loopback port 18200 with model mode off. Start the assisted API on 18201 with model mode local, semantic assessment enabled and `VERICLAIM_OLLAMA_BASE_URL=http://127.0.0.1:11435`. For this rehearsal both APIs used `VERICLAIM_RUNTIME_DIR=data/raw/mvp-integration` (absolute path). The reviewer UI on 13200 used `VERICLAIM_API_URL=http://127.0.0.1:18200`.
3. Run the commands below from the repository root. The smoke program defaults to the live/replay traces in `data/raw/vision/demo`. Pass `--trace-dir` to select a separate rehearsal directory. It creates a 32-pixel degraded image and sends a different photo against the live hash for the rejection check. For the browser and dataset audit use a separate Python environment with Playwright, Pillow, ImageHash, OpenCV, and scikit-learn, plus an installed Edge browser. The geometry test uses the detector environment.

```powershell
.venv/Scripts/python -m pytest -q -rs
npm.cmd --prefix web run build
npm.cmd --prefix web run typecheck
.venv/Scripts/python eval/vision/mvp_smoke.py
data/raw/integration-check/Scripts/python eval/vision/mvp_ui.py
.venv/Scripts/python eval/vision/mvp_smoke.py --api http://127.0.0.1:18201 --assisted
data/raw/integration-check/Scripts/python eval/vision/validate_cohorts.py
data/raw/vision-cpu/Scripts/python eval/vision/check_geometry.py
python eval/vision/review_labels.py
```

Open `/claims/<run_id>` on the reviewer UI using the IDs in `data/raw/mvp-integration/uploads.json`. Check the profile, each clickable box, the attached observations and the verified decision. On the second workstation, record the tested commit, fixture or photo hash, pass/fail for each case and reviewer. The private overlay directory contains 100 protected photos with polygon and annotation IDs. Record label corrections in its checklist and preserve the original frozen labels and results.

## Local acceptance evidence

The original handoff runs below document the behavior before the text-model fix. The later single-workstation release passed the synthetic semantic case with live Qwen and the Docker verifier. See the [release measurements](../../results/REPORT.md).

The Windows Python suite passed all 109 tests and 10 subtests with zero skips. The scanned-PDF test ran real English OCR using Tesseract 5.5.5 and checked the extracted amount and page citations. Both the production Next.js build and the TypeScript check passed. On Mounim's laptop the OCR runtime is installed privately under the ignored project data directory. These commands reproduce the Python run from the repository root in one PowerShell session.

```powershell
$ocrRoot = (Resolve-Path data/raw/mvp-integration/ocr-runtime).Path
$env:VERICLAIM_TESSERACT = Join-Path $ocrRoot Library/bin/tesseract.exe
$env:TESSDATA_PREFIX = Join-Path $ocrRoot share/tessdata
.venv/Scripts/python -m pytest -q -rs
```

The synthetic baseline smoke passed replay, degraded-photo and semantic-fallback cases. On the assisted endpoint, replay and degraded-photo cases passed. For the synthetic semantic estimate, Qwen validated the document. Its proposal returned `proposal_clause_mismatch` and its contract assessment returned `grounding_rejected`. The app saved the verified baseline payout of EUR 1,550. The strict semantic acceptance test failed both model-stage checks. The following commands reproduce the synthetic checks independently of the real-photo test.

```powershell
.venv/Scripts/python -m src.vericlaim.vision_smoke --api http://127.0.0.1:18200 --semantic fallback --output-dir data/raw/mvp-integration/smoke-baseline
.venv/Scripts/python -m src.vericlaim.vision_smoke --api http://127.0.0.1:18201 --semantic verified --output-dir data/raw/mvp-integration/smoke-assisted
```

- Live and replay each produced three regions and two crop observations. All six region clicks navigated to the correct details, including the small region partially covered by the large box. Both model disagreements survived export. The degraded input displayed a low-quality status with zero region links. All three saved decisions had verified receipts and routed to human review without a payout. The altered photo was rejected with HTTP 422 and `vision_image_mismatch`. The latest end-to-end hybrid run took 69.42 seconds on the RTX 4060. DirectML detector inference took 87.6 ms and the optional Qwen vision stage took 63.16 seconds. The frozen detector benchmark reports warm latency separately.
- The assisted endpoint used the local text model. On the latest real-photo case, its document, proposal and contract stages reported `semantic_span_mismatch`, `proposal_clause_mismatch` and `grounding_rejected`, respectively. An earlier run also recorded a document timeout. The app saved a verified human-review decision for each real-photo case.
- The 64-bit pHash audit checked every one of the 10,000 cross-split pairs. The smallest Hamming distance was 12, above the candidate threshold of 8. This screen cannot establish vehicle identity or upstream training independence. All 17 scikit-learn comparisons reproduced the recorded true positives, false positives, false negatives and micro-F1. [Validation results](results/integration-validation.json)
- The calibration used every fifth development photo starting at ID 1, visually reviewed by the assistant. The twenty originals showed visible scene detail; the night scene at ID 76 has limited damage context. Each original contributed blur, dark and bright controlled variants. Ten source photos were used for fitting and ten for checking; all derivatives of a source stayed together. Existing cutoffs (Laplacian variance below 2 and luminance-tail fraction above .98) tied for best on the fit set and reached balanced accuracy 1.0 on these controlled check sets. This supports retaining the frozen severe-degradation gate. Natural borderline blur and low-light examples still need human labels.
- All eight EXIF orientations passed a raster-based test with an asymmetric marker and rectangular source, 640-pixel letterboxing, detector coordinate inversion and normalized display mapping. Maximum error was 0.56 pixels or less. [Geometry results](results/geometry-roundtrip.json)

## Release status

The subsequent single-workstation release exercised both roles. The real-photo text model validated the document and the verifier rejected its proposed decision. The photo stayed in human review. On the synthetic semantic estimate the text proposal also passed through an independently isolated local Docker proposer and offline verifier. The reviewer UI supports audited estimate replacement. See the [current release report](../../results/REPORT.md) and [single-presenter demo](../../results/DEMO.md).

Amine's independent machine run, agreement on export policy, joint protected-label review and rehearsal require teammate sign-off. The pinned ML2 repository has no license file and GitHub reports no repository license. The checkpoint and raw photos stay outside Git. Obtain a grant covering checkpoint redistribution before bundling it. The team must confirm the organizer's delivery channel and deadline in SecDojo, approve the tested revision, merge into `BRANCH_Innovators`, and retain the actual submission receipt. [Publisher repository](https://github.com/Phuong6fois7/automatic-car-damage-detection-ml2/tree/e74768f376df29b48458c8bbba188bf701dcca03)

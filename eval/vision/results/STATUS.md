# VeriClaim vision benchmark on Mounim's RTX 4060

**Use ML2 YOLOv8s-seg for local damage localization.** It covered all seven VehiDE classes and ranked first among the four segmentation models on the development comparison. Use its regions as observations for a reviewer. The measured recall is too low to clear a claim on the basis of an empty overlay. Public redistribution of the ML2 checkpoint still needs permission. [Model sources and reproduction](../README.md) · [Artifact manifest](../manifest.json)

## Detector comparison

The complete VehiDE archive contains 13,945 JPEGs and two annotation files. All 13,947 members passed CRC validation. SHA-256 checks matched all 200 benchmark photos to the complete archive, and both annotation files matched the compact sample byte for byte. [Archive verification](vehide-archive.json)

Each candidate processed the same 100 development photos with zero execution errors. AP below is COCO AP averaged over IoU 0.50–0.95. Mapped AP uses each candidate's supported categories, so the category sets differ. The common column uses only dent and paint scratch. Negative controls count two additional manually screened undamaged views. [Per-class results and timing CSV](dml/development.csv) · [Comparison chart](dml/development.png) · [Engineering rankings](dml/selection.json)

| Candidate | Mapped box AP | Common box AP | Mask AP | p95 ms | Controls triggered |
|---|---:|---:|---:|---:|---:|
| ML2 YOLOv8s-seg | .352 | .119 | .266 | 173 | 0/2 |
| AUTOPS YOLO11s-seg | .191 | .048 | .104 | 190 | 2/2 |
| AUTOPS YOLO26s-seg | .194 | .060 | .067 | 155 | 2/2 |
| AUTOPS YOLOv8s-seg | .159 | .043 | .094 | 183 | 2/2 |
| XCarDamage YOLO11m | .423 | — | — | 57 | 2/2 |
| YOLO-World small v2 | .017 | .000 | — | 40 | 0/2 |

XCarDamage's .423 covers four mapped classes. Its scratch-related native labels could not be mapped unambiguously to paint scratch. YOLO-World received the highest weighted localization score because of its speed and control performance, yet displayed zero regions on all 100 development images at confidence .25. ML2 displayed regions on 94, had the highest common AP and won the segmentation ranking. This decision preceded ML2's protected evaluation. Two controls are too few to estimate a deployment false-positive rate.

## Protected detector result

The 100 reserved images contain 294 labeled instances. ML2 processed all 100 on the **NVIDIA GeForce RTX 4060 Laptop GPU** using ONNX Runtime DirectML, batch one, FP32 at 640 pixels. The runtime profile recorded 103 DirectML provider events. Warm detector latency was 119 ms at p50 and 163 ms at p95, with a mean of 120 ms. Loading took 3.47 s. Sampled device-wide GPU usage peaked at 285 MiB during the detector run. [Full protected measurements](dml/protected-ml2.json)

| Protected metric | Result |
|---|---:|
| Box AP50 / AP50–95 | .447 / .273 |
| Mask AP50 / AP50–95 | .409 / .214 |
| Precision / recall / F1 at confidence .25 and IoU .50 | .504 / .384 / .436 |
| True positives / false positives / missed instances | 113 / 111 / 181 |
| Images with zero displayed detections | 8/100 |
| Dent recall / paint-scratch recall | 13/48 / 38/114 |

ML2 missed 76 of 114 annotated scratches. On protected image 1 it missed a scratch whose annotated pixel box begins at (1018, 67) and measures 247 × 572. Its private example overlay and instance-level false-positive and false-negative lists are under `data/raw/vision/runs/protected-dml/ml2/`. VehiDE trained ML2 and XCarDamage. The split excludes overlapping filenames, byte hashes and identifiable capture groups, but prior checkpoint exposure to official validation images and vehicle identity cannot be ruled out. [Split and class counts](frozen-split.json)

## Matched image-level damage recognition

For each photo, count each distinct damage category once. The comparison uses all seven classes, confidence .25 for ML2 and non-uncertain, known labels for Qwen. These scores assess presence of categories. Only the detector earns localization and segmentation metrics.

| Profile | Dev micro-F1 (12 photos) | Protected micro-F1 (100 photos) | Protected p50 / p95 |
|---|---:|---:|---:|
| ML2 labels | .769 | .720 | .119 / .163 s |
| Qwen full image | .579 | .527 | 3.59 / 9.27 s |
| Qwen full image plus up to two ML2 crops | .703 | .576 | 6.61 / 10.02 s |

Both Qwen modes completed all 100 protected requests. The crop profile used its full-frame fallback on eight images with no displayed detection. Qwen timings cover opening the prepared image, crop construction and the local model request, using saved detector predictions. A live hybrid also pays the detector cost. Keep ML2 labels as the primary output. Cited Qwen part and severity descriptions are optional, unverified context. VehiDE lacks independent severity and part labels for this comparison. [Detector scores](dml/detector-semantics.json) · [Protected ML2 labels](dml/protected-ml2-semantics.json) · [Protected full frame](protected-qwen-full.json) · [Protected crops](protected-qwen-crops.json)

The installed Ollama tag resolved to a quantized thinking variant. The initial 350-token chat profile failed on 12/12 full-frame and 11/12 crop requests. A 2,048-token chat trial still failed on 5/12 and 9/12 respectively. The final adapter used an explicit final-answer template, ordered image slots and schema-constrained JSON. This configuration was fixed on development images before the protected Qwen run. [Development full-frame results](qwen-full.json) · [Development crop results](qwen-crops.json) · [Cold/warm runtime](runtime-qwen3-vl-4b.json)

## Claim handoff and demonstration

Amine's `qwen3.5:4b` text model was downloaded and all registry layer checksums were verified. On the RTX 4060 it returned the required JSON in 12.75 s from a cold start and 0.327 s on the warm repeat. Ollama reported 3.13 GiB of resident VRAM. The probe requested one hour of residency when it finished. These timings are for one short text prompt at batch one. [Text-model runtime profile](runtime-qwen3.5-4b.json)

On four public synthetic cases the fixture pipeline matched coverage, route, risk and all required clause citations on 4/4. The single Qwen model given the case packet matched all four checks on 1/4. Qwen given only the extracted evidence also matched 1/4. For example, both Qwen profiles routed the missing-estimate case automatically although the expected outcome was human review. Keep final routing with the existing claim pipeline. The separate image-only PDF probe recovered DEV-001, 2026-11-18 and EUR 1,850 in 1.63 s. One synthetic scan cannot establish OCR accuracy. [Case-by-case baseline](claim-baseline.json)

The local hybrid demo produced three detector regions, two semantic observations and a validated hash-bound replay. `VisionResultOverlay` type-checked against React. A DOM interaction test clicked a region and recovered its corresponding evidence ID. Five synthetic responses cover success, low quality, empty detections, disagreement and missing weights. The live example and backup are kept in `data/raw/vision/demo/`. [Handoff scenarios](../replay/scenarios.json) · [Quality checks](quality-checks.json)

The live and replay outputs passed the API and browser checks in Amine's application on Mounim's laptop. The second-machine rehearsal, joint review of protected labels and release sign-off are pending. Use the published evaluation metadata and synthetic examples for sharing. Review checkpoint and photo rights before publishing weights or real overlays. [Integration acceptance results](../MVP_HANDOFF.md)

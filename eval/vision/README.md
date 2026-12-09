# VeriClaim vision benchmark

Run commands in PowerShell from the repository root on Mounim's laptop. Large assets, reference notebooks, licensed images, private labels and per-image outputs live in the ignored `data/raw/vision/` directory.

## Acquire the inputs

Use Python 3.12 with requests and Pillow for acquisition. The measured Windows inference environment uses Python 3.11 and DirectML. Versions and weight digests are recorded in [manifest.json](manifest.json).

```powershell
python eval/vision/fetch.py
python eval/vision/controls.py
python eval/vision/large_assets.py dataset
python eval/vision/portable_runtime.py
python eval/vision/large_assets.py qwen
```

`fetch.py` checks the frozen checkpoint and notebook hashes and records the sources in `downloads.json`. The measured profile below reconstructs the scored cohort from the compact archive. The sample builder reads the complete local VehiDE archive when present and can also retrieve just the required members from Kaggle.

## Sources and interpretation

| Asset | Provenance and use |
|---|---|
| VehiDE v1 | Kaggle lists Apache 2.0. The archive's training and validation annotations cover 11,621 and 2,324 photos respectively. Source-image display and publication rights need separate consideration. [Dataset](https://www.kaggle.com/datasets/hendrichscullen/vehide-dataset-automatic-vehicle-damage-detection) |
| ML2 YOLOv8s-seg | VehiDE-trained segmentation model. The repository provides French class names and its own evaluation figures. The checkpoint's redistribution license needs confirmation. [Source](https://github.com/Phuong6fois7/automatic-car-damage-detection-ml2) |
| XCarDamage YOLO11m | VehiDE-trained detector. Repository license is MIT. Verify checkpoint and upstream model terms and ambiguous classes before deployment. [Source](https://github.com/DileepreddeS/XCarDamage) |
| AUTOPS YOLOv8s-seg, YOLO11s-seg, YOLO26s-seg | The model card declares AGPL-3.0 and CarDD training. The three segmentation variants use folders V2.8.0.196, V2.8.4.226 and V3.0.8.4.226 respectively. [Model card](https://huggingface.co/abdullahg7/AUTOPS-yolo_models) |
| YOLO-World | Ultralytics small World-v2 checkpoint with an explicit damage prompt vocabulary. Record auxiliary text encoder setup and the checkpoint's license. [Documentation](https://docs.ultralytics.com/models/yolo-world/) |
| Qwen | Ollama qwen3-vl:4b. Verify all registry blob digests, including the visual projector, and report the model digest for each measured run. [Model](https://ollama.com/library/qwen3-vl:4b) |

Two manually screened Commons controls have no obvious exterior damage in the displayed view. Their small denominator supports a count of triggered images only. Keep the recorded author, license, source URL and original metadata with each photo. [Ford](https://commons.wikimedia.org/?curid=329429) · [Porsche](https://commons.wikimedia.org/?curid=29171275)

## Evaluate

```powershell
$visionPython = 'data/raw/vision-env/Scripts/python.exe'
& $visionPython eval/vision/run.py --split development
& $visionPython eval/vision/report.py
```

Each detector receives the same photos at batch one, FP32, image size 640 and a maximum of 100 detections. GPU timing follows a warm-up and uses CUDA synchronization. It covers the Ultralytics prediction call. Loading, image screening and serialization have different timing boundaries. The memory column measures PyTorch allocations. Model outputs retain native labels. Shared dent/scratch AP applies only to candidates with a defensible mapping for both categories. Full mapped-category AP has different class coverage across models. Masks are scored on segmentation outputs. For point precision, recall and F1 use confidence 0.25 and IoU 0.50. Colored example overlays remain in the private run directory.

For matched semantic evaluation, extract the portable Ollama runtime locally, set `OLLAMA_MODELS` to the absolute path of `data/raw/vision/ollama-models`, and serve on `127.0.0.1:11435`. Run `qwen_eval.py --detector NAME --limit 12` with the inference Python after measuring and selecting a detector. This evaluates image-level damage labels on identical photos. Part and severity require independently reviewed labels. Each returned observation cites the full frame or a supplied region ID. The adapter returns structured image evidence for the existing EvidenceStore.

Development selection and the final protected run use separate capture groups within the official validation split. Filename-derived groups approximate capture sessions. Underlying vehicle identity and upstream exposure can remain unknown. Both VehiDE-trained candidates may previously have used official validation images for model selection. An independent photo set is needed for a strong generalization claim. Judge release eligibility separately for checkpoint security, license and hardware fit. Inspect the error examples and raw counts before applying engineering weights. Freeze the choice before `run.py --split protected --models NAME`.

## Measured Windows GPU profile

The recorded detector backend is ONNX Runtime DirectML on the NVIDIA adapter. The local Python folder is named `vision-cpu` because its PyTorch installation performs checkpoint import, export and postprocessing on the CPU. The exported neural networks run on the RTX. The adapter verifies its DXGI device and records provider events. See the [benchmark report](results/STATUS.md) and [host versions and weight hashes](manifest.json).

For a fresh Windows environment, use Python 3.11 for the detector tools. Install CPU PyTorch and torchvision, Ultralytics, headless OpenCV, pycocotools, Pillow, numpy, requests, matplotlib, tokenizers and ONNX, matching the recorded versions where listed. Install the DirectML wheel after packages that bring in the CPU ONNX Runtime. Verify that `onnxruntime.get_available_providers()` contains `DmlExecutionProvider`. The separate synthetic claim probe uses Python with Pillow and PyMuPDF. Keep dependencies project-local.

To reconstruct the scored photo cohort, use the seeded compact archive. Preparing straight from the complete archive samples from a larger population and may produce a different cohort. Compare the development and protected manifest hashes in the preparation output with [frozen-split.json](results/frozen-split.json) before comparing scores.

```powershell
$visionPython = 'data/raw/vision-cpu/Scripts/python.exe'
python eval/vision/sample_archive.py
python eval/vision/prepare.py --archive data/raw/vision/sample.zip --count 100 --seed 20261209
& $visionPython eval/vision/world_prompts.py
& $visionPython eval/vision/check_metrics.py
& $visionPython eval/vision/check_preflight.py
& $visionPython eval/vision/run.py --device dml --split development
& $visionPython eval/vision/report.py --backend dml
& $visionPython eval/vision/run.py --device dml --split protected --models ml2
```

For the portable Ollama service on this laptop, start it once if the health request to `http://127.0.0.1:11435/api/tags` fails. The benchmark uses its local registry store. The official Windows distribution can also serve the same verified blobs. On another host compare the model digests against the report.

```powershell
$env:OLLAMA_HOST = '127.0.0.1:11435'
$env:OLLAMA_MODELS = (Resolve-Path 'data/raw/vision/ollama-models').Path
$env:OLLAMA_VULKAN = '1'
Start-Process -FilePath 'data/raw/vision/ollama-portable/ollama.exe' -ArgumentList 'serve' -WindowStyle Hidden
```

```powershell
& $visionPython eval/vision/qwen_eval.py --backend dml --detector ml2 --limit 12
& $visionPython eval/vision/qwen_eval.py --backend dml --detector ml2 --split protected --limit 100
python eval/vision/claim_baseline.py
& $visionPython eval/vision/handoff.py
python -m unittest discover -s tests
```

For Amine's text stages, pull the model into the same local Ollama store and warm it after the vision trials. The probe unloads that model once, times the cold and warm requests and records device-wide memory and Ollama's resident VRAM under `results/`. Keep the model resident for the scheduled demonstration window.

```powershell
$env:OLLAMA_HOST = '127.0.0.1:11435'
& 'data/raw/vision/ollama-portable/ollama.exe' pull qwen3.5:4b
python eval/vision/prewarm.py qwen3.5:4b --keep-alive 1h
```

If the Windows pull stalls, `python eval/vision/resume_text.py` reuses its local partial ranges and verifies the registry digests before registering the model.

For the frozen live demonstration use the development photograph identified by its hash in the manifest. Keep the resulting JSON beside the private photo collection and pass its `evidences` array to the image specialist handoff. The reviewer mounts `VisionResultOverlay` with that result and an authorized URL for the **EXIF-oriented** original. `bbox_xyxy` is normalized to this image. Every detector region has a source reference and each grounded semantic response cites the region it describes.

```powershell
$split = Get-Content data/raw/vision/prepared/development.json -Raw | ConvertFrom-Json
$manifest = Get-Content eval/vision/manifest.json -Raw | ConvertFrom-Json
$image = $split.images | Where-Object sha256 -eq $manifest.demo_photo_sha256
$photo = Join-Path data/raw/vision/prepared $image.file_name
& $visionPython eval/vision/infer.py $photo --device dml --checkpoint data/raw/vision/ml2.pt --qwen --output data/raw/vision/demo/live-hybrid.json
```

For the offline backup run the following command using the same photo. It checks the photo hash, detector checkpoint, inference settings, adapter source hashes and semantic model revision against the release manifest. The returned profile is `replay`.

```powershell
python -m src.vericlaim.specialists.vision.replay $photo data/raw/vision/demo/live-hybrid.json --output data/raw/vision/demo/replay-hybrid.json
```

The recorded examples reside in `data/raw/vision/demo/`. Share the [synthetic scenarios](replay/scenarios.json) across machines for contract checks. The `runtime-*.json` files measure model load with a minimal structured prompt. The image benchmark files measure realistic photo requests.

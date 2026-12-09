# Run VeriClaim locally

## API and review UI

Install Python 3.12 or later, uv, and the Node version required by `web/package.json`. From the repository root, run the API in one PowerShell terminal.

```powershell
uv sync --locked
uv run --locked uvicorn src.vericlaim.api:app --host 127.0.0.1 --port 8000
```

Run the review UI in another terminal.

```powershell
npm --prefix web ci
npm --prefix web run dev
```

Open the [review UI](http://127.0.0.1:3000) or [API docs](http://127.0.0.1:8000/docs). Choose `CLM-SYN-001` for the €1,550 fixture decision or `CLM-SYN-003` for the review flow. Native PDF text extraction comes with the Python dependencies. Scanned PDF OCR needs a local Tesseract installation with an appropriate language pack.

## Enable the text model

On the machine that will run the API, install and start Ollama, then pull the model once. The Python lockfile installs the client libraries. Ollama manages the weights.

```powershell
ollama pull qwen3.5:4b
uv sync --locked --group models
$env:VERICLAIM_MODEL_MODE = "local"
uv run --locked --group models uvicorn src.vericlaim.api:app --host 127.0.0.1 --port 8000
```

The API connects to Ollama at `127.0.0.1:11434` by default. The text model is opt-in. Live YOLO and Qwen-VL inference depends on the vision teammate's adapter and model weights. [Runtime settings](.env.example)

## Offline container verification

Build the verifier once, then set its mode in the API terminal before launching Uvicorn.

```powershell
docker compose -f compose.verifier.yaml build verifier
$env:VERICLAIM_VERIFIER_MODE = "container"
```

The default verifier mode uses a separate local process. The container mode has networking disabled and needs the built image. [Public fixture benchmark](results/REPORT.md)

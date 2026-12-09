"""Render and transcribe a small number of scanned estimate pages."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from io import BytesIO
from math import isfinite, sqrt
from pathlib import Path
from threading import Lock

import pypdfium2 as pdfium


MAX_OCR_PAGES = 3
MAX_OCR_PIXELS = 8_000_000
OCR_BUDGET_SECONDS = 20
PDFIUM_LOCK = Lock()


class OcrError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def tesseract_binary() -> str | None:
    configured = os.environ.get("VERICLAIM_TESSERACT")
    if configured:
        return shutil.which(configured)
    if binary := shutil.which("tesseract"):
        return binary
    if os.name == "nt":
        program_files = Path(os.environ.get("ProgramFiles", "C:/Program Files"))
        return shutil.which(str(program_files / "Tesseract-OCR" / "tesseract.exe"))
    return None


def _page_png(path: Path, page_number: int, remaining: float) -> bytes:
    if remaining <= 0 or not PDFIUM_LOCK.acquire(timeout=remaining):
        raise OcrError("ocr_timeout")
    try:
        with pdfium.PdfDocument(path) as document:
            page = document[page_number - 1]
            try:
                width, height = page.get_size()
                if not all(isfinite(dimension) and 0 < dimension <= 20_000 for dimension in (width, height)):
                    raise OcrError("ocr_failed")
                scale = min(3.0, 3000 / width, 3000 / height, sqrt(MAX_OCR_PIXELS / width / height))
                bitmap = page.render(scale=scale, draw_annots=False)
                try:
                    with bitmap.to_pil() as image, BytesIO() as output:
                        image.save(output, format="PNG")
                        return output.getvalue()
                finally:
                    bitmap.close()
            finally:
                page.close()
    finally:
        PDFIUM_LOCK.release()


def read_scanned_pages(path: Path, page_numbers: list[int]) -> dict[int, str]:
    if len(page_numbers) > MAX_OCR_PAGES:
        raise OcrError("ocr_page_limit")
    executable = tesseract_binary()
    if executable is None:
        raise OcrError("ocr_unavailable")
    language = os.environ.get("VERICLAIM_OCR_LANG", "eng")
    deadline = time.monotonic() + OCR_BUDGET_SECONDS
    results = {}
    for page_number in page_numbers:
        try:
            image = _page_png(path, page_number, deadline - time.monotonic())
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise OcrError("ocr_timeout")
            result = subprocess.run(
                [executable, "stdin", "stdout", "-l", language, "--psm", "6"],
                input=image,
                capture_output=True,
                check=True,
                timeout=remaining,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            results[page_number] = result.stdout.decode("utf-8")
        except OcrError:
            raise
        except subprocess.TimeoutExpired as exc:
            raise OcrError("ocr_timeout") from exc
        except FileNotFoundError as exc:
            raise OcrError("ocr_unavailable") from exc
        except (OSError, subprocess.CalledProcessError, ValueError, pdfium.PdfiumError) as exc:
            raise OcrError("ocr_failed") from exc
    return results

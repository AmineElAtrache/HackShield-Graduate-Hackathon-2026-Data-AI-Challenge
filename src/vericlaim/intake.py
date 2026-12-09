"""Bound and store PDFs submitted to the synthetic claim demo."""

from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException, Request

from .documents import MAX_PDF_BYTES


MAX_CLAIM_JSON_BYTES = 4096
MAX_VISION_JSON_BYTES = 32768


def check_upload_envelope(request: Request) -> None:
    media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if media_type != "multipart/form-data":
        raise HTTPException(415, detail={"code": "multipart_required"})

    length = request.headers.get("content-length")
    if length is None:
        raise HTTPException(411, detail={"code": "content_length_required"})
    try:
        size = int(length)
        if size < 0:
            raise ValueError
    except ValueError:
        raise HTTPException(400, detail={"code": "invalid_content_length"}) from None

    multipart_overhead = MAX_CLAIM_JSON_BYTES + MAX_VISION_JSON_BYTES + 4096
    if size > MAX_PDF_BYTES + multipart_overhead:
        raise HTTPException(413, detail={"code": "upload_too_large"})


def store_pdf(vault: Path, content: bytes, content_type: str | None) -> tuple[str, Path]:
    if len(content) > MAX_PDF_BYTES:
        raise HTTPException(413, detail={"code": "upload_too_large"})
    if (
        content_type not in (None, "application/pdf", "application/octet-stream")
        or not content.startswith(b"%PDF-")
    ):
        raise HTTPException(415, detail={"code": "pdf_required"})

    attachment_id = f"att-{uuid4().hex}"
    vault.mkdir(parents=True, exist_ok=True)
    destination = vault / f"{attachment_id}.pdf"
    with destination.open("xb") as attachment:
        try:
            attachment.write(content)
        except OSError:
            attachment.close()
            destination.unlink(missing_ok=True)
            raise
    return attachment_id, destination

"""Bound and store evidence files submitted to the synthetic claim demo."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException, Request
from PIL import Image, ImageOps

from .audio import MAX_AUDIO_BYTES, AudioError, validate_wav
from .contracts import AudioIntakeResponse, PhotoIntakeResponse
from .documents import MAX_PDF_BYTES
from .vision import VisionResult


MAX_CLAIM_JSON_BYTES = 4096
MAX_VISION_JSON_BYTES = 32768
MAX_PHOTO_BYTES = 10 * 1024 * 1024
MAX_PHOTO_PIXELS = 20_000_000
MAX_PHOTO_DIMENSION = 10_000
PHOTO_FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
PHOTO_EXTENSIONS = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}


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
    if size > MAX_PDF_BYTES + MAX_PHOTO_BYTES + MAX_AUDIO_BYTES + multipart_overhead:
        raise HTTPException(413, detail={"code": "upload_too_large"})


def store_audio(vault: Path, content: bytes, content_type: str | None) -> tuple[AudioIntakeResponse, Path]:
    if content_type not in (None, "application/octet-stream", "audio/wav", "audio/x-wav", "audio/wave"):
        raise HTTPException(415, detail={"code": "wav_required"})
    try:
        info = validate_wav(content)
    except AudioError as exc:
        status = 413 if exc.code in {"audio_too_large", "audio_too_long"} else 422
        raise HTTPException(status, detail={"code": exc.code}) from None

    attachment_id = f"att-{uuid4().hex}"
    vault.mkdir(parents=True, exist_ok=True)
    destination = vault / f"{attachment_id}.wav"
    with destination.open("xb") as attachment:
        try:
            attachment.write(content)
        except OSError:
            attachment.close()
            destination.unlink(missing_ok=True)
            raise
    metadata = AudioIntakeResponse(
        attachment_id=attachment_id, content_type="audio/wav",
        sample_rate=info.sample_rate, duration_ms=info.duration_ms,
    )
    return metadata, destination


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


def store_photo(
    vault: Path, content: bytes, content_type: str | None, vision: VisionResult | None,
) -> tuple[PhotoIntakeResponse, Path]:
    if len(content) > MAX_PHOTO_BYTES:
        raise HTTPException(413, detail={"code": "photo_too_large"})
    if content_type not in (None, "application/octet-stream", *PHOTO_EXTENSIONS):
        raise HTTPException(415, detail={"code": "photo_required"})
    if vision is not None and vision.image_sha256 is not None and sha256(content).hexdigest() != vision.image_sha256:
        raise HTTPException(422, detail={"code": "vision_image_mismatch"})

    try:
        with Image.open(BytesIO(content), formats=tuple(PHOTO_FORMATS)) as original:
            photo_format = original.format
            media_type = PHOTO_FORMATS[photo_format]
            if content_type in PHOTO_EXTENSIONS and content_type != media_type:
                raise HTTPException(415, detail={"code": "photo_type_mismatch"})
            width, height = original.size
            if max(width, height) > MAX_PHOTO_DIMENSION or width * height > MAX_PHOTO_PIXELS:
                raise HTTPException(413, detail={"code": "photo_dimensions_too_large"})
            if getattr(original, "n_frames", 1) != 1:
                raise HTTPException(422, detail={"code": "animated_photo_unsupported"})
            oriented = ImageOps.exif_transpose(original)
            with oriented, oriented.convert("RGB") as rendered:
                width, height = rendered.size
                if vision is not None and vision.width is not None and (vision.width, vision.height) != rendered.size:
                    raise HTTPException(422, detail={"code": "vision_dimensions_mismatch"})
                rendered.info.clear()
                normalized = BytesIO()
                rendered.save(normalized, format=photo_format)
    except Image.DecompressionBombError:
        raise HTTPException(413, detail={"code": "photo_dimensions_too_large"}) from None
    except (OSError, ValueError, SyntaxError):
        raise HTTPException(422, detail={"code": "invalid_photo"}) from None

    attachment_id = f"att-{uuid4().hex}"
    metadata = PhotoIntakeResponse(
        attachment_id=attachment_id, content_type=media_type, width=width, height=height, vision=vision,
    )
    vault.mkdir(parents=True, exist_ok=True)
    destination = vault / f"{attachment_id}{PHOTO_EXTENSIONS[media_type]}"
    with destination.open("xb") as attachment:
        try:
            attachment.write(normalized.getbuffer())
        except OSError:
            attachment.close()
            destination.unlink(missing_ok=True)
            raise
    return metadata, destination

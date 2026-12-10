"""Read text-layer and scanned estimates from synthetic PDF uploads."""

from os import SEEK_END
from pathlib import Path

from pypdf import PdfReader, apply_configuration

from .fixtures import Estimate, EstimateParseError, parse_labeled_estimate
from .model_gateway import ModelGatewayError, model_enabled
from .ocr import OcrError, read_scanned_pages
from .semantic_documents import extract_semantic_estimate


MAX_PDF_BYTES = 5 * 1024 * 1024
MAX_PDF_PAGES = 10
MAX_CONTENT_BYTES = 2 * 1024 * 1024
MAX_TEXT_CHARACTERS = 100_000


class DocumentError(ValueError):
    """A PDF could not provide a supported native estimate."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _read_pdf_pages(path: Path) -> tuple[list[tuple[int, str]], list[int]]:
    pages: list[tuple[int, str]] = []
    scanned_pages: list[int] = []
    text_chars = 0
    with path.open("rb") as stream:
        if stream.seek(0, SEEK_END) > MAX_PDF_BYTES:
            raise DocumentError("document_size_limit", "The estimate PDF exceeds the size limit.")
        stream.seek(0)
        with apply_configuration(
            maximum_declared_stream_length=MAX_PDF_BYTES,
            array_based_stream_maximum_output_length=MAX_CONTENT_BYTES,
            zlib_maximum_output_length=MAX_CONTENT_BYTES,
            lzw_maximum_output_length=MAX_CONTENT_BYTES,
            run_length_maximum_output_length=MAX_CONTENT_BYTES,
            brotli_maximum_output_length=MAX_CONTENT_BYTES,
            stream_decoding_work_maximum_length=MAX_CONTENT_BYTES * 4,
            stream_parsing_work_maximum_count=100_000,
            page_tree_maximum_entries=128,
            page_tree_maximum_depth=16,
            page_tree_maximum_page_entries=4096,
            jbig2dec_binary=None,
        ):
            reader = PdfReader(stream, strict=True, xref_stream_maximum_entries=100_000)
            if reader.is_encrypted:
                raise DocumentError("document_encrypted", "The estimate PDF is encrypted.")
            page_count = len(reader.pages)
            if not page_count:
                raise DocumentError("document_empty", "The estimate PDF has no pages.")
            if page_count > MAX_PDF_PAGES:
                raise DocumentError("document_page_limit", "The estimate PDF has too many pages.")
            for page_number, page in enumerate(reader.pages, 1):
                contents = page.get_contents()
                if contents is not None and len(contents.get_data()) > MAX_CONTENT_BYTES:
                    raise DocumentError("document_text_limit", "A page exceeds the text extraction limit.")
                page_text = page.extract_text()
                if not page_text.strip() and len(page.images):
                    scanned_pages.append(page_number)
                text_chars += len(page_text)
                if text_chars > MAX_TEXT_CHARACTERS:
                    raise DocumentError("document_text_limit", "The estimate PDF contains too much text.")
                pages.append((page_number, page_text))
    return pages, scanned_pages


def read_pdf_estimate(
    path: Path, *, attachment_id: str, model_stages: dict[str, str] | None = None,
) -> Estimate:
    """Validate repair fields and preserve their original page text spans."""
    try:
        pages, scanned_pages = _read_pdf_pages(path)
    except DocumentError:
        raise
    except Exception as exc:
        # Parsing failures become review issues with stable codes at the API boundary.
        raise DocumentError("document_unreadable", "The estimate PDF could not be read.") from exc

    try:
        return parse_labeled_estimate(pages, attachment_id)
    except EstimateParseError as exc:
        if exc.code != "estimate_missing_fields":
            raise DocumentError(exc.code, str(exc)) from exc
        if not scanned_pages:
            if not any(text.strip() for _, text in pages):
                raise DocumentError("ocr_required", "The estimate PDF has no extractable text.") from exc
            return _semantic_or_review(pages, attachment_id, exc, model_stages)

    try:
        recognized = read_scanned_pages(path, scanned_pages)
    except OcrError as exc:
        raise DocumentError(exc.code, "The scanned estimate could not be read through OCR.") from exc

    combined = [(number, recognized.get(number, text)) for number, text in pages]
    if sum(len(text) for _, text in combined) > MAX_TEXT_CHARACTERS:
        raise DocumentError("document_text_limit", "The estimate PDF contains too much text.")
    try:
        return parse_labeled_estimate(combined, attachment_id, ocr_pages=frozenset(recognized))
    except EstimateParseError as exc:
        return _semantic_or_review(combined, attachment_id, exc, model_stages, frozenset(recognized))


def _semantic_or_review(
    pages: list[tuple[int, str]], attachment_id: str, parse_error: EstimateParseError,
    model_stages: dict[str, str] | None, ocr_pages: frozenset[int] = frozenset(),
) -> Estimate:
    if parse_error.code == "estimate_missing_fields" and model_enabled():
        try:
            estimate = extract_semantic_estimate(pages, attachment_id, ocr_pages=ocr_pages)
        except ModelGatewayError as exc:
            if model_stages is not None:
                model_stages["document"] = exc.code
        else:
            if model_stages is not None:
                model_stages["document"] = "validated"
            return estimate
    raise DocumentError(parse_error.code, str(parse_error)) from parse_error

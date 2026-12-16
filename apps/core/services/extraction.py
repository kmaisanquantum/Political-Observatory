"""Text extraction for uploaded evidence documents.

Every extractor is best-effort: a failure is recorded on the document rather
than raised, and OCR only runs when explicitly enabled. Nothing here reaches the
network, and nothing bypasses a document's protections.
"""
import csv
import io
import json
import re
import zipfile
from html.parser import HTMLParser

from django.conf import settings


class ExtractionError(Exception):
    pass


class _TextHTMLParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self._skip = False

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self._skip = True

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self._skip = False
        if tag in {"p", "br", "div", "li", "tr", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def _decode(data):
    for encoding in ("utf-8", "utf-16", "cp1252", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _extract_pdf(data):
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    text = "\n".join((page.extract_text() or "") for page in reader.pages).strip()
    if not text and settings.OCR_ENABLED:
        text = _ocr_pdf(reader)
    return text, len(reader.pages)


def _ocr_pdf(reader):
    """OCR page images when Tesseract is available. Returns '' when it is not."""
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        return ""
    if settings.TESSERACT_CMD:
        pytesseract.pytesseract.tesseract_cmd = settings.TESSERACT_CMD
    chunks = []
    for page in reader.pages:
        for image in getattr(page, "images", []):
            try:
                chunks.append(pytesseract.image_to_string(Image.open(image), lang=settings.OCR_LANGUAGES))
            except Exception:
                continue
    return "\n".join(chunks).strip()


def _extract_docx(data):
    from docx import Document as DocxDocument

    document = DocxDocument(io.BytesIO(data))
    parts = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append("\t".join(cell.text for cell in row.cells))
    return "\n".join(part for part in parts if part).strip(), None


def _extract_xlsx(data):
    from openpyxl import load_workbook

    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    parts = []
    for sheet in workbook.worksheets:
        parts.append(f"# Sheet: {sheet.title}")
        for row in sheet.iter_rows(values_only=True):
            cells = [str(cell) for cell in row if cell is not None]
            if cells:
                parts.append("\t".join(cells))
    return "\n".join(parts).strip(), None


def _extract_csv(data):
    reader = csv.reader(io.StringIO(_decode(data)))
    return "\n".join("\t".join(row) for row in reader).strip(), None


def _extract_html(data):
    parser = _TextHTMLParser()
    parser.feed(_decode(data))
    return re.sub(r"\n{3,}", "\n\n", "".join(parser.parts)).strip(), None


def _extract_image(data):
    if not settings.OCR_ENABLED:
        raise ExtractionError("OCR is disabled; enable OCR_ENABLED to extract text from images.")
    try:
        import pytesseract
        from PIL import Image
    except ImportError as exc:
        raise ExtractionError(f"OCR dependencies are not installed: {exc}")
    if settings.TESSERACT_CMD:
        pytesseract.pytesseract.tesseract_cmd = settings.TESSERACT_CMD
    return pytesseract.image_to_string(Image.open(io.BytesIO(data)), lang=settings.OCR_LANGUAGES).strip(), None


def extract_text(data, filename):
    """Return (text, page_count) for a supported file. Raises ExtractionError."""
    suffix = (filename.rsplit(".", 1)[-1] if "." in filename else "").lower()
    if suffix == "pdf":
        return _extract_pdf(data)
    if suffix == "docx":
        return _extract_docx(data)
    if suffix == "xlsx":
        return _extract_xlsx(data)
    if suffix == "csv":
        return _extract_csv(data)
    if suffix in ("html", "htm"):
        return _extract_html(data)
    if suffix == "json":
        try:
            return json.dumps(json.loads(_decode(data)), indent=2, ensure_ascii=False), None
        except json.JSONDecodeError as exc:
            raise ExtractionError(f"Invalid JSON: {exc}")
    if suffix in ("txt", "md", ""):
        return _decode(data).strip(), None
    if suffix in ("png", "jpg", "jpeg", "tif", "tiff"):
        return _extract_image(data)
    raise ExtractionError(f"Unsupported file type: .{suffix or 'unknown'}")


def looks_like_zip(data):
    return zipfile.is_zipfile(io.BytesIO(data))

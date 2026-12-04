"""Read auditable text spans from enterprise documents."""

from __future__ import annotations

import re
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from .chunker import is_heading

SYNTHETIC_BANNER = re.compile(r"\bSYNTHETIC (?:RESEARCH DATA|DOCUMENT)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Span:
    id: str
    text: str
    page: int | None
    section: str | None
    paragraph: int
    location: str
    offset: int = 0
    coordinates: str = "normalized-source"


@dataclass
class DocumentSource:
    spans: list[Span]
    errors: list[str]
    title: str | None = None
    sha256: str = ""

    @property
    def synthetic(self):
        return any(SYNTHETIC_BANNER.search(span.text) for span in self.spans)


def _docx(content):
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(BytesIO(content))
    section = None

    def body(container, prefix=""):
        table = 0
        for item in container.iter_inner_content():
            if isinstance(item, Paragraph):
                if item.text.strip():
                    style = item.style.name if item.style else ""
                    yield item.text.strip(), style.startswith("Heading") or style == "Title", prefix
            elif isinstance(item, Table):
                table += 1
                seen_cells = set()
                for row_index, row in enumerate(item.rows, 1):
                    for cell_index, cell in enumerate(row.cells, 1):
                        if cell._tc not in seen_cells:
                            seen_cells.add(cell._tc)
                            location = f"{prefix}table {table}, row {row_index}, cell {cell_index}, "
                            yield from body(cell, location)

    spans = []
    for number, (text, heading, prefix) in enumerate(body(doc), 1):
        if heading and not prefix:
            section = text
        spans.append(Span(f"b{number}", text, None, section, number, f"{prefix}paragraph {number}"))
    title = doc.core_properties.title or None
    return DocumentSource(spans, [], title)


def _text_blocks(text):
    """Use visible headings and blank lines as boundaries, preserving hard wraps."""
    paragraph = []
    for line in text.splitlines():
        line = line.strip()
        if not line or is_heading(line):
            if paragraph:
                yield "\n".join(paragraph), False
                paragraph = []
            if line:
                yield line, True
        else:
            paragraph.append(line)
    if paragraph:
        yield "\n".join(paragraph), False


def _pdf(content):
    from pypdf import PdfReader

    spans, errors = [], []
    section = None
    with BytesIO(content) as stream:
        reader = PdfReader(stream, strict=False)
        if reader.is_encrypted:
            return DocumentSource([], ["encrypted PDF requires decryption"])
        page_count = len(reader.pages)
        for page_number in range(1, page_count + 1):
            try:
                text = reader.pages[page_number - 1].extract_text() or ""
            except Exception as exc:
                errors.append(f"page {page_number}: PDF text extraction failed ({type(exc).__name__})")
                continue
            if not text.strip():
                errors.append(f"page {page_number}: PDF contains no extractable text")
                continue
            for paragraph, (block, heading) in enumerate(_text_blocks(text), 1):
                if heading:
                    section = block
                spans.append(Span(f"p{page_number}b{paragraph}", block, page_number, section,
                                  paragraph, f"page {page_number}, paragraph {paragraph}"))
        if not page_count:
            errors.append("PDF contains no pages")
        title = reader.metadata.title if reader.metadata else None
    return DocumentSource(spans, errors, title)


def read_source(path):
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in {".docx", ".pdf", ".md", ".txt", ".text"}:
        raise ValueError(f"unsupported document type: {path.suffix}")
    try:
        content = path.read_bytes()
        if suffix == ".docx":
            result = _docx(content)
        elif suffix == ".pdf":
            result = _pdf(content)
        else:
            section = None
            spans = []
            for paragraph, (block, heading) in enumerate(_text_blocks(content.decode("utf-8")), 1):
                if heading:
                    section = block
                spans.append(Span(f"b{paragraph}", block, None, section, paragraph, f"paragraph {paragraph}"))
            result = DocumentSource(spans, [])
    except Exception as exc:
        return DocumentSource([], [f"{suffix[1:].upper()} reading failed ({type(exc).__name__})"])
    if not result.spans and not result.errors:
        result.errors.append("document contains no extractable text")
    result.sha256 = sha256(content).hexdigest()
    # Offsets address the normalized reader text joined by one newline.
    from dataclasses import replace
    start = 0
    for index, span in enumerate(result.spans):
        result.spans[index] = replace(span, offset=start)
        start += len(span.text) + 1
    return result

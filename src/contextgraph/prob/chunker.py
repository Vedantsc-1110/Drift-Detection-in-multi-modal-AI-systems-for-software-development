"""Section-aware chunker (PART2_PLAN Task 2.2): long documents -> sections.

Splits at heading boundaries (markdown #, numbered clauses, ALL-CAPS titles,
"Section N" lines); oversized sections split further at paragraph breaks.
Deterministic, stdlib only. Headings stay attached to their section.
"""

from __future__ import annotations

import re

_HEADING = re.compile(
    r"^(#{1,4}\s+.+|\d+(?:\.\d+)*[.\)]\s+.+|[A-Z][A-Z0-9 \-/&]{3,}|Section\s+\d+.*)$"
)


def is_heading(text):
    return bool(_HEADING.fullmatch(text))


def split_headings(text: str) -> list:
    """Split text into (heading, body) sections; heading '' when absent."""
    sections, heading, buf = [], "", []
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if stripped and is_heading(stripped):
            sections.append((heading, "".join(buf)))
            heading, buf = stripped, []
        else:
            buf.append(line)
    sections.append((heading, "".join(buf)))
    return [(h, b) for h, b in sections if h or b.strip()]


def chunk(text: str, max_chars: int = 4000) -> list:
    """Return [{index, heading, text}] chunks, each <= max_chars when possible."""
    chunks = []
    for heading, body in split_headings(text):
        section = (heading + "\n" + body) if heading else body
        if len(section) <= max_chars:
            chunks.append({"heading": heading, "text": section})
            continue
        for para in _split_paragraphs(section, max_chars):
            chunks.append({"heading": heading, "text": para})
    for i, entry in enumerate(chunks):
        entry["index"] = i
    return chunks


def _split_paragraphs(section: str, max_chars: int) -> list:
    parts, current = [], ""
    for para in re.split(r"\n\s*\n", section):
        candidate = (current + "\n\n" + para).strip() if current else para.strip()
        if len(candidate) <= max_chars or not current:
            current = candidate
        else:
            parts.append(current)
            current = para.strip()
    if current:
        parts.append(current)
    return parts or [section]


def located_batches(spans, max_chars=6000):
    """Batch spans without losing their page and paragraph coordinates."""
    from dataclasses import replace

    if max_chars < 128:
        raise ValueError("semantic chunk limit must be at least 128 characters")
    batch, length = [], 0
    for span in spans:
        offset, part = 0, 0
        metadata = min(256, len(span.location)) + min(256, len(span.section or ""))
        budget = max(1, max_chars - metadata - 64)
        while offset < len(span.text):
            end = min(offset + budget, len(span.text))
            if end < len(span.text):
                boundary = span.text.rfind(" ", offset + budget // 2, end)
                if boundary > offset:
                    end = boundary + 1
            part += 1
            segment = (span if offset == 0 and end == len(span.text) else
                       replace(span, id=f"{span.id}.{part}", text=span.text[offset:end],
                               offset=span.offset + offset))
            size = len(segment.text) + metadata + 64
            if batch and length + size > max_chars:
                yield batch
                batch, length = [], 0
            batch.append(segment)
            length += size
            offset = end
    if batch:
        yield batch

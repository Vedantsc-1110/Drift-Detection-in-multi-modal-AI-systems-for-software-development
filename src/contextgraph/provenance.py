"""Provenance helpers: file hashing, artifact records, parse contexts (read-only)."""
from __future__ import annotations

import hashlib
from io import BytesIO, TextIOWrapper
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

from . import REPO_ID


@dataclass(frozen=True)
class Artifact:
    repo_id: str
    relpath: str  # repo-relative, forward slashes
    sha256: str
    artifact_type: str


@dataclass
class ParseContext:
    repo_root: Path
    repo_id: str
    artifact: Artifact
    tree: object = None  # lxml element tree, set by parsers
    file_index: int = 0
    warnings: list[str] = field(default_factory=list)
    source: bytes | None = field(default=None, repr=False)
    _xpaths: dict = field(default_factory=dict, repr=False)

    def read_bytes(self, path):
        return self.source if self.source is not None else path.read_bytes()

    def read_text(self, path, *, encoding="utf-8", errors="strict"):
        with TextIOWrapper(BytesIO(self.read_bytes(path)), encoding=encoding, errors=errors) as stream:
            return stream.read()

    def xpath(self, element):
        if element not in self._xpaths:
            self._xpaths[element] = self.tree.getpath(element)
        return self._xpaths[element]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def artifact_for(repo_root: Path, path: Path, artifact_type: str, *, digest=None) -> Artifact:
    rel = path.relative_to(repo_root).as_posix()
    return Artifact(
        repo_id=REPO_ID,
        relpath=rel,
        sha256=digest if digest is not None else sha256_file(path),
        artifact_type=artifact_type,
    )


def parse_xml(path: Path, *, source=None):
    """Parse XML with line numbers. Raises on malformed input (caller records)."""
    parser = etree.XMLParser(remove_comments=False, recover=False, resolve_entities=False, no_network=True)
    return etree.parse(str(path), parser) if source is None else etree.parse(
        BytesIO(source), parser, base_url=str(path))


def localname(element) -> str:
    tag = element.tag
    if isinstance(tag, str) and tag.startswith("{"):
        return tag.split("}", 1)[1]
    return tag


def child_text(element, name: str):
    for child in element:
        if localname(child) == name and child.text and child.text.strip():
            return child.text.strip()
    return None

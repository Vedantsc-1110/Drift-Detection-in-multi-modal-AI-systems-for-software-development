"""Pinned original CUAD v1 SQuAD data published by The Atticus Project."""

from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path

import httpx

DATASET = "https://huggingface.co/datasets/theatticusproject/cuad"
REVISION = "a3c393f5d103fd0c516374e4fdff676c8176dcb1"
SOURCE = f"{DATASET}/resolve/{REVISION}/CUAD_v1/CUAD_v1.json"
SHA256 = "ed0b77d85bdf4014d7495800e8e4a70565b48ee6f8a2e5dca9cf8655dbf10eae"
LICENSE = "https://creativecommons.org/licenses/by/4.0/"
PUBLISHER = "The Atticus Project, Inc."


def verify(path):
    with Path(path).open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != SHA256:
            raise ValueError("CUAD file does not match the pinned original CUAD v1 SHA-256")


def download(cache_dir):
    destination = Path(cache_dir) / f"CUAD_v1-{REVISION}.json"
    if destination.is_file():
        verify(destination)
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as temp:
        staged = Path(temp.name)
        try:
            with httpx.stream("GET", SOURCE, follow_redirects=True, timeout=60.0) as response:
                response.raise_for_status()
                for chunk in response.iter_bytes():
                    temp.write(chunk)
            temp.close()
            verify(staged)
            staged.replace(destination)
        finally:
            staged.unlink(missing_ok=True)
    return destination


def load_original(path, *, limit=None):
    """Adapt original nested SQuAD records, preserving title, QA IDs and offsets."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if (not isinstance(payload, dict) or not isinstance(payload.get("version"), str)
            or not isinstance(payload.get("data"), list) or not payload["data"]):
        raise ValueError("expected the original CUAD SQuAD object with version and data")
    if limit is not None and limit < 1:
        raise ValueError("CUAD limit must be positive")
    rows, titles = [], set()
    for record in payload["data"][:limit]:
        if not isinstance(record, dict) or not isinstance(record.get("title"), str):
            raise ValueError("missing CUAD contract title")
        title, paragraphs = record["title"], record.get("paragraphs")
        if not title.strip() or title in titles or not isinstance(paragraphs, list) or not paragraphs:
            raise ValueError(f"invalid or duplicate CUAD contract: {title}")
        titles.add(title)
        contexts, clauses, offset = [], [], 0
        for paragraph in paragraphs:
            if (not isinstance(paragraph, dict) or not isinstance(paragraph.get("context"), str)
                    or not paragraph["context"].strip() or not isinstance(paragraph.get("qas"), list)
                    or not paragraph["qas"]):
                raise ValueError(f"invalid CUAD paragraph: {title}")
            context = paragraph["context"]
            contexts.append(context)
            for qa in paragraph["qas"]:
                qa_id = qa.get("id") if isinstance(qa, dict) else None
                if not isinstance(qa_id, str) or not qa_id.startswith(title + "__"):
                    raise ValueError(f"invalid CUAD question ID: {title}")
                category = qa_id[len(title) + 2:]
                answers = qa.get("answers")
                if not category or not isinstance(answers, list) or qa.get("is_impossible") is not (not answers):
                    raise ValueError(f"invalid CUAD answers: {qa_id}")
                for answer in answers:
                    start = answer.get("answer_start") if isinstance(answer, dict) else None
                    span = answer.get("text") if isinstance(answer, dict) else None
                    if (type(start) is not int or start < 0 or not isinstance(span, str) or not span.strip()
                            or context[start:start + len(span)] != span):
                        raise ValueError(f"CUAD answer offset mismatch: {qa_id}")
                    clauses.append({"category": category, "text": span, "start": offset + start,
                                    "end": offset + start + len(span), "qa_id": qa_id})
            offset += len(context) + 2
        # The published v1 payload contains one context per contract.
        rows.append({"contract_id": title, "title": title, "text": "\n\n".join(contexts),
                     "clauses": clauses, "dataset_version": payload["version"],
                     "source": SOURCE})
    return rows

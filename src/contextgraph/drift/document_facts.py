"""Offline projection of explicit EARS requirements from committed documents."""

from __future__ import annotations

import re
from urllib.parse import quote

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF, RDFS

from ..assertions import CTX, evidence, observe
from ..prob.document_source import read_source
from ..triple_builder import file_uri
from .registry import requirement

DOCUMENT_TYPES = {".docx", ".pdf", ".md", ".txt"}
PREFIXES = {"when": "event-driven", "while": "state-driven", "if": "unwanted", "where": "optional"}
REQUIREMENT_ID = re.compile(r"^\[([A-Za-z0-9][A-Za-z0-9_.-]*)\]\s+")


def _candidate(text):
    clause = re.split(r"\bshall\b", text, maxsplit=1, flags=re.I)[0]
    segments = [part.strip() for part in clause.split(",")]
    if not segments[-1].casefold().startswith("the "):
        return None
    first = segments[0].partition(" ")[0].casefold()
    triggers = {part.split(maxsplit=1)[0].casefold() for part in segments[:-1] if part}
    category = "complex" if len(triggers & PREFIXES.keys()) > 1 else PREFIXES.get(first, "ubiquitous")
    try:
        return requirement(text, category), category
    except ValueError:
        return None


def extract_document(path, relative_path, timestamp, repository, source_hash):
    """Return an evidence graph plus diagnostics. Never contacts a model provider."""
    source = read_source(path)
    if not source.spans:
        raise ValueError("; ".join(source.errors))
    graph = Graph()
    document = CTX["Document/" + quote(relative_path, safe="")]
    source_uri = file_uri(relative_path)

    def record(triples, location, *, span=None):
        witness = evidence(CTX.DocumentExtractor, source_uri, timestamp, 1.0, "deterministic",
                           location, sourceHash=source_hash, sourcePage=span.page if span else None,
                           sourceSection=span.section if span else None)
        witness[CTX.sourceRepository] = URIRef(repository)
        if span:
            witness[CTX.evidenceText] = Literal(span.text)
            witness[CTX.supportType] = Literal("SYNTHETIC" if source.synthetic else "DIRECT")
        for triple in triples:
            graph.add(triple)
            observe(graph, triple, witness)

    record([(document, RDF.type, CTX.Document),
            (document, RDFS.label, Literal(source.title or path.stem)),
            (document, CTX.syntheticDocument, Literal(source.synthetic))], "whole document")
    # Compatibility metadata for the existing Document SHACL shape. The
    # witnesses still own the provenance of individual facts.
    graph.add((document, CTX.confidence, Literal(1.0)))
    graph.add((document, CTX.extractedBy, Literal("document-parser")))
    graph.add((document, CTX.definedIn, source_uri))
    identifiers = set()
    for span in source.spans:
        text = " ".join(span.text.split())
        match = REQUIREMENT_ID.match(text)
        text = text[match.end():] if match else text
        if not (candidate := _candidate(text)):
            continue
        text, category = candidate
        identity = "id-" + match.group(1) if match else span.id
        if identity in identifiers:
            raise ValueError(f"duplicate requirement identifier in {relative_path}: {identity}")
        identifiers.add(identity)
        node = CTX["DocumentRequirement/" + quote(relative_path, safe="") + "/" + identity]
        record([(document, CTX.hasRequirement, node), (node, RDF.type, CTX.Requirement),
                (node, CTX.requirementText, Literal(text)), (node, CTX.earsCategory, Literal(category)),
                (node, CTX.fromDocument, document)], span.location, span=span)
    return graph.serialize(format="turtle"), source.errors

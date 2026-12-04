"""SPARQL 1.1 RDF statement evidence shared by the seven source partitions."""

from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from datetime import datetime, timezone

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import PROV, RDF, XSD

CTX = Namespace("http://context.example.org/")
OBS = CTX.ExtractionObservation
FIELDS = {
    PROV.wasGeneratedBy, PROV.atTime, PROV.generatedAtTime, PROV.hadPrimarySource,
    PROV.wasDerivedFrom, PROV.specializationOf, CTX.confidence, CTX.factType, CTX.sourceLocation,
    CTX.definedIn, CTX.atLine, CTX.sourceColumn, CTX.sourceXPath, CTX.sourcePage,
    CTX.sourceSection, CTX.sourceHash, CTX.extractionMethod, CTX.extractedBy, CTX.supportType, CTX.sourceRepository,
    RDF.value, RDF.subject, RDF.predicate, RDF.object,
    CTX.relationshipLabel,
}
REQUIRED = {PROV.wasGeneratedBy, PROV.atTime, PROV.hadPrimarySource,
            CTX.sourceLocation, CTX.confidence, CTX.factType}
TERMS = RDF.subject, RDF.predicate, RDF.object


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def evidence(extractor, source, timestamp, confidence, fact_type, location, **locators):
    terms = {
        PROV.wasGeneratedBy: URIRef(extractor), PROV.hadPrimarySource: URIRef(source),
        PROV.atTime: Literal(timestamp, datatype=XSD.dateTime), CTX.confidence: Literal(confidence),
        CTX.factType: Literal(fact_type), CTX.sourceLocation: Literal(location),
    }
    terms.update({CTX[name]: Literal(value) for name, value in locators.items() if value is not None and value != ""})
    return terms


def is_payload(triple):
    _, predicate, value = triple
    return predicate not in FIELDS and (
        predicate != RDF.type or value not in {RDF.Statement, OBS, CTX.ProbabilisticClaim, CTX.BridgeCandidate}
    )


def _identity_fields(metadata):
    return [(str(pred), value.n3()) for pred, value in sorted(metadata.items()) if pred != PROV.atTime]


class PreparedEvidence(dict):
    """An already assembled witness reused across deterministic statements."""

    def __init__(self, metadata):
        super().__init__(metadata)
        self.identity_json = json.dumps(_identity_fields(self), ensure_ascii=False)


def observe(graph, statement, metadata, *, discriminator="", materialized=True):
    """Add one stable observation; RDF reification alone does not assert the edge."""
    parts = [term.n3() for term in statement]
    if isinstance(metadata, PreparedEvidence):
        terms = json.dumps(parts, ensure_ascii=False)
        marker = json.dumps(str(discriminator), ensure_ascii=False) if discriminator != "" else '""'
        flag = "true" if materialized else "false"
        key = f"[{terms}, {metadata.identity_json}, {marker}, {flag}]"
    else:
        key = json.dumps([parts, _identity_fields(metadata), str(discriminator), materialized], ensure_ascii=False)
    node = CTX["Assertion/" + hashlib.sha256(key.encode()).hexdigest()]
    # Same source witness can be reloaded without minting an extra occurrence.
    if (node, RDF.type, RDF.Statement) in graph:
        return node
    graph.add((node, RDF.type, RDF.Statement))
    graph.add((node, RDF.type, OBS if materialized else CTX.BridgeCandidate))
    for predicate, value in zip(TERMS, statement):
        graph.add((node, predicate, value))
    for predicate, value in metadata.items():
        graph.add((node, predicate, value))
        if predicate == PROV.atTime:
            graph.add((node, PROV.generatedAtTime, value))
    return node


class AssertionCapture:
    """Capture payload additions for the in-memory and disk-backed writers."""

    _capture = None

    def capture(self, triple):
        if self._capture is not None and is_payload(triple):
            self._capture.setdefault(triple, None)

    @contextmanager
    def witness(self, metadata, *, discriminator=""):
        previous, captured = self._capture, {}
        self._capture = captured
        try:
            yield captured
        finally:
            self._capture = previous
        for triple in captured:
            observe(self, triple, metadata, discriminator=discriminator)


class AssertionGraph(AssertionCapture, Graph):
    """Capture individual additions during one extractor or model observation."""

    def add(self, triple):
        self.capture(triple)
        return super().add(triple)


def statement_of(graph, node):
    return tuple(graph.value(node, prop) for prop in TERMS)


def covered_statements(graph):
    return {statement_of(graph, node) for node in graph.subjects(RDF.type, OBS)
            if (node, RDF.type, RDF.Statement) in graph}


def finish_source(graph, *, locators=None, owners=None):
    """Record remaining single-source parser outputs with their source blocks.

    Called only by native writers. Historical input is never completed using
    this helper. Cross-source model projections need explicit witnesses.
    """
    locators, owners = locators or {}, owners or {}
    covered = covered_statements(graph)
    records = set(graph.subjects(RDF.type, RDF.Statement)) | set(graph.subjects(RDF.type, CTX.ProbabilisticClaim))
    for triple in list(graph):
        s, _, _ = triple
        if s in records or triple in covered or not is_payload(triple):
            continue
        holder = owners.get(triple, s)
        info = {pred: graph.value(holder, pred) for pred in REQUIRED - {PROV.atTime, CTX.sourceLocation}}
        stamp = graph.value(holder, PROV.generatedAtTime)
        if stamp is None or any(value is None for value in info.values()):
            continue
        info[PROV.atTime] = stamp
        info[CTX.sourceLocation] = Literal(locators.get(holder, "whole source document"))
        for prop in (CTX.charStart, CTX.charEnd, CTX.sourcePage, CTX.sourceSection, CTX.extractedBy, CTX.supportType):
            value = graph.value(holder, prop)
            if value is not None:
                info[prop] = value
        if (info.get(CTX.supportType) == Literal("DIRECT")
                and info[PROV.wasGeneratedBy] in {CTX.CuadExtractor, CTX.EdgarExtractor, CTX.DocumentExtractor}):
            info[CTX.factType] = Literal("deterministic")
        observe(graph, triple, info)

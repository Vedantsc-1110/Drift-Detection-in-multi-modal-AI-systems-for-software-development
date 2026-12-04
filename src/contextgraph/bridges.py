"""Discover evidence-backed cross-partition edges and retain lexical candidates."""

from __future__ import annotations

import re
from collections import defaultdict
import json
from pathlib import Path

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import PROV, RDF, RDFS

from .assertions import CTX, OBS, evidence, observe, statement_of, utc_now

BRIDGES_GRAPH = "urn:bridges"
EXTRACTOR = CTX.BridgesExtractor
BRIDGE_TYPES = {
    "invokesService": (CTX.Task, (CTX.Service,)),
    "constrains": (CTX.Policy, (CTX.Service,)),
    "mentionsEntity": ((CTX.Contract, CTX.Clause), (CTX.Entity,)),
    "referencesModule": (CTX.Filing, (CTX.Module, CTX.BuildModule)),
    "relatedTo": (CTX.Document, (CTX.Document,)),
}
BRIDGE_PREDICATES = {name: CTX[name] for name in BRIDGE_TYPES}
ADDITIONAL_TYPES = {
    "mentionsProcess": ((CTX.Filing, CTX.Section), (CTX.Service,)),
    "mentionsService": (CTX.Document, (CTX.Service,)),
    "referencesArtifact": ((CTX.Step, CTX.Document), (CTX.JavaClass, CTX.Template, CTX.PythonFunction, CTX.Workflow)),
}
_GENERIC = {"document", "requirements", "architecture", "technical", "enterprise", "process", "policy", "project"}


def _labels(graph, cls):
    return {node: str(label) for node in graph.subjects(RDF.type, cls)
            if (label := graph.value(node, RDFS.label))}


def _named(label, text):
    return len(label) >= 4 and bool(re.search(r"(?<!\w)" + re.escape(label) + r"(?!\w)", text, re.I))


def _typed(graph, node, kinds):
    return any((node, RDF.type, kind) in graph for kind in (kinds if isinstance(kinds, tuple) else (kinds,)))


def _scope(graph, filing, sections):
    """Use explicit ownership, a scoped section IRI, or a unique shared source."""
    owned = set(graph.objects(filing, CTX.hasSection))
    prefix = str(CTX["Section/" + str(filing).rsplit("/", 1)[-1] + "/"])
    source = graph.value(filing, PROV.hadPrimarySource)
    owners = set(graph.subjects(PROV.hadPrimarySource, source)) if source is not None else set()
    uniquely_owned = {node for node in owners if (node, RDF.type, CTX.Filing) in graph} == {filing}
    return [heading for section, heading in sections.items()
            if section in owned or str(section).startswith(prefix) or (uniquely_owned and section in owners)]


def discover_bridges(graph: Graph) -> list:
    """Return verified triples with exact witnesses, plus unasserted lexical candidates."""
    matches = {}
    records = defaultdict(list)
    bridge_predicates = {CTX[p] for p in BRIDGE_TYPES | ADDITIONAL_TYPES}
    for record in graph.subjects(RDF.type, OBS):
        if graph.value(record, RDF.predicate) in bridge_predicates:
            records[statement_of(graph, record)].append(record)

    def add(s, p, o, via, record=None):
        key = s, p, o, record
        matches[key] = {"s": s, "p": p, "o": o, "via": via,
                        "status": "verified" if record is not None else "candidate",
                        "record": record,
                        "source": graph.value(record, PROV.hadPrimarySource) if record else None,
                        "location": graph.value(record, CTX.sourceLocation) if record else None,
                        "time": graph.value(record, PROV.atTime) if record else None,
                        "provenance": {prop: value for prop in (
                            CTX.confidence, CTX.factType, CTX.sourcePage, CTX.sourceSection, CTX.atLine,
                            CTX.sourceXPath, CTX.sourceRepository, CTX.supportType, CTX.sourceHash,
                            CTX.charStart, CTX.charEnd, CTX.offsetCoordinates, CTX.modelId,
                            CTX.originalConfidence, CTX.extractionMethod, CTX.evidenceText,
                        ) if record and (value := graph.value(record, prop)) is not None}}
        if record is not None:
            matches.pop((s, p, o, None), None)

    for name, (source_type, target_types) in (BRIDGE_TYPES | ADDITIONAL_TYPES).items():
        for s, p, o in graph.triples((None, CTX[name], None)):
            if s == o or not _typed(graph, s, source_type) or not _typed(graph, o, target_types):
                continue
            for record in records[s, p, o]:
                if _qualified_witness(graph, record):
                    add(s, name, o, "explicit-source-assertion", record)

    # GitHub Actions local paths can identify an artifact only when the same
    # repository-relative path maps to exactly one typed resource.
    paths = defaultdict(set)
    for kind in ADDITIONAL_TYPES["referencesArtifact"][1]:
        for artifact in graph.subjects(RDF.type, kind):
            for witness in graph.subjects(RDF.subject, artifact):
                if (witness, RDF.type, OBS) not in graph:
                    continue
                if repo := graph.value(witness, CTX.sourceRepository):
                    if location := graph.value(witness, PROV.hadPrimarySource):
                        paths[repo, str(location)].add(artifact)
    action_witnesses = defaultdict(set)
    for record in graph.subjects(RDF.predicate, CTX.usesAction):
        if (record, RDF.type, OBS) in graph:
            action_witnesses[statement_of(graph, record)].add(record)
    for step, _, path in graph.triples((None, CTX.usesAction, None)):
        if (step, RDF.type, CTX.Step) not in graph or not re.fullmatch(r"\./[\w./-]+", str(path)):
            continue
        if ".." in str(path).split("/"):
            continue
        for record in action_witnesses[step, CTX.usesAction, path]:
            repo = graph.value(record, CTX.sourceRepository)
            targets = paths[repo, "file:///" + str(path)[2:]]
            if len(targets) == 1 and _qualified_witness(graph, record):
                add(step, "referencesArtifact", next(iter(targets)), "exact-local-action-path", record)

    services, entities = _labels(graph, CTX.Service), _labels(graph, CTX.Entity)
    clauses, sections = _labels(graph, CTX.Clause), _labels(graph, CTX.Section)
    rows = [
        ("invokesService", _labels(graph, CTX.Task), services, "task-label-names-service"),
        ("constrains", _labels(graph, CTX.Policy), services, "policy-label-names-service"),
        ("mentionsEntity", {c: " ".join([label, *[clauses.get(n, "") for n in graph.objects(c, CTX.hasClause)]])
                            for c, label in _labels(graph, CTX.Contract).items()}, entities, "contract-text-names-entity"),
        ("referencesModule", {f: " ".join([label, *_scope(graph, f, sections)])
                              for f, label in _labels(graph, CTX.Filing).items()},
         _labels(graph, CTX.Module) | _labels(graph, CTX.BuildModule), "filing-text-names-module"),
    ]
    for name, sources, targets, why in rows:
        for source, text in sources.items():
            for target, label in targets.items():
                if _named(label, text):
                    add(source, name, target, why)

    documents = sorted(_labels(graph, CTX.Document).items())
    for i, (source, label) in enumerate(documents):
        words = set(re.findall(r"\b\w{6,}\b", label.lower())) - _GENERIC
        for target, other_label in documents[i + 1:]:
            shared = sorted(words.intersection(re.findall(r"\b\w{6,}\b", other_label.lower())))
            if shared:
                add(source, "relatedTo", target, "shared-label-word:" + shared[0])

    verified = {(b["s"], b["p"], b["o"]) for b in matches.values() if b["status"] == "verified"}
    return sorted((b for b in matches.values() if b["status"] == "verified"
                   or (b["s"], b["p"], b["o"]) not in verified),
                  key=lambda b: (b["p"], str(b["s"]), str(b["o"]), str(b["record"])))


def _qualified_witness(graph, record):
    from .assertions import REQUIRED
    from .contract_validate import assertion_metadata_errors

    if any(len(set(graph.objects(record, pred))) != 1 for pred in REQUIRED):
        return False
    if assertion_metadata_errors(graph, record):
        return False
    support = str(graph.value(record, CTX.supportType) or "")
    if support in {"INDIRECT", "SYNTHETIC", "UNRESOLVED"}:
        return False
    if str(graph.value(record, CTX.factType)) == "deterministic":
        return True
    # Document direct mentions have a verified quotation and a concrete locator.
    return (support == "DIRECT"
            and bool(graph.value(record, CTX.evidenceText))
            and str(graph.value(record, CTX.sourceLocation)) != "model input summary")


def bridges_graph(bridges: list, source_graph: str = "urn:union", *, legacy_candidates=False) -> Graph:
    """Write reified candidates and materialize only verified edges by default."""
    graph = Graph()
    graph.bind("ctx", CTX)
    now = utc_now()
    for bridge in bridges:
        statement = bridge["s"], CTX[bridge["p"]], bridge["o"]
        verified = bridge.get("status") == "verified"
        if verified or legacy_candidates:
            graph.add(statement)
        timestamp = str(bridge.get("time") or now)
        metadata = evidence(EXTRACTOR, bridge.get("source") or URIRef(source_graph), timestamp,
                            1.0 if verified else 0.35, "deterministic" if verified else "probabilistic",
                            str(bridge.get("location") or bridge["via"]))
        metadata.update(bridge.get("provenance", {}))
        record = observe(graph, statement, metadata, discriminator=bridge.get("record") or bridge["via"],
                         materialized=verified)
        graph.add((record, RDF.type, PROV.Entity))
        graph.add((record, CTX.bridgeStatus, Literal("verified" if verified else "candidate")))
        if bridge.get("record"):
            graph.add((record, PROV.wasDerivedFrom, bridge["record"]))
    return graph


def reviewed_evidence(path, graph):
    """Import typed human-reviewed mappings with a checked source-line quotation."""
    path = Path(path)
    reviews = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(reviews, list):
        raise ValueError("reviewed bridge manifest must contain a JSON array")
    result = Graph()
    for i, row in enumerate(reviews, 1):
        try:
            name = row["predicate"]
            source_type, targets = (BRIDGE_TYPES | ADDITIONAL_TYPES)[name]
            subject, target = URIRef(row["subject"]), URIRef(row["object"])
            if subject == target or not _typed(graph, subject, source_type) or not _typed(graph, target, targets):
                raise ValueError("endpoints must be distinct resources of the expected types")
            source = (path.parent / row["source"]).resolve()
            line = row["line"]
            quotation = row["quote"].strip()
            reviewer = row["reviewed_by"].strip()
            lines = source.read_text(encoding="utf-8").splitlines()
            if type(line) is not int or not 1 <= line <= len(lines) or not quotation or quotation not in lines[line - 1]:
                raise ValueError("quotation does not match the requested source line")
            if not reviewer:
                raise ValueError("reviewed_by is required")
            triple = subject, CTX[name], target
            result.add(triple)
            metadata = evidence(CTX.BridgeReview, source.as_uri(), utc_now(), 1.0, "deterministic",
                                f"line {line}", atLine=line, evidenceText=quotation, reviewedBy=reviewer)
            observation = observe(result, triple, metadata, discriminator=path.resolve().as_uri())
            result.add((observation, PROV.wasDerivedFrom, URIRef(path.resolve().as_uri())))
        except (AttributeError, KeyError, OSError, TypeError, ValueError) as exc:
            raise ValueError(f"reviewed bridge row {i}: {exc}") from exc
    return result


def insert_bridges(store, bridges: list, source_graph: str = "urn:union", *, legacy_candidates=False) -> int:
    return store.load_graph(bridges_graph(bridges, source_graph, legacy_candidates=legacy_candidates), BRIDGES_GRAPH)

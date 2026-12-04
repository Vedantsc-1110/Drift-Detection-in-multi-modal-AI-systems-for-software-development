"""Extract CUAD annotations, candidate provisions and named entities into RDF."""

from __future__ import annotations

import json
import re
from collections import Counter
from hashlib import sha256
from pathlib import Path
from urllib.parse import quote

from rdflib import Literal, URIRef
from rdflib.namespace import RDF, RDFS

from ..assertions import AssertionGraph, finish_source

from . import ner
from .corroboration import CTX, EvidenceIndex, corroborate
from .cuad_source import DATASET, LICENSE, PUBLISHER, REVISION, SHA256
from .document_source import Span
from .grounding import classify_claim, extract_spans
from .inference import (claim_predicate, claim_witnesses, display_model, extraction_time,
                        project_descriptive_claim, stamp, stamp_projection, verify_support, write_claim_records)

GRAPH = "urn:cuad"
ANNOTATOR = "cuad-annotator"
RULE = "cuad-clause-pattern"
_MODAL = re.compile(r"\b(?:shall|must|agrees? to|is required to|are required to)\b", re.I)
_PROVISIONS = {
    "Indemnification": re.compile(r"\b(?:indemnif\w+|hold\w* harmless)\b", re.I),
    "Termination": re.compile(r"\bterminat\w*\s+(?:(?:this|the)\s+(?:agreement|contract)"
                              r"|for cause|for material breach|upon (?:material )?breach)\b", re.I),
    "Liability": re.compile(r"\b(?:limit\w* (?:of |on )?liability|liability (?:shall|will) not exceed"
                            r"|(?:liable|liability) for (?:any )?(?:indirect|consequential|incidental))\b", re.I),
}
_BOUNDARY = re.compile(r"\n\s*\n|(?<=[.!?])\s+(?=[A-Z])")


def _slug(text: str) -> str:
    return quote(str(text), safe="-_.")


def load_rows(path) -> list:
    """Load + validate fixture CUAD rows (span offsets verified)."""
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError("CUAD fixture must be a JSON array of rows")
    for row in rows:
        for field in ("contract_id", "title", "text"):
            if not isinstance(row.get(field), str) or not row[field].strip():
                raise ValueError("row missing %r" % field)
        for clause in row.get("clauses", []):
            span = clause.get("text", "")
            start, end = clause.get("start"), clause.get("end")
            if not span or row["text"][start:end] != span:
                raise ValueError("clause span mismatch in %s: %r" % (row.get("contract_id"), clause.get("category")))
    return rows


def _candidate_provisions(text):
    start = 0
    boundaries = [(match.start(), match.end()) for match in _BOUNDARY.finditer(text)]
    for end, following in [*boundaries, (len(text), len(text))]:
        raw = text[start:end]
        span = raw.strip()
        offset = start + len(raw) - len(raw.lstrip())
        start = following
        if not 30 <= len(span) <= 1600 or len(span.split()) < 7:
            continue
        categories = [category for category, pattern in _PROVISIONS.items() if pattern.search(span)]
        if _MODAL.search(span) and not re.search(r"\b(?:shall|must)\s+mean\b", span, re.I):
            categories.append("Obligation")
        for category in categories:
            yield {"category": category, "text": span, "start": offset, "end": offset + len(span), "rule": True}


def extract_contract(row: dict, router=None, deterministic=None, generated_at: str = "", *, semantic=True) -> dict:
    """Extract one contract row to contract triples. Router is mockable."""
    source = row.get("source") or "file:///cuad/" + _slug(row["contract_id"])
    native = "dataset_version" in row
    text = row["text"]
    entities = list(ner.extract_located_entities(text))
    annotations = row.get("clauses", [])
    clauses = list(annotations)
    if native:
        clauses.extend(_candidate_provisions(text))
    scored, response = [], {"errors": [], "model": ""}
    if semantic:
        index = deterministic if isinstance(deterministic, EvidenceIndex) else EvidenceIndex(deterministic)
        span = Span("contract", text, None, "contract text", 1, "normalized CUAD contract text")
        raw, response = extract_spans(row["contract_id"], row["title"], [span], index, router,
                                      source_hash=sha256(text.encode()).hexdigest(),
                                      task="Extract contractual obligations, constraints, parties, governing law "
                                           "and exact mentions of known enterprise entities.")
        anchors = (row["contract_id"], row["title"], str(CTX["Contract/" + _slug(row["contract_id"])]))
        for claim, matches, _ in raw:
            predicate = claim["predicate"].removeprefix("ctx:").removeprefix(str(CTX))
            annotated_anchors = {item["category"] for item in annotations
                                 if item["category"].casefold() == claim["subject"].casefold()
                                 and any(item["start"] <= span.offset + start <= span.offset + end <= item["end"]
                                         for span, _, _, start, end in matches)}
            claim["source_support"] = classify_claim(claim, predicate, matches, anchors=(*anchors, *annotated_anchors),
                                                     source_mentions=("mentionsEntity",))
        raw.sort(key=lambda item: item[0]["source_support"] != "DIRECT")
        scored = corroborate([claim for claim, _, _ in raw], index)
    generated_at = extraction_time(generated_at)

    graph = AssertionGraph()
    graph.bind("ctx", CTX)
    contract = CTX["Contract/" + _slug(row["contract_id"])]
    graph.add((contract, RDF.type, CTX.Contract))
    graph.add((contract, RDFS.label, Literal(row["title"])))
    stamp(graph, contract, "DIRECT", 1.0, ANNOTATOR, generated_at, source, extractor=CTX.CuadExtractor)
    if native:
        for predicate, value in (
            (CTX.sourceIdentifier, Literal(row["contract_id"])), (CTX.sourceText, Literal(text)),
            (CTX.datasetVersion, Literal(row["dataset_version"])), (CTX.sourceRevision, Literal(REVISION)),
            (CTX.sourceHash, Literal(SHA256)), (CTX.sourcePublisher, Literal(PUBLISHER)),
            (CTX.sourceDataset, URIRef(DATASET)), (CTX.sourceLicense, URIRef(LICENSE)),
        ):
            graph.add((contract, predicate, value))

    clause_nodes = {}
    owners, locators = {}, {}
    counts = Counter(clause["category"] for clause in clauses)
    for clause in clauses:
        node = CTX["Clause/" + _slug(row["contract_id"]) + "/" + _slug(clause["category"])]
        if counts[clause["category"]] > 1 or native:
            node = URIRef(f"{node}/{clause['start']}-{clause['end']}")
        graph.add((node, RDF.type, CTX.Clause))
        graph.add((node, RDFS.label, Literal(clause["text"])))
        graph.add((node, CTX.clauseType, Literal(clause["category"])))
        if clause["category"] == "Governing Law":
            graph.add((contract, CTX.governingLaw, Literal(clause["text"])))
            owners[contract, CTX.governingLaw, Literal(clause["text"])] = node
        graph.add((contract, CTX.hasClause, node))
        owners[contract, CTX.hasClause, node] = node
        locators[node] = f"characters {clause['start']}–{clause['end']}"
        rule = clause.get("rule", False)
        stamp(graph, node, "INDIRECT" if rule else "DIRECT", 0.65 if rule else 1.0,
              RULE if rule else ANNOTATOR, generated_at, source, extractor=CTX.CuadExtractor)
        graph.add((node, CTX.charStart, Literal(clause["start"])))
        graph.add((node, CTX.charEnd, Literal(clause["end"])))
        if clause.get("qa_id"):
            graph.add((node, CTX.sourceIdentifier, Literal(clause["qa_id"])))
        clause_nodes.setdefault(clause["category"].strip().lower(), node)
        clause_nodes[clause["text"].strip().lower()] = node

    annotated_parties = [clause["text"] for clause in annotations if clause["category"] == "Parties"]
    for party in [*row.get("parties", []), *annotated_parties]:
        node = CTX["Party/" + _slug(party)]
        graph.add((node, RDF.type, CTX.Party))
        graph.add((node, RDFS.label, Literal(party)))
        graph.add((contract, CTX.hasParty, node))
        owners[contract, CTX.hasParty, node] = node
        for item in annotations:
            if item["category"] == "Parties" and item["text"] == party:
                locators[node] = f"characters {item['start']}–{item['end']}"
                break
        stamp(graph, node, "DIRECT", 1.0, ANNOTATOR, generated_at, source, extractor=CTX.CuadExtractor)
    if native:
        ner.write_mentions(graph, contract, entities, generated_at, source)

    skipped = []
    for claim in scored:
        claim["projected"] = False
        if not verify_support(claim, claim["source_support"]):
            skipped.append(claim)
            continue
        with claim_witnesses(graph, claim, generated_at, source):
            predicate = claim_predicate(claim)
            if predicate == "mentionsEntity":
                subject_key = claim["subject"].strip().lower()
                holder = clause_nodes.get(subject_key) or index.resolve(claim["subject"], CTX.Contract) or contract
                entity = index.resolve(claim["object"], CTX.Entity)
                if entity is not None:
                    graph.add((holder, CTX.mentionsEntity, entity))
                    claim["projected"] = True
            elif predicate == "governingLaw":
                graph.add((contract, CTX.governingLaw, Literal(claim["object"])))
                claim["projected"] = True
            elif predicate == "hasParty":
                party = CTX["Party/" + _slug(claim["object"])]
                graph.add((party, RDF.type, CTX.Party))
                graph.add((party, RDFS.label, Literal(claim["object"])))
                stamp_projection(graph, party, claim, generated_at, source)
                graph.add((contract, CTX.hasParty, party))
                claim["projected"] = True
            else:
                claim["projected"] = project_descriptive_claim(graph, contract, predicate, claim, generated_at, source)
        if not claim["projected"]:
            skipped.append(claim)
    finish_source(graph, owners=owners, locators=locators)
    for witness in graph.subjects(RDF.type, RDF.Statement):
        graph.add((witness, CTX.sourceHash, Literal(sha256(text.encode()).hexdigest())))
    write_claim_records(graph, scored, generated_at, source)
    return {**response, "graph": graph, "scored": scored, "skipped": skipped,
            "extracted_by": display_model(response["model"]), "model": response["model"], "entities": entities}

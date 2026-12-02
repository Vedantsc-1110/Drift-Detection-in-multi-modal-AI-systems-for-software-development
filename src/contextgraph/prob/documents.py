"""Ground enterprise document claims in located DOCX and PDF text."""

from __future__ import annotations

import re
from functools import partial
from pathlib import Path
from urllib.parse import quote

from rdflib import Graph, Literal
from rdflib.namespace import RDF, RDFS

from ..assertions import AssertionGraph, finish_source

from . import chunker, ner
from .corroboration import CTX, EvidenceIndex, corroborate
from .document_source import read_source
from .inference import (claim_predicate, claim_witnesses, display_model, extraction_time, stamp,
                        stamp_projection, write_claim_records)
from .json_validator import validate_response
from .prompts import DOCUMENT_SYSTEM, build_document_prompt
from .router import Router, extract_response
from .ttl_output import merge_graphs

GRAPH = "urn:document_semantic"
POLICY_PREDICATES = {"policy", "hasPolicy", "policyRule", "requiresApproval", "threshold"}
RULE_PREDICATES = {"businessRule", "hasRule", "procedure", "operationalStep"}
MENTIONS = {
    "mentionsOrganization": CTX.Organization, "mentionsPerson": CTX.Person, "mentionsRole": CTX.Role,
    "mentionsService": CTX.Service, "mentionsSystem": CTX.System, "mentionsEntity": CTX.Entity,
    "referencesAPI": CTX.APIReference,
}
STATEMENTS = {
    "hasRequirement": CTX.TechnicalRequirement, "hasConstraint": CTX.Constraint,
    "hasAssumption": CTX.Assumption, "recordsDecision": CTX.DesignDecision,
    "hasComplianceRequirement": CTX.ComplianceRequirement,
    **dict.fromkeys(POLICY_PREDICATES, CTX.Policy), **dict.fromkeys(RULE_PREDICATES, CTX.BusinessRule),
}
_CUES = {
    "hasRequirement": r"\b(?:must|shall|required|requires?)\b",
    "hasConstraint": r"\b(?:must|shall|limit(?:ed)?|constraint|at most|at least)\b",
    "hasAssumption": r"\b(?:assumptions?|assumes?|assumed|assume)\b",
    "recordsDecision": r"\b(?:decision|decided|approved|adopted|selected|agreed)\b",
    "hasComplianceRequirement": r"\b(?:must|shall|required|retention|compliance|retain)\b",
}
_OPEN = re.compile(
    r"\b(?:TBD|unverified|unknown|pending confirmation|not yet decided|remains unresolved"
    r"|hypothetical(?:ly)?|proposed|proposes?|evaluat\w+ whether|confirm whether|unconfirmed)\b",
    re.I,
)
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")
_VALIDATOR = partial(validate_response, document=True)


def _slug(text):
    return quote(str(text), safe="-_.")


def read_document(path):
    """Compatibility text reader. The pipeline uses read_source for locators."""
    return "\n".join(span.text for span in read_source(path).spans)


def read_docx(path):
    return read_document(path)


def read_pdf(path):
    return read_document(path)


def _words(text):
    return " ".join(text.split())


def _present(text, value):
    return bool(re.search(r"(?<!\w)" + re.escape(_words(value)) + r"(?!\w)", _words(text), re.I))


def _evidence(claim, batch):
    """Verify quoted text exclusively against supplied spans."""
    ids = set(claim["span_ids"])
    found = {}
    breaks = {span.id: list(_SENTENCE_BREAK.finditer(span.text)) for span in batch}
    for quote_text in claim["evidence"]:
        words = quote_text.split()
        if not words:
            continue
        pattern = re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, words)) + r"(?!\w)")
        for span in batch:
            if ids and span.id not in ids:
                continue
            for match in pattern.finditer(span.text):
                key = (span.id, match.start(), match.end())
                start = max((br.end() for br in breaks[span.id] if br.end() <= match.start()), default=0)
                end = next((br.start() for br in breaks[span.id] if br.start() >= match.end()), len(span.text))
                found[key] = (span, match.group(), span.text[start:end])
    return list(found.values())


def _support(claim, predicate, matches, anchors, batch):
    matches = [(span, quote_text, context) for span, quote_text, context in matches
               if "[ofbiz-reference-out-of-scope]" not in span.text.casefold()]
    if not matches:
        return "UNRESOLVED"
    if predicate not in MENTIONS and predicate not in STATEMENTS and predicate != "dependsOn":
        return "UNRESOLVED"
    subject, target = claim["subject"], claim["object"]
    anchored = subject.casefold().strip() in anchors
    if predicate not in MENTIONS:
        matches = [(span, quote_text, context) for span, quote_text, context in matches
                   if not _OPEN.search(context) and not _OPEN.search(span.section or "")]
    direct, grounded, synthetic = False, False, False
    for span, quote_text, context in matches:
        text = _words(quote_text)
        subject_in_quote = _present(text, subject)
        target_in_quote = _present(text, target)
        if predicate == "dependsOn":
            pair = subject_in_quote and target_in_quote
            clause = re.escape(_words(subject)) + r"\s+(?:depends on|requires)\s+" + re.escape(_words(target))
            negated = re.search(r"\b(?:not|never|without)\b", context, re.I)
            direct |= pair and not negated and bool(re.search(r"(?<!\w)" + clause + r"(?!\w)", text, re.I))
            related = re.search(r"\b(?:depends on|requires|routes?|sends?|invokes?|calls?|reads? from|backed by)\b", text, re.I)
            grounded |= pair and bool(related) and not negated
        else:
            pair = (anchored or subject_in_quote) and target_in_quote
            grounded |= pair
            if predicate in MENTIONS:
                direct |= anchored and target_in_quote
            else:
                cue = _CUES.get(predicate, r"\b(?:must|shall|requires?|procedure|policy)\b")
                direct |= pair and bool(re.search(cue, f"{text} {span.section or ''}", re.I))
        synthetic |= pair and "[synthetic]" in span.text.casefold()

    # Historical approval-list claims can cite separate exact role phrases.
    # The whole list must occur in the same local section before it is retained.
    if predicate == "requiresApproval" and anchored and not grounded:
        roles = [role.strip() for role in re.split(r",\s*|\band\b", target) if role.strip()]
        contexts = [" ".join(other.text for other in batch if other.page == span.page
                             and other.section == span.section and abs(other.paragraph - span.paragraph) <= 1)
                    for span, _, _ in matches]
        grounded = bool(roles) and any(all(_present(text, role) for role in roles) for text in contexts)

    if grounded and synthetic:
        return "SYNTHETIC"
    if direct:
        return "DIRECT"
    return "INDIRECT" if grounded else "UNRESOLVED"


def _collect_claims(doc_id, title, document, source, router):
    claims, errors, models = [], [], []
    entity_count = batch_count = 0
    synthetic_document = source.synthetic
    anchors = {value.casefold() for value in (doc_id, title, str(document),
               re.sub(r"-(?:docx|pdf|md)$", "", doc_id, flags=re.I))}
    for batch in chunker.located_batches(source.spans):
        batch_count += 1
        entities = [{**entity, "span_id": span.id} for span in batch for entity in ner.extract_entities(span.text)]
        entity_count += len(entities)
        prompt = build_document_prompt(doc_id, title, batch, entities)
        response = extract_response(router, DOCUMENT_SYSTEM, prompt, validator=_VALIDATOR)
        errors.extend(f"batch {batch_count}: {error}" for error in response["errors"])
        if response["model"] and response["model"] not in models:
            models.append(response["model"])
        for claim in response["claims"]:
            matches = _evidence(claim, batch)
            pred = claim["predicate"].removeprefix("ctx:").removeprefix(str(CTX))
            status = _support(claim, pred, matches, anchors, batch)
            claims.append({
                **claim, **{key: response[key] for key in ("model", "provider", "model_id")},
                "document_support": status, "document_name": title, "document_id": doc_id,
                "document_uri": str(document), "synthetic_document": synthetic_document,
                "document_evidence": [
                    {"text": text, "span_id": span.id, "page": span.page,
                     "section": span.section, "paragraph": span.paragraph, "location": span.location}
                    for span, text, _ in matches
                ],
            })
    return claims, errors, models, batch_count, entity_count


def _document_resource(graph, claim, value, kind, generated_at, source):
    resource = CTX[f"DocumentResource/{_slug(claim['document_id'])}/{_slug(value)}"]
    graph.add((resource, RDF.type, kind))
    graph.add((resource, RDFS.label, Literal(value)))
    stamp_projection(graph, resource, claim, generated_at, source)
    return resource


def _project(graph, document, claim, index, generated_at, source):
    pred = claim_predicate(claim)
    target = claim["object"]
    if pred == "dependsOn":
        subject = index.resolve(claim["subject"]) or _document_resource(
            graph, claim, claim["subject"], CTX.EnterpriseReference, generated_at, source)
        resource = index.resolve(target) or _document_resource(
            graph, claim, target, CTX.EnterpriseReference, generated_at, source)
        graph.add((subject, CTX.dependsOn, resource))
        return True
    if pred in MENTIONS:
        kind = MENTIONS[pred]
        resource = index.resolve(target, kind) or _document_resource(graph, claim, target, kind, generated_at, source)
    elif pred in STATEMENTS:
        kind = STATEMENTS[pred]
        resource = CTX[f"{kind.removeprefix(str(CTX))}/{_slug(claim['document_id'])}/{_slug(target)}"]
        graph.add((resource, RDF.type, kind))
        graph.add((resource, RDFS.label, Literal(target)))
        stamp_projection(graph, resource, claim, generated_at, source)
    else:
        return False
    graph.add((document, CTX[pred], resource))
    return True


def process_document(doc_id, path, router=None, deterministic=None, generated_at="", *, title=None):
    path = Path(path)
    source = read_source(path)
    title = title or source.title or next((span.text.splitlines()[0][:120] for span in source.spans), doc_id)
    graph = AssertionGraph()
    graph.bind("ctx", CTX)
    document = CTX["Document/" + _slug(doc_id)]
    uri = path.resolve().as_uri()
    generated_at = extraction_time(generated_at)
    if source.spans:
        graph.add((document, RDF.type, CTX.Document))
        graph.add((document, RDFS.label, Literal(title)))
        graph.add((document, CTX.syntheticDocument, Literal(source.synthetic)))
        stamp(graph, document, "DIRECT", 1.0, "document-parser", generated_at, uri, extractor=CTX.DocumentExtractor)
    claims, errors, models, batches, entities = _collect_claims(
        doc_id, title, document, source, router if router is not None else Router.from_env())
    index = deterministic if isinstance(deterministic, EvidenceIndex) else EvidenceIndex(deterministic)
    rank = {"DIRECT": 0, "SYNTHETIC": 1, "INDIRECT": 2, "UNRESOLVED": 3}
    # Prefer a verified occurrence when the model repeats a claim in a
    # different batch. The scorer retains the original model observations.
    scored = corroborate(sorted(claims, key=lambda c: rank[c["document_support"]]), index)
    skipped = []
    for claim in scored:
        status = claim["document_support"]
        if claim["corroboration_status"] == "conflicting":
            status = "UNRESOLVED"
        claim["supportType"] = status
        if status != "DIRECT":
            claim["confidence"] = claim["adjusted_confidence"] = claim["original_confidence"]
            claim["confidence_rule"] = "unchanged"
        with claim_witnesses(graph, claim, generated_at, uri):
            projected = status != "UNRESOLVED" and _project(graph, document, claim, index, generated_at, uri)
        if not projected:
            skipped.append(claim)
    finish_source(graph)
    write_claim_records(graph, scored, generated_at, uri)
    model = models[0] if len(models) == 1 else ""
    return {"graph": graph, "scored": scored, "skipped": skipped, "errors": [*source.errors, *errors],
            "extracted_by": display_model(model), "model": model, "models": models,
            "chunks": batches, "entities": entities}


def process_corpus(paths, router=None, doc_ids=None, deterministic=None, generated_at="", *, titles=None):
    router = router if router is not None else Router.from_env()
    paths = [Path(path) for path in paths]
    ids = list(doc_ids) if doc_ids is not None else [path.stem for path in paths]
    if len(ids) != len(paths) or len(set(ids)) != len(ids):
        raise ValueError("document paths require distinct matching document IDs")
    index = deterministic if isinstance(deterministic, EvidenceIndex) else EvidenceIndex(deterministic)
    graphs, results, skipped, errors = [], [], [], []
    for doc_id, path in sorted(zip(ids, paths)):
        try:
            result = process_document(doc_id, path, router, index, generated_at, title=(titles or {}).get(doc_id))
        except ValueError as exc:
            result = {"graph": Graph(), "scored": [], "skipped": [], "errors": [str(exc)],
                      "chunks": 0, "entities": 0, "models": []}
        graphs.append(result["graph"])
        results.append({"doc_id": doc_id, **{key: result[key] for key in
                        ("scored", "skipped", "errors", "chunks", "entities", "models")}})
        skipped.extend(result["skipped"])
        errors.extend(f"{doc_id}: {error}" for error in result["errors"])
    return {"graph": merge_graphs(graphs), "results": results, "skipped": skipped, "errors": errors}

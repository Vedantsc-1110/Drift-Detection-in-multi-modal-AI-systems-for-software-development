"""Shared validation, scoring and assertion-level RDF provenance."""

from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from urllib.parse import quote

from rdflib import Literal, URIRef
from rdflib.namespace import PROV, RDF, RDFS, XSD

from ..assertions import evidence, observe
from .client import model_identity
from .corroboration import CTX, EvidenceIndex, corroborate
from .groq_client import EXTRACTED_BY, MODEL_ID
from .router import extract_response


def extraction_time(value):
    return value or datetime.now(timezone.utc).isoformat()


def display_model(model_name):
    provider, model = model_identity(model_name)
    return EXTRACTED_BY if provider == "groq" and model == MODEL_ID else model


def claim_predicate(claim):
    """Project only predicates in the existing semantic contract namespace."""
    predicate = claim.get("canonical_predicate") or ""
    return predicate[len(str(CTX)):] if predicate.startswith(str(CTX)) else ""


def extract_claims(router, system, prompt, deterministic):
    index = deterministic if isinstance(deterministic, EvidenceIndex) else EvidenceIndex(deterministic)
    result = extract_response(router, system, prompt)
    metadata = {key: result[key] for key in ("model", "provider", "model_id")}
    claims = [{**claim, **metadata} for claim in result["claims"]]
    return index, corroborate(claims, index), result


def stamp(graph, subject, support, confidence, extracted_by, generated_at, source, *, provider="", extractor=None):
    """Compatibility metadata on a projected node. Claim records carry per-assertion values."""
    if (subject, CTX.confidence, None) in graph:
        return
    extractor = extractor or {
        "groq": CTX.GroqLLMExtractor, "ollama": CTX.OllamaLLMExtractor, "stub": CTX.StubExtractor,
    }.get(provider, CTX.SemanticExtractor)
    for predicate, value in (
        (CTX.supportType, Literal(support)), (CTX.confidence, Literal(float(confidence))),
        (CTX.factType, Literal("probabilistic")), (CTX.extractedBy, Literal(extracted_by)),
        (PROV.wasGeneratedBy, extractor), (PROV.hadPrimarySource, URIRef(source)),
        (PROV.generatedAtTime, Literal(generated_at, datatype=XSD.dateTime)),
    ):
        graph.add((subject, predicate, value))


def stamp_projection(graph, subject, claim, generated_at, source):
    stamp(graph, subject, claim["supportType"], claim["confidence"], display_model(claim["model"]),
          generated_at, source, provider=claim["provider"])


@contextmanager
def claim_witnesses(graph, claim, generated_at, source):
    """Record the asserted triples for this model claim and each verified locator."""
    extractor = {"groq": CTX.GroqLLMExtractor, "ollama": CTX.OllamaLLMExtractor,
                 "stub": CTX.StubExtractor}.get(claim["provider"], CTX.SemanticExtractor)
    spans = claim.get("document_evidence") or claim.get("located_evidence") or [{}]
    observations = []
    for span in spans:
        meta = evidence(extractor, source, generated_at, claim["confidence"], "probabilistic",
                        span.get("location") or "model input summary",
                        sourcePage=span.get("page"), sourceSection=span.get("section"),
                        charStart=span.get("start"), charEnd=span.get("end"))
        meta[CTX.extractedBy] = Literal(display_model(claim["model"]))
        meta[CTX.modelId] = Literal(claim["model_id"])
        meta[CTX.supportType] = Literal(claim["supportType"])
        meta[CTX.extractionMethod] = Literal("grounded-llm")
        meta[CTX.originalConfidence] = Literal(claim["original_confidence"])
        if claim.get("source_hash"):
            meta[CTX.sourceHash] = Literal(claim["source_hash"])
        if span.get("coordinates"):
            meta[CTX.offsetCoordinates] = Literal(span["coordinates"])
        if quote_text := span.get("text") or " | ".join(claim.get("evidence", ())):
            meta[CTX.evidenceText] = Literal(quote_text)
        observations.append(meta)
    with graph.witness(observations[0], discriminator=claim["model"]) as captured:
        yield
    supporting = {URIRef(uri) for witness in claim.get("supporting_evidence", ())
                  for uri in (*witness["sources"], witness["observation"]) if uri and ":" in uri}
    for meta in observations if supporting else observations[1:]:
        for triple in captured:
            record = observe(graph, triple, meta, discriminator=claim["model"])
            for source_iri in supporting:
                graph.add((record, PROV.wasDerivedFrom, source_iri))


def write_claim_records(graph, claims, generated_at, source):
    """Persist valid inferences even when projection is unsupported or conflicting."""
    for claim in claims:
        key = json.dumps([source, generated_at, claim], sort_keys=True, ensure_ascii=False)
        record = CTX["ProbabilisticClaim/" + hashlib.sha256(key.encode("utf-8")).hexdigest()]
        graph.add((record, RDF.type, CTX.ProbabilisticClaim))
        stamp_projection(graph, record, claim, generated_at, source)
        graph.add((record, CTX.extractionMethod, Literal("grounded-llm")))
        graph.add((record, CTX.projectionStatus, Literal("verified" if claim.get("projected") else "candidate")))
        if claim.get("source_hash"):
            graph.add((record, CTX.sourceHash, Literal(claim["source_hash"])))
        if claim.get("located_evidence"):
            graph.add((record, CTX.documentEvidence,
                       Literal(json.dumps(claim["located_evidence"], ensure_ascii=False, sort_keys=True),
                               datatype=RDF.JSON)))
        for field, predicate in (
            ("subject", CTX.claimSubject), ("predicate", CTX.claimPredicate), ("object", CTX.claimObject),
            ("original_confidence", CTX.originalConfidence), ("provider", CTX.modelProvider),
            ("model_id", CTX.modelId), ("corroboration_status", CTX.corroborationStatus),
            ("confidence_rule", CTX.confidencePolicy),
        ):
            graph.add((record, predicate, Literal(claim[field])))
        for field, predicate in (("canonical_subject", CTX.canonicalSubject),
                                 ("canonical_predicate", CTX.canonicalPredicate),
                                 ("canonical_object", CTX.canonicalObject)):
            value = claim[field]
            if value and ":" in value:
                graph.add((record, predicate, URIRef(value)))
        for field, predicate in (("supporting_evidence", CTX.supportingEvidence),
                                 ("conflicting_evidence", CTX.conflictingEvidence),
                                 ("model_observations", CTX.modelObservations)):
            graph.add((record, predicate, Literal(json.dumps(claim[field], sort_keys=True), datatype=RDF.JSON)))
        if "document_evidence" in claim:
            graph.add((record, CTX.fromDocument, URIRef(claim["document_uri"])))
            graph.add((record, CTX.documentName, Literal(claim["document_name"])))
            graph.add((record, CTX.documentEvidence,
                       Literal(json.dumps(claim["document_evidence"], ensure_ascii=False, sort_keys=True),
                               datatype=RDF.JSON)))
        for evidence in claim["supporting_evidence"] + claim["conflicting_evidence"]:
            for witness in [*evidence["sources"], evidence["observation"]]:
                if witness and ":" in witness:
                    graph.add((record, PROV.wasDerivedFrom, URIRef(witness)))


def source_id(scheme, value):
    return f"{scheme}:{quote(str(value), safe='/')}"


def verify_support(claim, status):
    """Preserve conflicts and let only independently corroborated direct claims receive a boost."""
    if claim["corroboration_status"] == "conflicting":
        status = "UNRESOLVED"
    claim["supportType"] = status
    if status != "DIRECT":
        claim["confidence"] = claim["adjusted_confidence"] = claim["original_confidence"]
        claim["confidence_rule"] = "unchanged"
    return status == "DIRECT"


def project_descriptive_claim(graph, holder, predicate, claim, generated_at, source):
    """Project a verified business description without minting a deterministic fact."""
    value = claim["object"]
    if predicate == "businessPurpose":
        graph.add((holder, CTX.businessPurpose, Literal(value)))
        return True
    kinds = {"businessRule": CTX.BusinessRule, "hasRule": CTX.BusinessRule,
             "policy": CTX.Policy, "hasPolicy": CTX.Policy, "hasConstraint": CTX.Constraint,
             "hasRiskFactor": CTX.RiskFactor}
    if predicate not in kinds:
        return False
    kind = kinds[predicate]
    key = hashlib.sha256(f"{holder}\0{kind}\0{value}".encode()).hexdigest()
    resource = CTX[f"{str(kind).split('/')[-1]}/{key}"]
    graph.add((resource, RDF.type, kind))
    graph.add((resource, RDFS.label, Literal(value)))
    graph.add((holder, CTX[predicate], resource))
    stamp_projection(graph, resource, claim, generated_at, source)
    return True

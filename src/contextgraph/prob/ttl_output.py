"""Probabilistic triple builder + Turtle output (PART2_PLAN Task 2.8, §8 rdflib).

Merges the Task 2.4–2.7 extractor graphs into the four CONTRACT §6 files
(ofbiz_semantic, document_semantic, cuad, edgar — plain Turtle, no GRAPH
blocks) and validates every graph: confidence in 0.0–1.0, factType,
extractedBy, generatedAtTime, hadPrimarySource on each Part-2-minted
subject, and ctx: classes/properties within the CONTRACT §2–§3 lists.

Borrowed deterministic subjects (e.g. a Stage-1 Service carrying a
belongsToConcept edge) are exempt from probabilistic metadata — their
provenance lives in the Stage-1 file.
"""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from rdflib import Graph, Literal, Namespace
from rdflib.namespace import PROV as PROV_TERMS, RDF

from ..serializer import publish_file

CTX = Namespace("http://context.example.org/")
PROV = "http://www.w3.org/ns/prov#"

OUTPUT_FILES = ("ofbiz_semantic.ttl", "document_semantic.ttl", "cuad.ttl", "edgar.ttl")

CONTRACT_CLASSES = {
    "Module", "Service", "Entity", "Field", "JavaClass", "JavaMethod", "ECA",
    "DAG", "Task", "Workflow", "Job", "Step",
    "Document", "BusinessConcept", "Policy", "BusinessRule",
    "Contract", "Clause", "Party", "Filing", "Section", "RiskFactor", "ProbabilisticClaim",
    "Organization", "Person", "Role", "System", "EnterpriseReference", "APIReference", "TechnicalRequirement", "Constraint",
    "Assumption", "DesignDecision", "ComplianceRequirement",
    "FinancialFact", "ExtractionObservation",
}

CONTRACT_PROPS = {
    "calls", "implementedBy", "hasField", "relatesTo", "invokesService",
    "constrains", "mentionsEntity", "hasClause", "belongsToConcept",
    "referencesModule", "mentionsProcess",
    "engine", "hasInputParam", "hasOutputParam", "hasParameter", "hasTask",
    "dependsOn", "scheduledAt", "operatorType", "triggeredBy", "hasStep",
    "usesAction", "clauseType", "imports", "definedIn", "atLine",
    "sourceLocation", "sourceHash", "businessPurpose",
    "confidence", "factType", "extractedBy", "supportType", "referencesService",
    "claimSubject", "claimPredicate", "claimObject", "originalConfidence", "modelProvider", "modelId",
    "corroborationStatus", "confidencePolicy", "canonicalSubject", "canonicalPredicate",
    "canonicalObject", "supportingEvidence", "conflictingEvidence", "modelObservations",
    "fromDocument", "documentName", "documentEvidence", "syntheticDocument",
    "mentionsOrganization", "mentionsPerson", "mentionsRole", "mentionsService", "mentionsSystem",
    "referencesAPI", "hasRequirement", "hasConstraint", "hasAssumption", "recordsDecision",
    "hasComplianceRequirement", "policy", "hasPolicy", "policyRule", "requiresApproval", "threshold",
    "businessRule", "hasRule", "procedure", "operationalStep",
    "sourceIdentifier", "sourceText", "datasetVersion", "sourceRevision", "sourcePublisher",
    "sourceDataset", "sourceLicense", "charStart", "charEnd", "entityRole", "mentionsNamedEntity",
    "hasParty", "filedBy", "cik", "ticker", "sicCode", "industry", "filingForm", "filingDate",
    "reportingPeriodEnd", "hasSection", "sectionItem", "hasRiskFactor", "financialEvidence",
    "hasFinancialFact", "relatedTo", "sourceSection", "sourcePage", "evidenceText",
    "governingLaw", "projectionStatus", "extractionMethod", "offsetCoordinates",
}


_PROJECTION_METADATA = {CTX.confidence, CTX.factType, CTX.extractedBy, CTX.supportType,
                        PROV_TERMS.wasGeneratedBy, PROV_TERMS.hadPrimarySource,
                        PROV_TERMS.atTime, PROV_TERMS.generatedAtTime}


def merge_graphs(graphs: list) -> Graph:
    """Merge assertions while retaining the first compatibility stamp on a shared node."""
    merged = Graph()
    merged.bind("ctx", CTX)
    stamped = set()
    for graph in graphs:
        subjects = set(graph.subjects(CTX.confidence, None))
        overlapping = subjects & stamped
        for triple in graph:
            if triple[0] not in overlapping or triple[1] not in _PROJECTION_METADATA:
                merged.add(triple)
        stamped.update(subjects)
    return merged


def write_outputs(graphs: dict, out_dir, generated_note: str = "") -> dict:
    """Serialize {filename: Graph} as plain Turtle. Returns {name: info}."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    result = {}
    for name, graph in sorted(graphs.items()):
        path = out_dir / name
        with NamedTemporaryFile(dir=out_dir, delete=False) as stream:
            staged = Path(stream.name)
        try:
            with staged.open("wb") as stream:
                graph.serialize(destination=stream, format="turtle", encoding="utf-8")
                stream.flush()
                os.fsync(stream.fileno())
            publish_file(staged, path)
        finally:
            staged.unlink(missing_ok=True)
        result[name] = {"path": str(path), "triples": len(graph)}
    return result


def validate_prob_graph(graph: Graph, deterministic: Graph | None = None) -> list:
    """Return error strings; empty means contract-clean."""
    errors = []
    borrowed = set(deterministic.subjects(RDF.type, None)) if deterministic is not None else set()
    for subj in set(graph.subjects(RDF.type, None)):
        if not str(subj).startswith(str(CTX)) or subj in borrowed or (subj, RDF.type, RDF.Statement) in graph:
            continue
        for rdf_class in graph.objects(subj, RDF.type):
            name = str(rdf_class)[len(str(CTX)):] if str(rdf_class).startswith(str(CTX)) else None
            if name is not None and name not in CONTRACT_CLASSES:
                errors.append("undocumented class %s on %s" % (rdf_class, subj))
        conf = list(graph.objects(subj, CTX.confidence))
        if len(conf) != 1:
            errors.append("confidence count != 1 on %s" % subj)
        elif not (isinstance(conf[0], Literal) and 0.0 <= float(conf[0]) <= 1.0):
            errors.append("confidence out of range on %s" % subj)
        if (subj, CTX.factType, Literal("probabilistic")) not in graph:
            errors.append("factType != probabilistic on %s" % subj)
        if next(graph.objects(subj, CTX.extractedBy), None) is None:
            errors.append("missing extractedBy on %s" % subj)
        if next(graph.objects(subj, Namespace(PROV).generatedAtTime), None) is None:
            errors.append("missing prov:generatedAtTime on %s" % subj)
        if next(graph.objects(subj, Namespace(PROV).hadPrimarySource), None) is None:
            errors.append("missing prov:hadPrimarySource on %s" % subj)
    for _, pred, _ in graph:
        if str(pred).startswith(str(CTX)):
            name = str(pred)[len(str(CTX)):]
            if name not in CONTRACT_PROPS:
                errors.append("undocumented property %s" % pred)
    return sorted(set(errors))

"""Code semantics over the deterministic contract graphs."""

from __future__ import annotations

from urllib.parse import quote

from rdflib import Literal
from rdflib.namespace import RDF, RDFS

from ..assertions import AssertionGraph

from .corroboration import CTX, EvidenceIndex
from .inference import (
    claim_predicate, claim_witnesses,
    display_model as _extracted_by,
    extract_claims,
    extraction_time,
    source_id,
    stamp_projection,
    write_claim_records,
)
from .prompts import EXTRACTION_SYSTEM, build_extraction_prompt

GRAPH = "urn:ofbiz_semantic"
RULE_PREDICATES = {"businessRule", "hasRule"}
DEPENDENCY_PREDICATES = {"dependsOn", "calls", "referencesService"}


def _slug(text):
    return quote(str(text), safe="-_.")


def build_module_summary(graph, module):
    """Keep model input bounded and expose explicit canonical identifiers."""
    index = graph if isinstance(graph, EvidenceIndex) else EvidenceIndex(graph)
    lines = [f"module: {module}"]
    for rdf_class, tag in ((CTX.Service, "service"), (CTX.Entity, "entity"), (CTX.JavaMethod, "method"),
                           (CTX.JavaClass, "class"), (CTX.Task, "task"), (CTX.Job, "job"),
                           (CTX.Workflow, "workflow"), (CTX.BuildModule, "build module")):
        names = {(str(value), str(subject))
                 for _, (subject, _, _) in index.triples((None, RDF.type, rdf_class))
                 for _, (_, _, value) in index.triples((subject, RDFS.label, None))}
        entries = [f"{label} <{identifier}>" for label, identifier in sorted(names)[:32]]
        lines.append(f"{tag}s: " + (", ".join(entries) if entries else "(none)"))
    return lines


def extract_module_semantics(module, stage1, router=None, generated_at="", source=""):
    """Validate and score model output. Invalid or unavailable providers leave an empty graph."""
    index = stage1 if isinstance(stage1, EvidenceIndex) else EvidenceIndex(stage1)
    summary = build_module_summary(index, module)
    prompt = build_extraction_prompt([], summary)
    index, scored, response = extract_claims(router, EXTRACTION_SYSTEM, prompt, index)
    generated_at = extraction_time(generated_at)
    source = source or source_id("stage1", module)
    graph = AssertionGraph()
    graph.bind("ctx", CTX)
    module_subj = CTX["Module/" + _slug(module)]

    def project_module(subject, label, claim):
        graph.add((subject, RDF.type, CTX.Module))
        graph.add((subject, RDFS.label, Literal(label)))
        stamp_projection(graph, subject, claim, generated_at, source)

    skipped = []
    for claim in scored:
        with claim_witnesses(graph, claim, generated_at, source):
            predicate = claim_predicate(claim)
            raw_subject, raw_object = claim["subject"], claim["object"]
            if claim["corroboration_status"] == "conflicting":
                skipped.append(claim)
            elif predicate == "businessPurpose" and raw_subject == module and (module_subj, CTX.businessPurpose, None) not in graph:
                project_module(module_subj, module, claim)
                graph.add((module_subj, CTX.businessPurpose, Literal(raw_object)))
            elif predicate == "belongsToConcept":
                concept = CTX["BusinessConcept/" + _slug(raw_object)]
                graph.add((concept, RDF.type, CTX.BusinessConcept))
                graph.add((concept, RDFS.label, Literal(raw_object)))
                service = index.resolve(raw_subject, CTX.Service)
                if service is not None:
                    graph.add((service, CTX.belongsToConcept, concept))
                stamp_projection(graph, concept, claim, generated_at, source)
            elif predicate in RULE_PREDICATES:
                rule = CTX["BusinessRule/" + _slug(raw_subject) + "/" + _slug(raw_object)]
                graph.add((rule, RDF.type, CTX.BusinessRule))
                graph.add((rule, RDFS.label, Literal(raw_object)))
                stamp_projection(graph, rule, claim, generated_at, source)
            elif predicate in DEPENDENCY_PREDICATES:
                subject, target = index.resolve(raw_subject), index.resolve(raw_object)
                if subject is not None and target is not None:
                    graph.add((subject, CTX[predicate], target))
                elif predicate == "dependsOn" and raw_subject == module and ":" not in raw_object:
                    project_module(module_subj, module, claim)
                    dependency = CTX["Module/" + _slug(raw_object)]
                    project_module(dependency, raw_object, claim)
                    graph.add((module_subj, CTX.dependsOn, dependency))
                else:
                    skipped.append(claim)
            else:
                skipped.append(claim)

    write_claim_records(graph, scored, generated_at, source)
    return {"graph": graph, "scored": scored, "skipped": skipped, "errors": response["errors"],
            "extracted_by": _extracted_by(response["model"]), "model": response["model"], "summary": summary}

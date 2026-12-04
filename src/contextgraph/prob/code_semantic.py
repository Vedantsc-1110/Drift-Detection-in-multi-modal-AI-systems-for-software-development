"""Code semantics over the deterministic contract graphs."""

from __future__ import annotations

from hashlib import sha256
from urllib.parse import quote, unquote

from rdflib import Literal, URIRef
from rdflib.namespace import RDF, RDFS

from ..assertions import AssertionGraph

from .corroboration import CTX, EvidenceIndex, corroborate
from .document_source import Span
from .grounding import classify_claim, extract_spans
from .inference import (
    claim_predicate, claim_witnesses,
    display_model as _extracted_by,
    extraction_time,
    source_id,
    stamp_projection,
    verify_support,
    write_claim_records,
)

GRAPH = "urn:ofbiz_semantic"
RULE_PREDICATES = {"businessRule": CTX.BusinessRule, "hasRule": CTX.BusinessRule,
                   "policy": CTX.Policy, "hasConstraint": CTX.Constraint}
DEPENDENCY_PREDICATES = {"dependsOn", "calls", "referencesService"}


def _slug(text):
    return quote(str(text), safe="-_.")


def build_module_summary(graph, module, *, limit=32):
    """Keep model input bounded and expose explicit canonical identifiers."""
    index = graph if isinstance(graph, EvidenceIndex) else EvidenceIndex(graph)
    lines = [f"module: {module}"]
    scope = f"/applications/{module.casefold().removesuffix('module')}/"
    for rdf_class, tag in ((CTX.Service, "service"), (CTX.Entity, "entity"), (CTX.JavaMethod, "method"),
                           (CTX.JavaClass, "class"), (CTX.Task, "task"), (CTX.Job, "job"),
                           (CTX.Workflow, "workflow"), (CTX.BuildModule, "build module")):
        names = {}
        for _, (subject, _, _) in index.triples((None, RDF.type, rdf_class)):
            origins = [str(target) for _, (_, _, target) in index.triples((subject, CTX.definedIn, None))]
            scoped_origins = [unquote(origin).casefold() for origin in origins if "/applications/" in origin.casefold()]
            if scoped_origins and not any(scope in origin for origin in scoped_origins):
                continue
            for _, (_, _, label) in index.triples((subject, RDFS.label, None)):
                names[str(label), str(subject)] = subject
        for label, identifier in sorted(names)[:limit]:
            subject = names[label, identifier]
            notes = sorted({str(text) for _, (_, _, text) in index.triples((subject, RDFS.comment, None))})
            lines.append(f"{tag}: {label} <{identifier}>" + ("\n" + notes[0] if notes else ""))
            for predicate, verb in ((CTX.dependsOn, "depends on"), (CTX.calls, "calls"),
                                    (CTX.referencesService, "references")):
                edges = sorted({unquote(str(target).rsplit("/", 1)[-1])
                                for _, (_, _, target) in index.triples((subject, predicate, None))
                                if isinstance(target, URIRef)})
                owner = unquote(identifier.rsplit("/", 1)[-1])
                lines.extend(f"{owner} {verb} {target}" for target in edges[:4])
    return lines


def extract_module_semantics(module, stage1, router=None, generated_at="", source="", *, summary_limit=32):
    """Validate and score model output. Invalid or unavailable providers leave an empty graph."""
    index = stage1 if isinstance(stage1, EvidenceIndex) else EvidenceIndex(stage1)
    summary = build_module_summary(index, module, limit=summary_limit)
    spans, offset = [], 0
    for ordinal, line in enumerate(summary, 1):
        spans.append(Span(f"m{ordinal}", line, None, module, ordinal, f"module summary entry {ordinal}", offset))
        offset += len(line) + 1
    raw, response = extract_spans(module, module, spans, index, router,
                                  source_hash=sha256("\n".join(summary).encode()).hexdigest(),
                                  task="Extract OFBiz module business purposes, domain concepts, policies and rules. "
                                       "Use businessPurpose, belongsToConcept, businessRule, policy or hasConstraint.")
    generated_at = extraction_time(generated_at)
    source = source or source_id("stage1", module)
    graph = AssertionGraph()
    graph.bind("ctx", CTX)
    module_subj = CTX["Module/" + _slug(module)]
    for claim, matches, _ in raw:
        predicate = claim["predicate"].removeprefix("ctx:").removeprefix(str(CTX))
        claim["source_support"] = classify_claim(claim, predicate, matches, anchors=(module, str(module_subj)))
    raw.sort(key=lambda item: item[0]["source_support"] != "DIRECT")
    scored = corroborate([claim for claim, _, _ in raw], index)

    def project_module(subject, label, claim):
        graph.add((subject, RDF.type, CTX.Module))
        graph.add((subject, RDFS.label, Literal(label)))
        stamp_projection(graph, subject, claim, generated_at, source)

    skipped = []
    for claim in scored:
        predicate = claim_predicate(claim)
        raw_subject, raw_object = claim["subject"], claim["object"]
        claim["projected"] = False
        if not verify_support(claim, claim["source_support"]):
            skipped.append(claim)
            continue
        with claim_witnesses(graph, claim, generated_at, source):
            if predicate == "businessPurpose" and raw_subject in {module, str(module_subj)}:
                project_module(module_subj, module, claim)
                graph.add((module_subj, CTX.businessPurpose, Literal(raw_object)))
            elif predicate == "belongsToConcept":
                service = index.resolve(raw_subject, CTX.Service)
                if service is None:
                    skipped.append(claim)
                    continue
                concept = CTX["BusinessConcept/" + _slug(raw_object)]
                graph.add((concept, RDF.type, CTX.BusinessConcept))
                graph.add((concept, RDFS.label, Literal(raw_object)))
                graph.add((service, CTX.belongsToConcept, concept))
                stamp_projection(graph, concept, claim, generated_at, source)
            elif predicate in RULE_PREDICATES:
                owner = module_subj if raw_subject in {module, str(module_subj)} else index.resolve(raw_subject)
                if owner is None:
                    skipped.append(claim)
                    continue
                kind = RULE_PREDICATES[predicate]
                rule = CTX[f"{str(kind).split('/')[-1]}/{_slug(raw_subject)}/{_slug(raw_object)}"]
                graph.add((rule, RDF.type, kind))
                graph.add((rule, RDFS.label, Literal(raw_object)))
                stamp_projection(graph, rule, claim, generated_at, source)
                if owner == module_subj:
                    project_module(owner, module, claim)
                graph.add((owner, CTX[predicate], rule))
            elif predicate in DEPENDENCY_PREDICATES:
                subject, target = index.resolve(raw_subject), index.resolve(raw_object)
                if subject is not None and target is not None:
                    graph.add((subject, CTX[predicate], target))
                else:
                    skipped.append(claim)
            else:
                skipped.append(claim)
        claim["projected"] = claim not in skipped

    write_claim_records(graph, scored, generated_at, source)
    return {**response, "graph": graph, "scored": scored, "skipped": skipped,
            "extracted_by": _extracted_by(response["model"]), "model": response["model"], "summary": summary}

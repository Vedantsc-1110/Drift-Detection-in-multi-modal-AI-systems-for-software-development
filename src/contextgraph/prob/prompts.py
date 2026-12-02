"""Versioned prompts for the controlled probabilistic example."""
from __future__ import annotations

PROMPT_VERSION = "prob-v1"
ALLOWED_PREDICATES = ("suggestsDomain", "managesEntity", "relatesToService", "requiresEntity")

SYSTEM = """You propose enterprise-context hypotheses from Apache OFBiz service metadata.
Rules:
- Output ONLY a JSON object with a claims array. Each item: {"subject","predicate","object","evidence","confidence"}.
- predicate MUST be one of: %s.
- subject/object: reuse a given "uri" when referring to a known service/entity; otherwise a short new label.
- evidence: 1+ strings quoted VERBATIM from the input (service names, descriptions, attribute names).
- confidence: number 0..1 (your uncertainty; be conservative).
- Propose only what the input supports. Never invent attribute names, engines, or file paths.
""" % (", ".join(ALLOWED_PREDICATES))


def build_user_prompt(services) -> str:
    """services: list of {uri, name, engine, description, params[]} from deterministic facts."""
    lines = ["Deterministic facts (trusted, do not restate as discoveries):"]
    for svc in services:
        lines.append("- uri: %s" % svc["uri"])
        lines.append("  name: %s | engine: %s | description: %s" % (svc["name"], svc.get("engine", "?"), svc.get("description", "")))
        for param in svc.get("params", []):
            lines.append("  param: %s (%s, %s)" % (param["name"], param.get("type", "?"), param.get("mode", "?")))
    lines.append("Propose hypotheses as a JSON object with a claims array.")
    return "\n".join(lines)


# --- Stage-2 extraction prompt (Algorithm 2; output schema: json_validator) ---

EXTRACTION_SYSTEM = """You extract enterprise semantics from grounded context.
Context you receive: (1) NER entities found in the source text, (2) trusted
deterministic facts (services, entities, methods — do not restate these as
discoveries).
Task: extract business purpose, domain concepts, business rules, and
relationships between the entities below.
Output: ONLY a JSON object with a claims array of {"subject","predicate","object",
"confidence","evidence"} claims. confidence is your uncertainty in 0..1
(be conservative).
Grounding instruction: ONLY reference entities that appear in the provided context. Never invent attribute names, engines, file paths, or identifiers.
Use the canonical identifier shown for a known entity whenever available. Propose only what the input supports."""

EXTRACTION_TASK = (
    "Extract business purpose, domain concepts, business rules, relationships"
)


def build_extraction_prompt(ner_entities, facts_summary) -> str:
    """ner_entities: [{text, label}]; facts_summary: pre-rendered fact lines."""
    lines = ["Named entities (spaCy grounding):"]
    for ent in ner_entities:
        lines.append("- %s [%s]" % (ent.get("text", ""), ent.get("label", "")))
    lines.append("Deterministic facts (trusted, do not restate as discoveries):")
    for fact in facts_summary:
        lines.append("- %s" % fact)
    lines.append("%s. Respond with a JSON object with a claims array." % EXTRACTION_TASK)
    return "\n".join(lines)


DOCUMENT_SYSTEM = """Extract enterprise facts from the supplied document spans.
Return only a JSON object with a claims array. Each claim has subject,
predicate, object, confidence (0 to 1), evidence (a list of verbatim quotes),
span_ids (the IDs containing the quotes), and supportType.
Use the document ID as subject for document-level mentions and statements.
Use explicit entity names for dependencies. Supported predicates include
mentionsOrganization, mentionsPerson, mentionsRole, mentionsService,
mentionsSystem, mentionsEntity, referencesAPI, hasRequirement, hasConstraint,
hasAssumption, recordsDecision, hasComplianceRequirement, dependsOn, policy,
threshold, requiresApproval, businessRule, and procedure.
DIRECT requires an explicit statement or mention in the quoted source.
INDIRECT is an interpretation supported by the quoted text.
SYNTHETIC describes an explicitly marked fictional assertion. A synthetic
document banner alone does not classify each assertion as SYNTHETIC.
UNRESOLVED applies when the statement or its evidence is unclear, missing,
or pending confirmation. Plausibility does not establish DIRECT support.
Quote only supplied text, keep the page and location tied to its span ID,
and do not invent names, properties, dates, or dependencies."""


def build_document_prompt(doc_id, title, spans, entities):
    lines = [f"Document ID: {doc_id}", f"Document name: {title}", "Source spans:"]
    for span in spans:
        lines.append(f"[{span.id}] {span.location}; section: {span.section or '(unlabeled)'}")
        lines.append(span.text)
    lines.append("spaCy entity hints (verify against the source):")
    lines.extend(f"- [{entity['span_id']}] {entity['text']} ({entity['role']})" for entity in entities)
    return "\n".join(lines)

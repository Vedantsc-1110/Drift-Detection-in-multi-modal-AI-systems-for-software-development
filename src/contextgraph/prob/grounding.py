"""Requests over located source text and verification of quoted evidence."""

from __future__ import annotations

import os
import re
from urllib.parse import unquote

from . import chunker, ner
from .json_validator import validate_response
from .prompts import DOCUMENT_SYSTEM, build_document_prompt
from .router import Router, extract_response

_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")
_UNCERTAIN = re.compile(r"\b(?:TBD|unknown|unverified|hypothetical|proposed|not yet|may|might)\b", re.I)
_NEGATED = re.compile(r"\b(?:not|never|without)\b", re.I)
_PAIR_CUES = {"dependsOn": r"depends on|requires", "calls": r"calls|invokes",
              "referencesService": r"references|calls|invokes", "constrains": r"constrains|limits|restricts",
              "belongsToConcept": r"belongs to(?: the)?(?: concept)?|is an instance of"}
_STATEMENT_CUES = {
    "governingLaw": r"\b(?:governed by|governing law|construed in accordance with|laws? of)\b",
    "hasParty": r"\b(?:between|party|parties|agreement)\b",
    "businessPurpose": r"\b(?:purpose|provides|supports|handles|manages|used to)\b",
    **dict.fromkeys(("businessRule", "hasRule", "policy", "hasPolicy", "hasConstraint"),
                    r"\b(?:must|shall|requires?|policy|limit|cannot)\b"),
}


def located_evidence(claim, spans):
    """Resolve whole quoted tokens to spans actually sent with the request."""
    ids = set(claim.get("span_ids", ()))
    if ids - {span.id for span in spans}:
        return []
    found = {}
    verified = set()
    for span in spans:
        if ids and span.id not in ids:
            continue
        breaks = list(_SENTENCE_BREAK.finditer(span.text))
        for quote in claim["evidence"]:
            tokens = quote.split()
            if not tokens:
                continue
            pattern = r"(?<!\w)" + r"\s+".join(map(re.escape, tokens)) + r"(?!\w)"
            for match in re.finditer(pattern, span.text):
                first = max((br.end() for br in breaks if br.end() <= match.start()), default=0)
                last = next((br.start() for br in breaks if br.start() >= match.end()), len(span.text))
                key = span.id, match.start(), match.end()
                found[key] = (span, match.group(), span.text[first:last], match.start(), match.end())
                verified.add(quote)
    if set(claim["evidence"]) != verified:
        return []
    return list(found.values())


def evidence_records(matches):
    return [{"text": text, "span_id": span.id, "page": span.page, "section": span.section,
             "paragraph": span.paragraph, "location": span.location,
             "start": span.offset + start, "end": span.offset + end, "coordinates": span.coordinates}
            for span, text, _, start, end in matches]


def mentioned(text, value):
    target = " ".join(value.split())
    return bool(target and re.search(r"(?<!\w)" + re.escape(target) + r"(?!\w)", " ".join(text.split()), re.I))


def classify_claim(claim, predicate, matches, *, anchors=(), source_mentions=()):
    """Conservative, predicate-specific verification without a second model vote."""
    subject, target = claim["subject"], claim["object"]
    anchor = subject.casefold() in {value.casefold() for value in anchors}
    subject_label = unquote(subject.rsplit("/", 1)[-1]) if ":" in subject else subject
    target_label = unquote(target.rsplit("/", 1)[-1]) if ":" in target else target
    support = "UNRESOLVED"
    for span, text, context, _, _ in matches:
        section_anchor = (span.section and subject.casefold() == span.section.casefold())
        anchored = anchor or section_anchor or mentioned(text, subject_label)
        target_present = mentioned(text, target_label)
        if not anchored or _UNCERTAIN.search(context):
            continue
        if "[synthetic]" in span.text.casefold() and target_present:
            return "SYNTHETIC"
        if not target_present:
            if predicate in {"belongsToConcept", "referencesModule", "businessPurpose"}:
                support = "INDIRECT"
            continue
        if predicate in source_mentions:
            return "DIRECT"
        if predicate == "referencesModule":
            label = re.escape(target_label)
            if re.search(rf"\b(?:{label}\s+(?:module|component)|(?:module|component)\s+{label})\b", text, re.I):
                return "DIRECT"
        if predicate in _PAIR_CUES:
            clause = re.escape(" ".join(subject_label.split())) + r"\s+(?:" + _PAIR_CUES[predicate] + r")\s+"
            if not _NEGATED.search(context) and re.search(r"(?<!\w)" + clause
                                                          + re.escape(target_label) + r"(?!\w)", text, re.I):
                return "DIRECT"
        elif predicate in _STATEMENT_CUES and re.search(_STATEMENT_CUES[predicate], context, re.I):
            return "DIRECT"
        support = "INDIRECT"
    return support


def extract_spans(artifact, title, spans, index, router=None, *, source_hash="", task=""):
    """Return proposed claims, verified evidence spans and request diagnostics."""
    router = router if router is not None else Router.from_env()
    claims, errors, warnings, models = [], [], [], []
    chunks = total_entities = 0
    max_chars = int(os.environ.get("CONTEXTGRAPH_CHUNK_CHARS", "4000"))
    max_batches = int(os.environ.get("CONTEXTGRAPH_MAX_BATCHES", "0"))
    if max_batches < 0:
        raise ValueError("semantic request budget must be nonnegative")
    for number, batch in enumerate(chunker.located_batches(spans, max_chars), 1):
        if max_batches and number > max_batches:
            errors.append("configured semantic batch limit reached; remaining source unprocessed")
            break
        chunks = number
        entities = []
        for span in batch:
            try:
                entities.extend({**item, "span_id": span.id} for item in ner.extract_entities(span.text))
            except (ImportError, OSError) as exc:
                diagnostic = f"spaCy grounding unavailable ({type(exc).__name__})"
                if diagnostic not in errors:
                    errors.append(diagnostic)
        total_entities += len(entities)
        grounding = index.grounding("\n".join(span.text for span in batch), entities)
        prompt = build_document_prompt(artifact, title, batch, entities[:48], grounding)
        response = extract_response(router, DOCUMENT_SYSTEM + ("\n" + task if task else ""), prompt,
                                    validator=_validate_located, located=True)
        errors.extend(f"batch {chunks}: {error}" for error in response["errors"])
        if response["model"] and response["model"] not in models:
            models.append(response["model"])
        for claim in response["claims"]:
            matches = located_evidence(claim, batch)
            if not matches:
                warnings.append(f"batch {chunks}: claim has no verified quotation")
            claims.append(({**claim, **{key: response[key] for key in ("model", "provider", "model_id")},
                            "source_hash": source_hash, "located_evidence": evidence_records(matches)}, matches, batch))
    return claims, {"errors": errors, "grounding_warnings": warnings, "models": models,
                    "model": models[0] if len(models) == 1 else "",
                    "chunks": chunks, "entities": total_entities}


def _validate_located(text, model):
    return validate_response(text, model, document=True)

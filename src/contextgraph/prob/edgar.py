"""Extract 10-K filing metadata, items and evidence into the semantic graph."""

from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import quote

from rdflib import Literal, URIRef
from rdflib.namespace import PROV, RDF, RDFS, XSD

from ..assertions import AssertionGraph, evidence, finish_source, observe

from . import ner
from .corroboration import CTX
from .inference import (claim_predicate, claim_witnesses, display_model, extract_claims, extraction_time,
                        stamp, stamp_projection, write_claim_records)
from .prompts import EXTRACTION_SYSTEM, build_extraction_prompt
from .sec_document import parse_document
from .sec_source import SECClient

GRAPH = "urn:edgar"
PARSER = "edgar-parser"

_ITEM = re.compile(r"^(?:#{1,6}\s*)?ITEMS?\s+(\d{1,2}[A-C]?)(?:\s+AND\s+2)?\b[.)\-:–—]?\s*(.*)$", re.IGNORECASE)
_HEADINGS = {
    "1": re.compile(r"^business\b", re.I),
    "1A": re.compile(r"^risk factors?\b", re.I),
    "7": re.compile(r"^management(?:['’]s)?\s+discussion\b", re.I),
    "8": re.compile(r"^(?:consolidated\s+)?financial statements?\b", re.I),
}


def _slug(text: str) -> str:
    return quote(str(text), safe="-_.")


def fetch_filing(cik: str, form: str = "10-K", limit: int = 1, *, cache_dir=".cache/sec", as_of=None):
    """Fetch SEC primary documents using the official submissions API."""
    if form != "10-K":
        raise ValueError("only original 10-K filings are supported")
    with SECClient(cache_dir) as client:
        return client.fetch(cik, limit=limit, as_of=as_of)


def split_sections(text: str) -> list:
    """Split filing text at ITEM headings -> [{item, heading, text}]."""
    sections, item, heading, buf = [], "", "", []
    for line in text.splitlines(keepends=True):
        match = _ITEM.match(line.strip())
        code = match.group(1).upper() if match else ""
        title = match.group(2).strip() if match else ""
        if match and len(title) <= 180 and (not title or code not in _HEADINGS or _HEADINGS[code].match(title)):
            sections.append((item, heading, "".join(buf)))
            item, heading, buf = code, line.strip(), []
        else:
            buf.append(line)
    sections.append((item, heading, "".join(buf)))
    # Prefer the populated occurrence when a table of contents repeats headings.
    selected = {}
    for code, title, body in sections:
        if code and code not in _HEADINGS:
            continue
        code = code or "preamble"
        if (title or body.strip()) and len(body.strip()) >= len(selected.get(code, {}).get("text", "").strip()):
            selected[code] = {"item": code, "heading": title, "text": body.strip()}
    return list(selected.values())


def risk_paragraphs(item1a_text: str) -> list:
    """Item 1A body -> risk-factor paragraphs (blank-line separated)."""
    return [p.strip() for p in re.split(r"\n\s*\n", item1a_text) if p.strip()]


def _missing_items(sections):
    return _HEADINGS.keys() - {section["item"] for section in sections if len(section["text"].split()) >= 8}


def _recover_html_items(content, missing):
    """Use EdgarTools' form-aware HTML parser to recover alternate headings."""
    from edgar.documents import ParserConfig, parse_html
    from edgar.documents.exceptions import DocumentTooLargeError, HTMLParsingError

    try:
        document = parse_html(content, ParserConfig(form="10-K"))
        sections = {}
        for section in document.sections.values():
            if section.item not in missing:
                continue
            body = section.text().strip()
            if len(body.split()) >= 8 and len(body) > len(sections.get(section.item, {}).get("text", "")):
                sections[section.item] = {"item": section.item, "heading": section.title, "text": body,
                                          "method": "edgartools-section"}
        return sections, []
    except (DocumentTooLargeError, HTMLParsingError, ValueError) as exc:
        return {}, [f"EdgarTools section recovery failed ({type(exc).__name__})"]


def extract_sec_filing(record, router=None, deterministic=None, *, semantic=False):
    text, financial = parse_document(record.content, record.primary_url)
    sections = split_sections(text)
    missing = _missing_items(sections)
    warnings = []
    if missing and not record.primary_url.endswith(".txt"):
        try:
            recovered, warnings = _recover_html_items(record.content, missing)
        except (ImportError, OSError) as exc:
            recovered = {}
            warnings = [f"EdgarTools section recovery unavailable ({type(exc).__name__})"]
        sections = [section for section in sections if section["item"] not in recovered] + list(recovered.values())
        missing = _missing_items(sections)
    if missing:
        warnings.append("missing substantive text for Items " + ", ".join(sorted(missing)))
    result = extract_filing(record.accession, text, router, deterministic,
                            record=record, semantic=semantic, sections=sections)
    result["warnings"] = warnings
    graph = result["graph"]
    filing = CTX["Filing/" + record.accession]
    generated_at = str(graph.value(filing, PROV.generatedAtTime))
    owners, locators = {}, {}
    for number, fact in enumerate(financial, 1):
        node = CTX[f"Filing/{record.accession}/financial/{number}"]
        graph.add((node, RDF.type, CTX.FinancialFact))
        graph.add((node, RDFS.label, Literal(fact["name"])))
        graph.add((node, CTX.financialEvidence,
                   Literal(json.dumps(fact, sort_keys=True), datatype=RDF.JSON)))
        graph.add((filing, CTX.hasFinancialFact, node))
        owners[filing, CTX.hasFinancialFact, node] = node
        locators[node] = f"inline XBRL {fact['name']}, context {fact['context']}"
        stamp(graph, node, "DIRECT", 1.0, PARSER, generated_at, record.primary_url,
              extractor=CTX.EdgarExtractor)
    finish_source(graph, owners=owners, locators=locators)
    return result


def extract_filing(filing_id: str, text, router=None, deterministic=None, generated_at: str = "",
                   *, record=None, semantic=True, sections=None) -> dict:
    """Extract one filing (text or path) to contract triples. Router mockable."""
    if isinstance(text, Path) or (isinstance(text, str) and "\n" not in text and Path(text).is_file()):
        text = Path(text).read_text(encoding="utf-8")
    source = record.primary_url if record else "file:///edgar/" + _slug(filing_id)
    sections = split_sections(text) if sections is None else sections
    if record and not any(s["item"] in _HEADINGS and len(s["text"].split()) >= 8 for s in sections):
        raise ValueError("no substantive 10-K Item 1, 1A, 7, or 8 text in primary document")
    scored, response = [], {"model": "", "errors": []}
    if semantic:
        entities = ner.extract_entities(text[:4000])
        summary = [f"section [{s['item']} {s['heading']}]: {s['text'][:1200]}" for s in sections]
        prompt = build_extraction_prompt(entities, summary)
        index, scored, response = extract_claims(router, EXTRACTION_SYSTEM, prompt, deterministic)
    generated_at = extraction_time(generated_at)

    graph = AssertionGraph()
    graph.bind("ctx", CTX)
    filing = CTX["Filing/" + _slug(filing_id)]
    graph.add((filing, RDF.type, CTX.Filing))
    graph.add((filing, RDFS.label, Literal(filing_id)))
    stamp(graph, filing, "DIRECT", 1.0, PARSER, generated_at, source, extractor=CTX.EdgarExtractor)
    owners, locators = {}, {}
    if record:
        company = CTX["Company/" + record.cik]
        graph.add((company, RDF.type, CTX.Organization))
        graph.add((filing, CTX.filedBy, company))
        owners[filing, CTX.filedBy, company] = company
        locators[company] = "SEC submissions company record"
        graph.add((company, RDFS.label, Literal(record.company)))
        graph.add((company, CTX.cik, Literal(record.cik)))
        for ticker in record.tickers:
            graph.add((company, CTX.ticker, Literal(ticker)))
        for predicate, value in ((CTX.sicCode, record.sic), (CTX.industry, record.industry)):
            if value:
                graph.add((company, predicate, Literal(value)))
        stamp(graph, company, "DIRECT", 1.0, PARSER, generated_at, record.submissions_url,
              extractor=CTX.EdgarExtractor)
        graph.add((filing, PROV.wasDerivedFrom, URIRef(record.submissions_url)))
        graph.add((filing, CTX.sourceIdentifier, Literal(record.accession)))
        graph.add((filing, CTX.filingForm, Literal(record.form)))
        for predicate, value in ((CTX.filingDate, record.filing_date), (CTX.reportingPeriodEnd, record.period)):
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                triple = (filing, predicate, Literal(value, datatype=XSD.date))
                graph.add(triple)
                observe(graph, triple, evidence(CTX.EdgarExtractor, record.submissions_url,
                                                generated_at, 1.0, "deterministic",
                                                f"SEC submissions accession {record.accession}"))

    section_nodes = {}
    for section in sections:
        excerpt = " ".join(section["text"].split())[:100]
        label = section["heading"] + (" — " + excerpt if excerpt else "")
        node = CTX["Section/" + _slug(filing_id) + "/" + _slug(section["item"].strip() or "preamble")]
        graph.add((node, RDF.type, CTX.Section))
        graph.add((node, RDFS.label, Literal(label)))
        graph.add((filing, CTX.hasSection, node))
        owners[filing, CTX.hasSection, node] = node
        locators[node] = f"Item {section['item']}"
        graph.add((node, CTX.sourceSection, Literal(section["item"])))
        graph.add((node, CTX.sectionItem, Literal(section["item"])))
        graph.add((node, CTX.sourceText, Literal(section["text"])))
        stamp(graph, node, "DIRECT", 1.0, section.get("method", PARSER), generated_at, source,
              extractor=CTX.EdgarExtractor)
        if record and section["item"] in {"1", "1A", "7"}:
            ner.write_mentions(graph, node, ner.extract_located_entities(section["text"]), generated_at, source)
        section_nodes[section["item"].strip().lower()] = node
        heading_key = (section["heading"] or "").strip().lower().rstrip(".")
        section_nodes[heading_key] = node
        tail = heading_key.split(".", 1)[-1].strip() if "." in heading_key else ""
        if tail:
            section_nodes[tail] = node
        if section["item"] == "1A":
            for i, para in enumerate(risk_paragraphs(section["text"])):
                if record and len(para.split()) < 8:
                    continue
                risk = CTX["RiskFactor/" + _slug(filing_id) + "/" + str(i)]
                graph.add((risk, RDF.type, CTX.RiskFactor))
                graph.add((risk, RDFS.label, Literal(para[:200])))
                graph.add((risk, CTX.sourceText, Literal(para)))
                graph.add((node, CTX.hasRiskFactor, risk))
                owners[node, CTX.hasRiskFactor, risk] = risk
                locators[risk] = f"Item 1A, paragraph {i + 1}"
                graph.add((risk, CTX.sourceSection, Literal("1A")))
                stamp(graph, risk, "DIRECT", 1.0, PARSER, generated_at, source, extractor=CTX.EdgarExtractor)

    skipped = []
    normalized = " ".join(text.split()) if record and scored else ""
    located = [(section["item"], " ".join(section["text"].split())) for section in sections] if record and scored else []
    for claim in scored:
        excerpts = [" ".join(quote_text.split()) for quote_text in claim["evidence"] if quote_text.strip()]
        grounded = any(excerpt in normalized for excerpt in excerpts) if record else True
        if not grounded:
            claim["supportType"] = "UNRESOLVED"
            claim["confidence"] = claim["adjusted_confidence"] = claim["original_confidence"]
            claim["confidence_rule"] = "unchanged"
        if claim["corroboration_status"] == "conflicting" or not grounded:
            skipped.append(claim)
            continue
        if record:
            claim["located_evidence"] = [{"section": item, "location": f"Item {item}", "text": excerpt}
                                         for item, body in located for excerpt in excerpts if excerpt in body]
        with claim_witnesses(graph, claim, generated_at, source):
            predicate = claim_predicate(claim)
            if predicate == "referencesModule":
                module = CTX["Module/" + _slug(claim["object"])]
                graph.add((module, RDF.type, CTX.Module))
                graph.add((module, RDFS.label, Literal(claim["object"])))
                graph.add((filing, CTX.referencesModule, module))
                stamp_projection(graph, module, claim, generated_at, source)
            elif predicate == "mentionsProcess":
                holder = section_nodes.get(claim["subject"].strip().lower().rstrip("."), filing)
                service = index.resolve(claim["object"], CTX.Service)
                if service is not None:
                    graph.add((holder, CTX.mentionsProcess, service))
                else:
                    skipped.append(claim)
            else:
                skipped.append(claim)
    finish_source(graph, owners=owners, locators=locators)
    write_claim_records(graph, scored, generated_at, source)
    return {"graph": graph, "scored": scored, "skipped": skipped, "errors": response["errors"],
            "extracted_by": display_model(response["model"]), "model": response["model"], "sections": len(sections)}

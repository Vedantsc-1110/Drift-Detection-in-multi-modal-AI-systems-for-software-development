"""Located evidence validation and the synthetic enterprise corpus gate."""

import json
import re
from collections import Counter
from pathlib import Path

import pytest
import yaml
from docx import Document
from pypdf import PdfWriter
from pypdf._page import PageObject
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import PROV, RDF
from reportlab.pdfgen.canvas import Canvas

from contextgraph.prob import documents
from contextgraph.prob.corroboration import CTX
from contextgraph.prob.document_source import read_source
from contextgraph.prob.router import Router
from contextgraph.prob.ttl_output import validate_prob_graph
from scripts.extract_enterprise_documents import main

MANIFEST = Path(__file__).resolve().parents[1] / "dataset/enterprise-documents/manifest.yaml"
STAMP = "2026-01-01T00:00:00Z"


class Canned:
    name = "ollama:fixture-qwen"

    def __init__(self, claims):
        self.claims = claims

    def complete_json(self, system, user):
        assert "untrusted" in system
        return json.dumps({"claims": self.claims})


def _claim(subject, predicate, object_, evidence, **fields):
    return dict(subject=subject, predicate=predicate, object=object_,
                evidence=[evidence], confidence=0.62, **fields)


def test_docx_retains_tables_headings_support_and_provenance(tmp_path):
    path = tmp_path / "control.docx"
    doc = Document()
    doc.add_heading("Approval controls", level=1)
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Control C1"
    table.cell(0, 1).text = "An approver must record the invoice ID."
    doc.add_paragraph("Order Gateway sends approvals to Identity Broker.")
    doc.add_paragraph("[SYNTHETIC] The review window must be under 30 days.")
    doc.save(path)
    claims = [
        _claim("control", "hasRequirement", "An approver must record the invoice ID.",
               "An approver must record the invoice ID.", supportType="INDIRECT"),
        _claim("Order Gateway", "dependsOn", "Identity Broker",
               "Order Gateway sends approvals to Identity Broker.", supportType="DIRECT"),
        _claim("control", "hasConstraint", "The review window must be under 30 days.",
               "The review window must be under 30 days."),
        _claim("control", "recordsDecision", "The team decided to store payment tokens.",
               "The team decided to store payment tokens.", supportType="DIRECT"),
        _claim("control", "mentionsRole", "approver", "approver", span_ids=["nonexistent"]),
    ]
    result = documents.process_document("control", path, Router(Canned(claims)), generated_at=STAMP)
    assert result["errors"] == []
    by_predicate = {claim["predicate"]: claim for claim in result["scored"]}
    assert {p: c["supportType"] for p, c in by_predicate.items()} == {
        "hasRequirement": "DIRECT", "dependsOn": "INDIRECT", "hasConstraint": "SYNTHETIC",
        "recordsDecision": "UNRESOLVED", "mentionsRole": "UNRESOLVED",
    }
    evidence = by_predicate["hasRequirement"]["document_evidence"][0]
    assert evidence["page"] is None and evidence["section"] == "Approval controls"
    assert "table 1, row 1, cell 2" in evidence["location"]
    assert evidence["text"] == "An approver must record the invoice ID."
    graph = result["graph"]
    record = next(graph.subjects(CTX.claimPredicate, Literal("hasRequirement")))
    assert graph.value(record, PROV.hadPrimarySource) == URIRef(path.as_uri())
    assert graph.value(record, CTX.modelId) == Literal("fixture-qwen")
    assert graph.value(record, CTX.documentName)
    assert graph.value(record, CTX.originalConfidence) == Literal(0.62)
    assert graph.value(record, PROV.wasGeneratedBy) == CTX.OllamaLLMExtractor
    assert json.loads(str(graph.value(record, CTX.documentEvidence)))[0] == evidence
    assert graph.value(CTX["Document/control"], CTX.recordsDecision) is None
    assert validate_prob_graph(graph) == []


def test_pdf_multiple_pages_unicode_and_located_claim():
    path = MANIFEST.parent / "documents" / "API01.pdf"
    data = read_source(path)
    assert {span.page for span in data.spans} == {1, 2}
    assert data.synthetic and not data.errors
    assert "—" in documents.read_pdf(path)
    unicode_source = read_source(MANIFEST.parent / "documents" / "MN01.pdf")
    assert any("Amélie Laurent" in span.text for span in unicode_source.spans)
    claim = _claim("API01", "referencesAPI", "GET /v1/orders/{orderId}",
                   "Order Gateway exposes GET /v1/orders/{orderId} for lookup.")
    result = documents.process_document("API01", path, Router(Canned([claim])))
    (claim,) = result["scored"]
    assert claim["supportType"] == "DIRECT"
    assert claim["document_evidence"][0]["page"] == 2
    assert "Read the result" in claim["document_evidence"][0]["section"]


@pytest.mark.parametrize("case", ["no-pages", "blank-page", "malformed"])
def test_unreadable_and_empty_pdfs_return_diagnostics(tmp_path, case):
    path = tmp_path / f"{case}.pdf"
    if case == "malformed":
        path.write_bytes(b"%PDF-1.7\ntruncated file")
    else:
        writer = PdfWriter()
        if case == "blank-page":
            writer.add_blank_page(width=400, height=400)
        with path.open("wb") as stream:
            writer.write(stream)

    class NoCalls:
        name = "never-called"

        def complete_json(self, *args):
            pytest.fail("document has no text")

    result = documents.process_document(case, path, Router(NoCalls()))
    assert result["errors"] and not result["scored"]
    assert result["chunks"] == 0


def test_page_extraction_failure_keeps_later_pages(tmp_path, monkeypatch):
    path = tmp_path / "damaged-page.pdf"
    pdf = Canvas(str(path))
    for text in ("First page", "The gateway must retain the request ID."):
        pdf.drawString(40, 600, text)
        pdf.showPage()
    pdf.save()
    original = PageObject.extract_text
    count = 0

    def sometimes_fail(self):
        nonlocal count
        count += 1
        if count == 1:
            raise ValueError("test page failure")
        return original(self)

    monkeypatch.setattr(PageObject, "extract_text", sometimes_fail)
    claim = _claim("damage", "hasRequirement", "The gateway must retain the request ID.",
                   "The gateway must retain the request ID.")
    result = documents.process_document("damage", path, Router(Canned([claim])))
    assert result["errors"] == ["page 1: PDF text extraction failed (ValueError)"]
    assert result["scored"][0]["document_evidence"][0]["page"] == 2


def test_late_section_is_sent_and_only_its_verified_occurrence_is_kept(tmp_path):
    path = tmp_path / "long.docx"
    doc = Document()
    for index in range(8):
        doc.add_heading(f"Section {index + 1}", level=1)
        doc.add_paragraph(("Meridian Retail Group records checks for Warehouse System. " * 40).strip())
    doc.add_paragraph("The Order Gateway must record the final sequence.")
    doc.save(path)
    claim = _claim("long", "hasRequirement", "The Order Gateway must record the final sequence.",
                   "The Order Gateway must record the final sequence.")
    result = documents.process_document("long", path, Router(Canned([claim])))
    assert result["chunks"] > 3
    (claim,) = result["scored"]
    assert claim["supportType"] == "DIRECT"
    assert claim["document_evidence"][0]["section"] == "Section 8"


def test_quote_fragments_cannot_hide_an_unverified_dependency(tmp_path):
    path = tmp_path / "design.docx"
    doc = Document()
    doc.add_heading("Service dependencies", level=1)
    doc.add_paragraph("The claim that Order Gateway depends on Legacy Registry is unverified.")
    doc.add_paragraph("Order Gateway depends on Party Directory. The retention duration is TBD.")
    doc.save(path)
    claims = [_claim("Order Gateway", "dependsOn", target,
                     f"Order Gateway depends on {target}", supportType="DIRECT")
              for target in ("Legacy Registry", "Party Directory")]
    result = documents.process_document("design", path, Router(Canned(claims)))
    assert {claim["object"]: claim["supportType"] for claim in result["scored"]} == {
        "Legacy Registry": "UNRESOLVED", "Party Directory": "DIRECT",
    }


LEGACY_ANCHORS = {
    "R01": "OrderHeader", "R02": "storeOrder", "R03": "OrderHeader", "R04": "findOrders", "R05": "storeOrder",
    "D01": "createOrder", "D02": "sendOrderConfirmation", "D03": "OrderHeader",
    "D04": "createPaymentFromPreference", "D05": "checkUpdateQuoteStatus",
    "P01": "storeOrder", "P02": "changeOrderStatus", "P03": "changeOrderStatus",
    "P04": "OrderContactMech", "P05": "OrderItemShipGroup",
    "S01": "sendOrderConfirmation", "S02": "changeOrderStatus", "S03": "createPaymentFromPreference",
    "S04": "resetGrandTotal", "S05": "storeOrder",
}
ADDITION_ANCHORS = {
    "PR01": ("hasConstraint", "Single-source exceptions expire after 30 calendar days."),
    "PR02": ("hasRequirement", "A freight exception must include the carrier rate card version."),
    "MN01": ("mentionsPerson", "Amélie Laurent"),
    "MN02": ("recordsDecision", "The team decided to route ownerless accounts to Identity Operations."),
    "CO01": ("hasComplianceRequirement", "Auditors must retain the approval trail with the invoice reference."),
    "CO02": ("hasComplianceRequirement", "Reviewers must record a revocation ticket for each rejected entitlement."),
    "AR01": ("recordsDecision", "The architecture decision is to retain unacknowledged drafts for replay."),
    "AR02": ("mentionsSystem", "Warehouse System"),
    "API01": ("referencesAPI", "GET /v1/orders/{orderId}"),
    "API02": ("referencesAPI", "GET /v1/shipments/{shipmentId}"),
    "PL01": ("hasRequirement", "The release must include a verified rollback rehearsal."),
    "PL02": ("hasAssumption", "The plan assumes scanners publish a monotonic sequence per shipment."),
    "SE01": ("hasRequirement", "The Party Directory must reject requests without a directory-read entitlement."),
    "SE02": ("hasConstraint", "The Order Gateway must exclude payment credentials from replay exports."),
}


class CorpusProvider:
    """Return one hand-selected fixture claim when its literal anchor appears in a supplied span."""

    name = "ollama:corpus-fixture"

    def complete_json(self, system, user):
        prompt = json.loads(user)
        doc_id = prompt["artifact_id"]
        predicate, target = ADDITION_ANCHORS.get(doc_id, (
            "mentionsService" if doc_id in LEGACY_ANCHORS and LEGACY_ANCHORS[doc_id][0].islower()
            else "mentionsEntity", LEGACY_ANCHORS.get(doc_id, ""),
        ))
        for span in prompt["source_spans"]:
            if re.search(r"(?<!\w)" + re.escape(target) + r"(?!\w)", " ".join(span["text"].split())):
                return json.dumps({"claims": [_claim(doc_id, predicate, target, target, span_ids=[span["id"]])]})
        return '{"claims": []}'


@pytest.mark.skipif(not MANIFEST.is_file(), reason="Enterprise research corpus is packaged on main")
def test_34_document_corpus_emits_grounded_facts_with_real_readers_and_ner(tmp_path):
    manifest = yaml.safe_load(MANIFEST.read_text())
    records = manifest["documents"]
    ids = {record["id"] for record in records}
    assert len(records) == manifest["document_count"] == len(ids) == 34
    assert len({record["category"] for record in records}) == 10
    assert all(set(record.get("related", [])) <= ids for record in records)
    paths = [MANIFEST.parent / record["path"] for record in records]
    assert Counter(path.suffix for path in paths) == {".docx": 24, ".pdf": 10}
    texts = set()
    for path in paths:
        source = read_source(path)
        assert source.synthetic and not source.errors, path
        text = " ".join(span.text for span in source.spans)
        assert len(text.split()) > 100
        assert text not in texts
        texts.add(text)

    assert main(["--out", str(tmp_path)], router=Router(CorpusProvider())) == 0
    summary = json.loads((tmp_path / "document-extraction-report.json").read_text())
    missing = [doc["id"] for doc in summary["documents"] if not doc["claims"] or not doc["entities"]]
    assert not missing
    graph = Graph().parse(tmp_path / "document_semantic.ttl")
    supported = set()
    for record in graph.subjects(RDF.type, CTX.ProbabilisticClaim):
        if graph.value(record, CTX.supportType) != Literal("UNRESOLVED"):
            supported.add(str(graph.value(record, CTX.fromDocument)).rsplit("/", 1)[-1])
    assert supported == ids
    assert validate_prob_graph(graph) == []

"""Native CUAD and mocked SEC API contract tests. No network access."""

import json

import httpx
import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import PROV, RDF, RDFS

from contextgraph.prob import cuad, cuad_source, edgar
from contextgraph import serializer
from contextgraph.prob.corroboration import CTX
from contextgraph.prob.sec_source import EdgarRateLimited, EdgarSourceError, SECClient
from scripts.extract_public_corpora import main

CIK = "320193"
ACCESSION = "0000320193-25-000079"
SUBMISSIONS = "https://data.sec.gov/submissions/CIK0000320193.json"
PRIMARY = f"https://www.sec.gov/Archives/edgar/data/{CIK}/{ACCESSION.replace('-', '')}/report.htm"
HTML = b"""<!doctype html><html><head><title>10-K</title></head><body>
<div style="display:none">Hidden duplicate</div>
<div>Item 1. Business <a href="#business">3</a></div>
<div>Item 1A. Risk Factors <a href="#risk">4</a></div>
<div>Item 7. Management's Discussion and Analysis <a href="#md">7</a></div>
<div>Item 8. Financial Statements <a href="#fin">8</a></div>
<p id="business"><b>ITEM 1.</b> Business</p>
<p>Orion Research Corporation provides logistics services and uses Contoso Labs for distribution.</p>
<p id="risk">ITEM 1A. RISK FACTORS</p>
<p>Concentration among suppliers may disrupt facilities, raise costs and delay shipments.</p>
<p>Cross-border outages could delay the company's deliveries and reduce customer satisfaction.</p>
<p>ITEM 1B. UNRESOLVED STAFF COMMENTS</p><p>None.</p>
<p id="md">ITEM 7. MANAGEMENT'S DISCUSSION AND ANALYSIS</p>
<p>The company reported durable revenue growth but continued investment increased costs.</p>
<p>ITEM 7A. MARKET RISK</p><p>Unrelated narrative goes here.</p>
<p id="fin">ITEM 8. FINANCIAL STATEMENTS</p>
<table><tr><td>Operating income</td><td>
<ix:nonfraction name="us-gaap:OperatingIncomeLoss" contextRef="year" unitRef="usd" scale="6">123</ix:nonfraction>
</td></tr></table>
<ix:header><ix:resources>
<xbrli:context id="year"><xbrli:entity></xbrli:entity><xbrli:period>
<xbrli:startDate>2024-10-01</xbrli:startDate><xbrli:endDate>2025-09-30</xbrli:endDate>
</xbrli:period></xbrli:context><xbrli:unit id="usd"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>
</ix:resources></ix:header>
</body></html>"""


def native_fixture(path):
    title = "CUAD-OFFLINE-SHAPE"
    text = ("Example Corporation and Contoso Labs entered this agreement.\n\n"
            "Example Corporation shall indemnify Contoso Labs for documented third-party claims.\n\n"
            "The customer may terminate the agreement upon a material breach with written notice.\n\n"
            "This agreement renews on January 1. New York law governs this agreement.")
    answers = {
        "Parties": ["Example Corporation", "Contoso Labs"],
        "Governing Law": ["New York law governs this agreement."],
        "Renewal Term": ["This agreement renews on January 1."],
        "Cap On Liability": [],
    }
    qas = [{"id": f"{title}__{category}", "question": f'Find "{category}".', "is_impossible": not spans,
            "answers": [{"text": span, "answer_start": text.index(span)} for span in spans]}
           for category, spans in answers.items()]
    path.write_text(json.dumps({"version": "v1", "data": [{"title": title, "paragraphs": [
        {"context": text, "qas": qas}]}]}))
    return text


def test_native_cuad_preserves_spans_categories_and_attribution(tmp_path):
    path = tmp_path / "sample.json"
    text = native_fixture(path)
    [row] = cuad_source.load_original(path)
    assert row["text"] == text
    graph = cuad.extract_contract(row, semantic=False)["graph"]
    contract = next(graph.subjects(RDF.type, CTX.Contract))
    assert graph.value(contract, PROV.hadPrimarySource) == URIRef(cuad_source.SOURCE)
    assert graph.value(contract, CTX.sourceLicense) == URIRef(cuad_source.LICENSE)
    clause_types = set()
    for node in graph.objects(contract, CTX.hasClause):
        category = str(graph.value(node, CTX.clauseType))
        clause_types.add(category)
        start, end = (int(graph.value(node, key)) for key in (CTX.charStart, CTX.charEnd))
        assert str(graph.value(node, RDFS.label)) == text[start:end]
        if category in {"Termination", "Indemnification", "Obligation"}:
            assert graph.value(node, CTX.supportType) == Literal("INDIRECT")
        else:
            assert str(graph.value(node, CTX.sourceIdentifier)).endswith("__" + category)
            assert graph.value(node, CTX.confidence) == Literal(1.0)
    assert clause_types == {"Parties", "Governing Law", "Renewal Term", "Termination", "Indemnification", "Obligation"}
    assert len(set(graph.objects(contract, CTX.hasParty))) == 2
    assert any(graph.objects(contract, CTX.mentionsNamedEntity))


def test_native_cuad_rejects_adapted_rows_and_wrong_offsets(tmp_path):
    path = tmp_path / "sample.json"
    path.write_text('[{"contract_id":"adapted"}]')
    with pytest.raises(ValueError, match="original CUAD"):
        cuad_source.load_original(path)
    native_fixture(path)
    payload = json.loads(path.read_text())
    payload["data"][0]["paragraphs"][0]["qas"][0]["answers"][0]["answer_start"] += 1
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="offset mismatch"):
        cuad_source.load_original(path)


def test_invalid_local_cuad_keeps_previous_output(tmp_path):
    path = tmp_path / "sample.json"
    native_fixture(path)
    dest = tmp_path / "cuad.ttl"
    assert main(["cuad", "--source-json", str(path), "--out", str(tmp_path)]) == 1
    assert not dest.exists()
    dest.write_text("# earlier artifact\n")
    assert main(["cuad", "--source-json", str(path), "--out", str(tmp_path)]) == 1
    assert dest.read_text() == "# earlier artifact\n"


def submissions():
    return {"name": "Orion Research Corporation", "tickers": ["ORION"], "sic": "4213",
            "sicDescription": "Trucking", "filings": {"recent": {
                "form": ["10-K/A", "10-K", "10-K"], "filingDate": ["2026-02-01", "2026-01-10", "2025-11-01"],
                "accessionNumber": ["0000320193-26-000001", "0000320193-26-000002", ACCESSION],
                "reportDate": ["2025-09-30"] * 3, "primaryDocument": ["unused.htm", "future.htm", "report.htm"],
            }}}


def client_factory(tmp_path, handler, sleep=lambda _: None):
    return SECClient(tmp_path, user_agent="Offline fixture contact@example.test",
                     transport=httpx.MockTransport(handler), sleep=sleep)


def test_edgar_cli_caches_sources_and_writes_actual_parsed_graph(tmp_path):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        assert request.headers["User-Agent"] == "Offline fixture contact@example.test"
        if str(request.url) == SUBMISSIONS:
            return httpx.Response(200, json=submissions())
        assert str(request.url) == PRIMARY
        return httpx.Response(200, content=HTML)

    args = ["edgar", "--cik", CIK, "--as-of", "2025-12-01", "--out", str(tmp_path),
            "--cache-dir", str(tmp_path / "cache")]
    assert main(args, sec_factory=lambda path: client_factory(path, handler)) == 0
    assert main(args, sec_factory=lambda path: client_factory(path, handler)) == 0
    assert calls == [SUBMISSIONS, PRIMARY]
    graph = Graph().parse(tmp_path / "edgar.ttl")
    filing = CTX[f"Filing/{ACCESSION}"]
    assert graph.value(filing, PROV.hadPrimarySource) == URIRef(PRIMARY)
    company = graph.value(filing, CTX.filedBy)
    assert graph.value(company, CTX.cik) == Literal("0000320193")
    assert graph.value(company, CTX.ticker) == Literal("ORION")
    assert str(graph.value(filing, CTX.reportingPeriodEnd)) == "2025-09-30"
    sections = {str(graph.value(section, CTX.sectionItem)): section for section in graph.objects(filing, CTX.hasSection)}
    assert {"1", "1A", "7", "8"} <= sections.keys()
    assert "Contoso Labs" in str(graph.value(sections["1"], CTX.sourceText))
    assert any(graph.objects(sections["1"], CTX.mentionsNamedEntity))
    assert len(list(graph.objects(sections["1A"], CTX.hasRiskFactor))) == 2
    assert "Unrelated narrative" not in str(graph.value(sections["7"], CTX.sourceText))
    [financial] = graph.objects(filing, CTX.hasFinancialFact)
    evidence = json.loads(str(graph.value(financial, CTX.financialEvidence)))
    assert (evidence["value"], evidence["scale"], evidence["period"]["enddate"]) == ("123", "6", "2025-09-30")


def test_corpus_manifest_retries_sharing_violation(tmp_path, monkeypatch):
    replace = serializer.os.replace
    interrupted = []

    def busy_once(staged, target):
        if target.name == "edgar-manifest.json" and target.exists() and not interrupted:
            interrupted.append(staged)
            assert json.loads(target.read_text(encoding="utf-8"))["documents"] == []
            error = PermissionError("temporary sharing violation")
            error.winerror = 32
            raise error
        return replace(staged, target)

    monkeypatch.setattr(serializer.os, "replace", busy_once)
    def handler(request):
        return httpx.Response(200, json=submissions()) if str(request.url) == SUBMISSIONS else httpx.Response(
            200, content=HTML)

    args = ["edgar", "--cik", CIK, "--as-of", "2025-12-01", "--out", str(tmp_path),
            "--cache-dir", str(tmp_path / "cache")]
    assert main(args, sec_factory=lambda path: client_factory(path, handler)) == 0
    assert len(interrupted) == 1
    manifest = json.loads((tmp_path / "edgar-manifest.json").read_text(encoding="utf-8"))
    assert manifest["verified"]
    assert manifest["output"]["documents"] == 1
    assert not list(tmp_path.glob("edgar-manifest-*.tmp"))


def test_edgar_rate_limit_backoff_and_abort(tmp_path):
    delays, errors = [], iter((httpx.Response(429, headers={"Retry-After": "2"}),
                              httpx.Response(429, headers={"Retry-After": "180"})))
    with client_factory(tmp_path, lambda _: next(errors), delays.append) as client:
        with pytest.raises(EdgarRateLimited, match="429"):
            client.fetch(CIK)
    assert 2 in delays and all(delay < 60 for delay in delays)
    assert not list(tmp_path.rglob("*.json"))


def test_edgar_stops_batch_on_access_block(tmp_path, capsys):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(403)

    args = ["edgar", "--cik", CIK, "--cik", "789019", "--out", str(tmp_path),
            "--cache-dir", str(tmp_path / "cache")]
    assert main(args, sec_factory=lambda path: client_factory(path, handler)) == 1
    assert len(requests) == 1 and "HTTP 403" in capsys.readouterr().err
    assert not (tmp_path / "edgar.ttl").exists()


def test_edgar_network_retry_then_missing_filing_and_no_output(tmp_path):
    attempts = []

    def handler(request):
        attempts.append(request)
        if len(attempts) == 1:
            raise httpx.ReadTimeout("fixture timeout")
        return httpx.Response(200, json=submissions())

    result = main(["edgar", "--cik", CIK, "--as-of", "1990-01-01", "--out", str(tmp_path),
                   "--cache-dir", str(tmp_path / "cache")],
                  sec_factory=lambda path: client_factory(path, handler))
    assert result == 1 and len(attempts) == 2
    assert not (tmp_path / "edgar.ttl").exists()


def test_edgar_requires_contact_identity_and_reports_primary_404(tmp_path, monkeypatch):
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    with pytest.raises(EdgarSourceError, match="SEC_USER_AGENT"):
        SECClient(tmp_path)

    def handler(request):
        if str(request.url) == SUBMISSIONS:
            return httpx.Response(200, json=submissions())
        return httpx.Response(404)

    with client_factory(tmp_path, handler) as client:
        with pytest.raises(EdgarSourceError, match="404"):
            client.fetch(CIK, as_of="2025-12-01")
    assert not list(tmp_path.rglob("*.htm"))


def test_edgar_rejects_unrelated_primary_document(tmp_path):
    def handler(request):
        if str(request.url) == SUBMISSIONS:
            return httpx.Response(200, json=submissions())
        return httpx.Response(200, content=b"<html><body>Unrelated " + (b"text " * 30) + b"</body></html>")

    with client_factory(tmp_path, handler) as client:
        [record] = client.fetch(CIK, as_of="2025-12-01")
    with pytest.raises(ValueError, match="no substantive"):
        edgar.extract_sec_filing(record)


def test_edgartools_recovers_a_filing_heading_without_an_item_number(tmp_path, monkeypatch):
    monkeypatch.setenv("EDGAR_LOCAL_DATA_DIR", str(tmp_path / "edgartools"))
    content = b"""<html><body><h1>FORM 10-K</h1><h2>PART II</h2>
    <h3>Management's Discussion and Analysis</h3>
    <p>Management reported higher expenses this period after upgrading two distribution facilities.</p>
    </body></html>"""
    recovered, errors = edgar._recover_html_items(content, {"7"})
    assert not errors
    assert "upgrading two distribution facilities" in recovered["7"]["text"]
    assert recovered["7"]["method"] == "edgartools-section"

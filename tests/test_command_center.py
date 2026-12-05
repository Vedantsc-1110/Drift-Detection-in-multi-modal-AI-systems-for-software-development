"""Command Center data contracts and an opt-in browser workflow over a real local API."""

import os
import socket
import threading
import time

from fastapi.testclient import TestClient
import pytest
from rdflib import Graph
import uvicorn

from contextgraph.contract_api import create_app
from contextgraph.contract_store import ContractStore
from contextgraph.drift.registry import ContextRegistry
from scripts.demo_drift_orchestration import run_demo


def test_sources_are_scoped_to_graph_and_configured_root(tmp_path):
    root = tmp_path / "sources"
    root.mkdir()
    (root / "Service.java").write_text("class Service {}", encoding="utf-8")
    (root / "contract.pdf").write_bytes(b"%PDF-1.7\n")
    (tmp_path / "outside.txt").write_text("unindexed local file", encoding="utf-8")
    graph = Graph().parse(data="""
        @prefix ctx: <http://context.example.org/> .
        @prefix prov: <http://www.w3.org/ns/prov#> .
        @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
        ctx:service a ctx:Service ; ctx:definedIn <file:///Service.java> ;
          ctx:invokesService ctx:dependent ; rdfs:label "Registered service" .
        ctx:dependent a ctx:Service ; ctx:definedIn <file:///Deleted.java> .
        ctx:document a ctx:Document ; prov:hadPrimarySource <https://example.com/contract.pdf> ;
          ctx:sourceText "Evidence retained in the graph" .
        ctx:blocked a ctx:Document ; prov:hadPrimarySource <file:///%2E%2E/outside.txt> .
        ctx:localDocument a ctx:Document ; prov:hadPrimarySource <file:///contract.pdf> .
    """, format="turtle")
    store = ContractStore(tmp_path / "quads")
    try:
        store.load_graph(graph, "urn:ofbiz_structural")
        with TestClient(create_app(store, source_root=root)) as api:
            assert api.get("/").url.path == "/command-center"
            listing = api.get("/workbench/sources", params={"search": ".java", "limit": 1}).json()
            assert len(listing["sources"]) == 1 and listing["next_offset"] == 1
            source = api.get("/workbench/source", params={"source": "file:///Service.java"}).json()
            assert source["working_copy"]["text"] == "class Service {}"
            assert source["subjects"][0]["label"] == "Registered service"
            doc = api.get("/workbench/source", params={"source": "https://example.com/contract.pdf"}).json()
            assert doc["excerpt"] == "Evidence retained in the graph"
            assert doc["working_copy"] is None
            registered = api.get("/workbench/source", params={"source": "file:///contract.pdf"}).json()
            assert registered["document_download"]
            download = api.get("/workbench/document", params={"source": "file:///contract.pdf"})
            assert download.content == b"%PDF-1.7\n"
            assert download.headers["content-disposition"].startswith("attachment;")
            assert api.get("/workbench/document", params={"source": "file:///outside.pdf"}).status_code == 404
            denied = api.get("/workbench/source", params={"source": "file:///%2E%2E/outside.txt"}).json()
            assert denied["working_copy"] is None
            assert api.get("/workbench/source", params={"source": "file:///outside.txt"}).status_code == 404
            assert api.get("/workbench/source", params={"source": "file:///Service.java",
                                                       "graph": "urn:airflow"}).status_code == 404
            path = "/workbench/neighborhood"
            center = "http://context.example.org/dependent"
            result = api.get(path, params={"uri": center}).json()
            assert len(result["nodes"]) == 2
            assert result["edges"][0]["to"] == center
            assert api.get(path, params={"uri": "x:> }"}).status_code == 400
            evaluation = api.get("/workbench/evaluation").json()
            assert evaluation["available"] is False
            assert evaluation["results_url"].endswith("/tree/main/evaluation/final-research")
    finally:
        store.close()


def _start_server(app):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            return server, thread, f"http://127.0.0.1:{port}"
        time.sleep(.02)
    server.should_exit = True
    thread.join(5)
    raise RuntimeError("The local browser-test server did not start")


@pytest.mark.skipif(os.environ.get("RUN_BROWSER_TESTS") != "1", reason="Opt in with RUN_BROWSER_TESTS=1")
def test_command_center_browser_with_git_demo(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    folder = tmp_path / "workspace"
    run_demo(folder)
    store = ContractStore(folder / "quads")
    app = create_app(store, context_registry=ContextRegistry(store), source_root=folder / "source")
    server, thread, url = _start_server(app)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel=os.environ.get("PLAYWRIGHT_CHANNEL", "msedge"))
            page = browser.new_page(viewport={"width": 1440, "height": 980})
            page.add_init_script("""
                window.dependencyLabelsDrawn = 0;
                const drawText = CanvasRenderingContext2D.prototype.fillText;
                CanvasRenderingContext2D.prototype.fillText = function (text, ...args) {
                    if (text === "depends on") window.dependencyLabelsDrawn++;
                    return drawText.call(this, text, ...args);
                };
            """)
            problems = []
            page.on("pageerror", lambda problem: problems.append(str(problem)))
            page.goto(url)
            expect(page.get_by_role("heading", name="Context Drift Command Center")).to_be_visible()
            expect(page.get_by_text("Recorded workspace")).to_be_visible()
            expect(page.locator(".graph canvas")).to_be_visible()
            if screenshot := os.environ.get("CONTEXTGRAPH_UI_SCREENSHOT"):
                page.screenshot(path=screenshot, full_page=True)
            page.get_by_role("link", name="Source Explorer").click()
            page.get_by_role("button", name="Payment.java", exact=False).first.click()
            expect(page.get_by_role("heading", name="Working-copy preview")).to_be_visible()
            page.get_by_role("link", name="Extraction Studio").click()
            expect(page.get_by_role("heading", name="Extracted entities")).to_be_visible()
            page.get_by_role("link", name="Knowledge Graph", exact=True).click()
            expect(page.locator(".graph canvas")).to_be_visible()
            labels = page.get_by_role("button", name="Relationship labels")
            expect(labels).to_have_attribute("aria-pressed", "true")
            page.wait_for_function("window.dependencyLabelsDrawn > 0")
            labels.click()
            expect(labels).to_have_attribute("aria-pressed", "false")
            labels.click()
            expect(labels).to_have_attribute("aria-pressed", "true")
            select = page.get_by_label("Focus on related neighbors")
            option = select.locator("option").nth(1).get_attribute("value")
            select.select_option(option)
            page.get_by_role("button", name="Focus neighborhood").click()
            expect(page.locator(".graph canvas")).to_be_visible()
            page.get_by_role("link", name="Agent Monitoring").click()
            expect(page.get_by_role("heading", name="Checkpoints")).to_be_visible()
            page.get_by_role("link", name="View impact analysis").click()
            expect(page.get_by_role("heading", name="Impact Analysis", exact=True)).to_be_visible()
            expect(page.get_by_role("button", name="A · Unaffected", exact=True)).to_have_attribute("aria-pressed", "true")
            page.get_by_role("link", name="Drift Detection", exact=True).click()
            expect(page.get_by_role("heading", name="Before and after")).to_be_visible()
            page.get_by_role("button", name="Compare versions").click()
            expect(page.get_by_text("Changed values", exact=True).first).to_be_visible()
            page.get_by_role("link", name="Follow dependencies").click()
            expect(page.locator(".graph canvas")).to_be_visible()
            page.get_by_role("link", name="Review remediation").click()
            expect(page.get_by_text("Acknowledgment", exact=True)).to_be_visible()
            journal_url = url + "/context/events?limit=30"
            original_events = page.request.get(journal_url).json()
            preview = page.get_by_role("textbox", name="Prompt preview")
            expect(preview).to_be_visible()
            assert preview.input_value().startswith("RE-PLAN")
            page.get_by_role("button", name="C · Affected", exact=True).click()
            expect(preview).to_be_visible()
            prompt = preview.input_value()
            assert prompt.startswith("RE-BRIEF")
            assert all(term in prompt for term in ("PaymentResult", "TransactionResult", "Payment.java"))
            page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=url)
            page.get_by_role("button", name="Copy prompt", exact=True).click()
            expect(page.get_by_text("Prompt copied.", exact=True)).to_be_visible()
            assert page.evaluate("navigator.clipboard.readText()").splitlines() == prompt.splitlines()
            page.evaluate("""Object.defineProperty(navigator, 'clipboard', {
                value: {writeText: () => Promise.reject(new Error('Clipboard blocked'))}
            })""")
            page.get_by_role("button", name="Copy prompt", exact=True).click()
            expect(page.get_by_text("Clipboard access is unavailable.", exact=False)).to_be_visible()
            assert preview.evaluate("node => node.selectionStart === 0 && node.selectionEnd === node.value.length")
            assert page.request.get(journal_url).json() == original_events
            page.get_by_role("link", name="Event Timeline", exact=True).click()
            expect(page.get_by_role("button", name="Flow chart")).to_have_attribute("aria-pressed", "true")
            expect(page.locator(".flow-stage")).to_have_count(5)
            expect(page.get_by_role("heading", name="Validation & publication")).to_be_visible()
            page.locator(".flow-event").filter(has_text="Version published").first.click()
            expect(page.get_by_role("dialog")).to_be_visible()
            page.get_by_role("button", name="Close inspector").click()
            page.get_by_role("button", name="Chronological list").click()
            expect(page.locator(".flow-stage")).to_have_count(0)
            page.get_by_label("Event type").select_option("assessment")
            page.get_by_role("button", name="Assessment", exact=False).first.click()
            expect(page.get_by_role("link", name="Open assessment")).to_be_visible()
            page.get_by_role("button", name="Close inspector").click()
            page.get_by_role("link", name="Evaluation", exact=True).click()
            expect(page.get_by_role("link", name="Open published research results")).to_be_visible()
            assert not problems, problems

            page.set_viewport_size({"width": 390, "height": 840})
            page.get_by_role("button", name="Toggle navigation").click()
            page.get_by_role("link", name="Overview", exact=True).click()
            expect(page.get_by_role("heading", name="Context Drift Command Center")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth") <= 390
            browser.close()
    finally:
        server.should_exit = True
        thread.join(10)
        store.close()


@pytest.mark.skipif(os.environ.get("RUN_BROWSER_TESTS") != "1", reason="Opt in with RUN_BROWSER_TESTS=1")
def test_command_center_fixture_has_no_simulated_agent_activity(tmp_path):
    from pathlib import Path

    from playwright.sync_api import expect, sync_playwright

    from serve_contract_api import load_data

    store = ContractStore(tmp_path / "quads")
    fixtures = Path(__file__).parent / "fixtures" / "contract" / "api"
    load_data(store, fixtures, bulk=True)
    server, thread, url = _start_server(create_app(store, data_info={"mode": "demo"}))
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel=os.environ.get("PLAYWRIGHT_CHANNEL", "msedge"))
            page = browser.new_page(viewport={"width": 390, "height": 840})
            page.goto(url)
            expect(page.get_by_text("Fixture demo", exact=True)).to_be_visible()
            expect(page.get_by_text("It has no recorded agent activity.", exact=False)).to_be_visible()
            page.get_by_role("button", name="Toggle navigation").click()
            page.get_by_role("link", name="Knowledge Graph", exact=True).click()
            expect(page.locator(".graph canvas")).to_be_visible()
            page.get_by_text("Entity directory", exact=True).click()
            page.get_by_role("button", name="findOrders", exact=True).click()
            expect(page.get_by_role("dialog")).to_be_visible()
            expect(page.get_by_text("Entity type", exact=True)).to_be_visible()
            browser.close()
    finally:
        server.should_exit = True
        thread.join(10)
        store.close()

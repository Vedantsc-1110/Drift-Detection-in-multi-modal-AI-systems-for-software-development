"""Opt-in Playwright tests with the real browser, FastAPI socket and SQLite SSE."""

import os
from contextlib import contextmanager
import socket
import threading
import time

import pytest
import uvicorn
from rdflib import Literal
from rdflib.namespace import RDF, RDFS

from contextgraph.assertions import CTX
from contextgraph.contract_api import create_app
from contextgraph.drift.drift_pipeline import run_agents
from test_monitoring_api import runtime  # noqa: F401
from test_integrated_sources import integrated_context  # noqa: F401

pytestmark = pytest.mark.skipif(os.environ.get("RUN_BROWSER_TESTS") != "1",
                                reason="Opt in with RUN_BROWSER_TESTS=1; requires Playwright and a browser")


@contextmanager
def serve_live(app):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app,
                                               log_level="error", timeout_graceful_shutdown=2))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 5
            while not server.started and thread.is_alive() and time.monotonic() < deadline:
                time.sleep(.025)
            assert server.started, "local test server did not start"
            yield f"http://127.0.0.1:{sock.getsockname()[1]}"
        finally:
            server.should_exit = True
            thread.join(timeout=5)
            assert not thread.is_alive()


@pytest.fixture
def live(runtime):
    store, registry, demo, _ = runtime
    with serve_live(create_app(store, context_registry=registry)) as url:
        yield url, registry, demo


@pytest.fixture
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        instance = playwright.chromium.launch(channel=os.environ.get("PLAYWRIGHT_CHANNEL", "msedge"), headless=True)
        yield instance
        instance.close()


def test_monitoring_agent_drift_version_and_mobile(browser, live):
    from playwright.sync_api import expect

    url, _, demo = live
    page = browser.new_page(viewport={"width": 390, "height": 844}, reduced_motion="reduce")
    page.goto(url + "/dashboard")
    expect(page.locator("#monitorVersion")).to_have_text(demo["manifest"])
    expect(page.locator("#monitorAgents")).to_have_text("3")
    agent = page.get_by_role("button", name="Agent B · Checkout", exact=True)
    agent.focus()
    agent.press("Enter")
    expect(page.locator("#agentDetails")).to_contain_text("Recent drift history")
    expect(page.locator("#agentDetails")).to_contain_text("Snapshot completeness")
    page.get_by_role("button", name="View snapshot in graph").click()
    expect(page.locator("#graphFilter")).to_have_value("urn:agent:B:checkpoint_1")
    expect(page.locator("#graph canvas")).to_have_count(1)
    page.locator("#driftList").get_by_role("button", name="B ·", exact=False).click()
    expect(page.locator("#driftDetails")).to_contain_text("Code Drift")
    expect(page.locator("#remediationDetails")).to_contain_text(demo["agents"]["B"]["remediation"])
    page.get_by_text("Context patch (JSON)", exact=True).click()
    expect(page.locator("#remediationDetails pre").last).to_contain_text(demo["agents"]["B"]["patch"]["patch_id"])
    page.locator("#compareVersions").click()
    expect(page.locator("#versionDiff")).to_contain_text("TransactionResult")
    assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")
    page.close()


def test_real_sse_reconnect_live_graph_and_untrusted_text(browser, live):
    from playwright.sync_api import expect

    url, registry, demo = live
    page = browser.new_page(viewport={"width": 1440, "height": 950})
    seen = []

    def interrupt_once(route):
        seen.append(route.request.url)
        if len(seen) == 1:
            route.abort()
        else:
            route.continue_()

    page.route("**/context/stream?*", interrupt_once)
    page.goto(url + "/dashboard")
    expect(page.locator("#streamStatus")).to_contain_text("Reconnecting")
    page.get_by_role("button", name="Retry monitoring").click()
    expect(page.locator("#streamStatus")).to_contain_text("Connected")
    assert len(seen) >= 2
    last_received = registry.events.read(limit=1)[0]["id"]
    payload = '<img src="/injected-monitoring-test" onerror="window.injected = true">'
    project = registry.register_project("browser", "Browser verification")
    registry.register_agent("browser", payload, "Tester", project=project, task="urn:test:browser-task")
    changed = registry.graph("urn:ground_truth")
    changed.add((CTX.browserTask, RDF.type, CTX.Task))
    changed.add((CTX.browserTask, RDFS.label, Literal("New live graph task")))
    registry.publish_ground_truth(changed, "browser-next")
    run_agents(registry)

    expect(page.locator("#monitorVersion")).to_have_text("browser-next", timeout=10000)
    expect(page.locator("#eventList")).to_contain_text("agent registered")
    expect(page.get_by_role("button", name=payload + " · Tester", exact=True)).to_be_visible()
    assert page.locator('img[src="/injected-monitoring-test"]').count() == 0
    assert page.evaluate("window.injected") is None
    expect(page.locator("#nodelist")).to_contain_text("New live graph task")
    expect(page.locator("#graph canvas")).to_have_count(1)
    assert page.locator("#monitorVersion").inner_text() != demo["manifest"]

    import httpx
    with httpx.stream("GET", url + "/context/stream?after=0",
                      headers={"Last-Event-ID": str(last_received)}, timeout=3) as response:
        assert response.status_code == 200
        new_id = next(line for line in response.iter_lines() if line.startswith("id:"))
        assert int(new_id.split()[1]) == last_received + 1
    page.close()


def test_document_commit_flows_to_live_remediation(browser, integrated_context):
    from playwright.sync_api import expect

    engine, store, write_document, commit, _, _, baseline = integrated_context
    app = create_app(store, context_registry=engine.registry, orchestrator=engine)
    with serve_live(app) as url:
        page = browser.new_page()
        try:
            page.goto(url + "/dashboard")
            expect(page.locator("#monitorVersion")).to_have_text(baseline["version_id"])
            expect(page.locator("#streamStatus")).to_contain_text("Connected")
            write_document(45)
            change = commit("Update retention policy")
            assert page.request.post(url + "/context/orchestrate").ok
            expect(page.locator("#monitorVersion")).to_have_text("git-" + change.hexsha)
            expect(page.locator("#monitorActive")).to_have_text("1")
            page.locator("#driftList").get_by_role("button", name="review · Spec Drift", exact=False).click()
            expect(page.locator("#remediationDetails")).to_contain_text("RE-PLAN")
            page.get_by_text("Context patch (JSON)", exact=True).click()
            expect(page.locator("#remediationDetails pre").last).to_contain_text("45 days")
            page.get_by_role("button", name="Load validation results").click()
            expect(page.locator("#validationDetails")).to_contain_text("Conforms")
        finally:
            page.close()

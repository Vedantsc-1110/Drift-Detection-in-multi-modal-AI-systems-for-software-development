"""Regression coverage for GitHub import, isolation, and the browser workflow."""

import base64
import json
import os
import subprocess
import time

from fastapi.testclient import TestClient
from git import Actor, Repo
import pytest
from rdflib import Graph

from contextgraph.contract_api import create_app
from contextgraph.contract_store import ContractStore
from contextgraph.project_import import MIB, ImportLimits, ProjectImports, _fetch, attach_imports, github_repository

from tests.test_command_center import _start_server


@pytest.mark.parametrize("url", [
    "http://github.com/acme/project", "https://github.com.evil.test/acme/project",
    "https://token@github.com/acme/project", "https://github.com:443/acme/project",
    "https://github.com/a/../project", "https://github.com/a/%2e%2e",
    "https://github.com/a/b?ref=main", "https://github.com/a/b/tree/main",
    "file:///C:/repo", "https://github.com/a/b.git.git/extra",
])
def test_import_rejects_urls_outside_public_github_repository_form(url):
    with pytest.raises(ValueError, match="GitHub"):
        github_repository(url)


def test_import_accepts_canonical_repository_variants():
    assert github_repository(" https://GitHub.com/ExampleOrg/Sample_Repo.git/ ") == (
        "https://github.com/ExampleOrg/Sample_Repo", "ExampleOrg/Sample_Repo")


def test_import_limits_apply_before_checkout_and_report_actual_sizes(tmp_path, monkeypatch):
    inventory = (f"100644 blob a {2 * MIB}\tlarge.dat\0"
                 f"100644 blob b {MIB}\tsecond.dat\0").encode()
    commands = []

    def run(args, **kwargs):
        command = args[args.index("core.symlinks=false") + 1]
        commands.append(command)
        return subprocess.CompletedProcess(args, 0, stdout=inventory if command == "ls-tree" else b"")

    monkeypatch.setattr(subprocess, "run", run)
    url = "https://github.com/example/payment"
    with pytest.raises(ValueError) as failure:
        _fetch(url, tmp_path / "source", limits=ImportLimits(1, 2, 1))
    assert "2 entries exceeds 1" in str(failure.value)
    assert "3.00 MiB total exceeds 2 MiB" in str(failure.value)
    assert "largest file is 2.00 MiB, over 1 MiB" in str(failure.value)
    assert commands == ["clone", "ls-tree"]
    assert _fetch(url, tmp_path / "source", limits=ImportLimits(2, 3, 2)) == 2
    assert commands[-1] == "checkout"


def _fixture_fetch(url, destination):
    assert url == "https://github.com/example/payment"
    origin = destination.with_name("test-remote")
    repo = Repo.init(origin, mkdir=True)
    actor = Actor("Test fixture", "fixture@example.test")
    (origin / "payment.py").write_text("enabled = True\n", encoding="utf-8", newline="\n")
    repo.index.add(["payment.py"])
    repo.index.commit("Initial baseline", author=actor, committer=actor)
    (origin / "payment.py").write_text("import audit\n", encoding="utf-8", newline="\n")
    (origin / "audit.py").write_text("enabled = True\n", encoding="utf-8")
    (origin / "index.ts").write_text("export {mode} from './settings.js';\n", encoding="utf-8")
    (origin / "settings.ts").write_text("export const mode = 'test';\n", encoding="utf-8")
    repo.index.add(["payment.py", "audit.py", "index.ts", "settings.ts"])
    repo.index.commit("Add supported source files", author=actor, committer=actor)
    with Repo.clone_from(origin.as_uri(), destination, depth=1) as cloned:
        assert cloned.git.rev_parse("--is-shallow-repository") == "true"
    return 4


@pytest.fixture
def imported_app(tmp_path):
    base = ContractStore(tmp_path / "base")
    base.load_graph(Graph().parse(data="""
      @prefix ctx: <http://context.example.org/> .
      ctx:ExistingFixture a ctx:Service .
    """, format="turtle"), "urn:ofbiz_structural")
    manager = ProjectImports(tmp_path / "imports", create_app, fetch=_fixture_fetch)
    app = create_app(base, data_info={"mode": "demo"})
    attach_imports(app, manager)
    try:
        yield app, manager
    finally:
        manager.close()
        base.close()


def _wait(api, identifier):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        job = api.get("/workbench/imports/" + identifier).json()
        if job["status"] in {"ready", "failed"}:
            return job
        time.sleep(.05)
    pytest.fail("Import job did not finish")


def test_import_publishes_graph_in_separate_persistent_workspace(imported_app, tmp_path):
    app, manager = imported_app
    body = {"url": "https://github.com/example/payment.git"}
    with TestClient(app) as api:
        assert api.post("/workbench/imports", headers={"Origin": "https://example.test"}, json=body).status_code == 403
        assert api.post("/workbench/imports", json={"url": "https://example.net/example/payment"}).status_code == 400
        request = api.post("/workbench/imports", json=body)
        assert request.status_code == 202
        job = _wait(api, request.json()["id"])
        assert job["status"] == "ready", job
        assert job["sources_processed"] == 4
        prefix = job["workspace"].removesuffix("/command-center")
        assert api.get(prefix + "/command-center").status_code == 200
        schema = api.get(prefix + "/openapi.json").json()["paths"]
        assert "post" in schema["/workbench/tracked-agents"]
        assert "post" in schema["/workbench/check-project-updates"]
        assert api.get(prefix + "/graph/summary").json()["mode"] == "github"
        graph = api.get(prefix + "/graph/nodes").json()
        assert any(edge["label"] == "dependsOn" and edge["from"].endswith("/payment.py")
                   and edge["to"].endswith("/audit.py") for edge in graph["edges"]), graph
        assert any(node["label"] == "index.ts" for node in graph["nodes"])
        source_node = next(node for node in graph["nodes"] if node["label"] == "index.ts")
        target_node = next(node for node in graph["nodes"] if node["label"] == "settings.ts")
        edge = next(edge for edge in graph["edges"] if edge["from"] == source_node["id"]
                    and edge["to"] == target_node["id"])
        assert edge["displayLabel"] == "re-exports mode"
        witnesses = api.get(prefix + "/assertions", params={
            "subject": source_node["id"], "predicate": edge["predicate"], "object": target_node["id"]
        }).json()["assertions"]
        assert any(w["source"] == "file:///index.ts" and w["line"] == "1"
                   and w["relationshipLabel"] == edge["displayLabel"] for w in witnesses)
        neighborhood = api.get(prefix + "/workbench/neighborhood", params={"uri": source_node["id"]}).json()
        assert edge in neighborhood["edges"]
        assert not any(node["id"].endswith("ExistingFixture") for node in graph["nodes"])
        assert api.get("/graph/summary").json()["mode"] == "demo"
        original_nodes = api.get("/graph/nodes").json()["nodes"]
        assert len(original_nodes) == 1 and original_nodes[0]["id"].endswith("ExistingFixture")
        source = api.get(prefix + "/workbench/source", params={"source": "file:///payment.py"}).json()
        assert source["working_copy"]["text"].splitlines() == ["import audit"]
        assert api.get("/workbench/imports").json()["imports"][0]["version"] == job["version"]
    manager.close()
    reopened = ProjectImports(tmp_path / "imports", create_app, fetch=_fixture_fetch)
    try:
        assert reopened.status(job["id"])["workspace"] == job["workspace"]
        assert reopened.open(job["id"]) is not None
    finally:
        reopened.close()


def test_import_shows_fetch_failure_without_creating_workspace(imported_app):
    app, manager = imported_app

    def failed_fetch(*_):
        raise ValueError("Repository is unavailable.")

    manager.fetch = failed_fetch
    with TestClient(app) as api:
        response = api.post("/workbench/imports", json={"url": "https://github.com/example/payment"})
        job = _wait(api, response.json()["id"])
        assert job["status"] == "failed" and job["error"] == "Repository is unavailable."
        assert api.get(f"/projects/{job['id']}/command-center").status_code == 404
        assert api.get("/graph/summary").json()["mode"] == "demo"


def test_imported_project_generates_its_own_remediation_after_update(imported_app, tmp_path):
    app, manager = imported_app
    remote = tmp_path / "logistics"
    actor = Actor("Release test", "release@example.test")
    filename = "Dispatch.java"
    with Repo.init(remote, mkdir=True) as repo:
        source = remote / filename

        def commit(result):
            source.write_text(f"public class Dispatch {{ public {result} dispatch() {{ return null; }} }}",
                              encoding="utf-8")
            repo.index.add([filename])
            repo.index.commit("Update dispatch contract", author=actor, committer=actor)

        commit("DeliveryQuote")

        def fetch(_url, destination):
            with Repo.clone_from(remote.as_uri(), destination, depth=1):
                return 1

        def fetch_update(_url, destination):
            with Repo(destination) as clone:
                clone.git.fetch("--depth=33", remote.as_uri(), "HEAD")

        manager.fetch = fetch
        manager.fetch_update = fetch_update
        with TestClient(app) as api:
            response = api.post("/workbench/imports", json={"url": "https://github.com/example/logistics"})
            job = _wait(api, response.json()["id"])
            assert job["status"] == "ready", job
            prefix = job["workspace"].removesuffix("/command-center")
            policy = {"query": """
                SELECT ?method WHERE {
                  GRAPH <urn:ground_truth> {
                    ?method <http://context.example.org/returnType> "DeliveryQuote"
                  }
                }
            """}
            rows = api.post(prefix + "/sparql", json=policy).json()["rows"]
            assert len(rows) == 1
            agent = {"agent_id": "routing-reporter", "name": "Routing reporter", "role": "Track dispatch contract",
                     "dependency": rows[0]["method"], "baseline": job["version"]}
            register = prefix + "/workbench/tracked-agents"
            assert api.post(register, json=agent, headers={"Origin": "https://example.test"}).status_code == 403
            assert api.post(register, json={**agent, "baseline": "stale"}).status_code == 409
            assert api.post(register, json={**agent, "dependency": "urn:missing"}).status_code == 400
            registered = api.post(register, json=agent)
            assert registered.status_code == 201, registered.text
            assert registered.json()["checkpoint"]["version"] == job["version"]
            assert api.post(register, json=agent).status_code == 409
            assert api.get("/context/agents/routing-reporter").status_code == 404

            commit("RoutingDecision")
            updates = prefix + "/workbench/check-project-updates"
            assert api.post(updates, headers={"Origin": "https://example.test"}).status_code == 403
            workspace = manager.directory / job["id"] / "source"
            (workspace / "local-notes.md").write_text("Keep these local notes", encoding="utf-8")
            blocked = api.post(updates)
            assert blocked.status_code == 409 and "local changes" in blocked.json()["detail"]
            assert (workspace / "local-notes.md").read_text(encoding="utf-8") == "Keep these local notes"
            assert api.get(prefix + "/context/overview").json()["version"]["version"] == job["version"]
            (workspace / "local-notes.md").unlink()
            refreshed = api.post(updates)
            assert refreshed.status_code == 200, refreshed.text
            assert refreshed.json()["version"] != job["version"]
            history = api.get(prefix + "/context/drift").json()["assessments"]
            event = history[0]["id"]
            assert api.get(prefix + "/context/agents/routing-reporter").json()["agent"]["checkpoint"]["version"] == job["version"]
            patch = api.get(f"{prefix}/context/drift/{event}/agents/routing-reporter/remediation").json()
            assert patch["action"] == "RE-PLAN", patch
            for expected in ("routing-reporter", "DeliveryQuote", "RoutingDecision", "Dispatch.java",
                             job["version"], refreshed.json()["version"]):
                assert expected in patch["prompt"]
            assert api.post(updates).json()["duplicate"]
            assert api.get(prefix + "/context/drift").json()["assessments"] == history


@pytest.mark.skipif(os.getenv("RUN_BROWSER_TESTS") != "1", reason="Opt in with RUN_BROWSER_TESTS=1")
def test_import_form_opens_the_generated_graph(imported_app):
    from playwright.sync_api import expect, sync_playwright

    app, _ = imported_app
    server, thread, base = _start_server(app)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel=os.environ.get("PLAYWRIGHT_CHANNEL", "msedge"))
            page = browser.new_page()
            page.goto(base + "/command-center")
            page.get_by_role("link", name="Import project", exact=True).click()
            page.get_by_label("Public GitHub repository URL").fill("https://github.com/example/payment")
            page.get_by_role("button", name="Generate knowledge graph").click()
            expect(page.get_by_text("GitHub workspace", exact=True)).to_be_visible(timeout=40000)
            expect(page.get_by_role("heading", name="Knowledge Graph", exact=True)).to_be_visible()
            assert "/projects/" in page.url and page.url.endswith("#graph")
            expect(page.locator(".graph canvas")).to_be_visible()
            page.get_by_text("Entity directory", exact=True).click()
            page.get_by_role("button", name="payment.py", exact=True).click()
            page.get_by_role("link", name="Track as agent dependency").click()
            expect(page.get_by_label("Dependency entity URI")).to_have_value(
                "http://context.example.org/CodeModule/payment.py")
            page.get_by_label("Agent ID", exact=True).fill("payment-reviewer")
            page.get_by_label("Agent name", exact=True).fill("Payment reviewer")
            page.get_by_label("Role or task", exact=True).fill("Review payment imports")
            page.get_by_role("button", name="Register agent and save baseline").click()
            expect(page.get_by_role("heading", name="Payment reviewer", exact=True)).to_be_visible()
            expect(page.get_by_role("button", name="Check GitHub for changes")).to_be_visible()
            page.get_by_role("link", name="View impact analysis").click()
            expect(page.get_by_role("heading", name="Tracked dependency baseline")).to_be_visible()
            expect(page.get_by_text("No change assessment has been recorded", exact=False)).to_be_visible()
            expect(page.get_by_role("link", name="Explore baseline graph")).to_be_visible()
            page.get_by_role("link", name="Explore baseline graph").click()
            expect(page.get_by_role("heading", name="Knowledge Graph", exact=True)).to_be_visible()
            assert "urn%3Aagent%3Apayment-reviewer%3Acheckpoint_1" in page.url
            page.get_by_role("link", name="Extension Analytics", exact=True).click()
            page.get_by_role("button", name="Create VS Code connection code").click()
            code = page.get_by_role("textbox", name="Connection code").input_value()
            encoded = code.removeprefix("atlas1:")
            connection = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
            endpoint = connection["base"] + "/workbench/extension/events"
            headers = {"Authorization": "Bearer " + connection["token"]}
            run = "d1000000-0000-0000-0000-000000000000"
            events = [{"run": run, "seq": 1, "type": "plan_ready", "agents": ["receipt-agent", "payments-agent"]}]
            assert page.request.post(base + "/workbench/extension/events", headers=headers,
                                     data={"events": events}).status == 409
            assert page.request.post(endpoint, headers=headers, data={"events": events}).ok
            expect(page.get_by_role("heading", name="receipt-agent", exact=True)).to_be_visible()
            events = [
                {"run": run, "seq": 2, "type": "plan_approved", "assignments": [
                    {"id": "receipt-agent", "task": "Update receipts", "role": "Documentation",
                     "dependencies": [], "read_count": 1, "write_count": 1}
                ]},
                {"run": run, "seq": 3, "type": "conflict", "agent": "receipt-agent",
                 "severity": {"lower": .42, "upper": .42}, "findings": ["stale-input"]},
                {"run": run, "seq": 4, "type": "action", "agent": "receipt-agent", "action": "RE-BRIEF"},
                {"run": run, "seq": 5, "type": "action", "agent": "payments-agent", "action": "ROLLBACK"},
            ]
            assert page.request.post(endpoint, headers=headers, data={"events": events}).ok
            expect(page.get_by_text("Update receipts", exact=True)).to_be_visible()
            receipt = page.locator(".extension-agent").filter(has=page.get_by_role("heading", name="receipt-agent"))
            expect(receipt.get_by_text("42%", exact=True).first).to_be_visible()
            timeline = page.locator(".extension-timeline")
            expect(timeline.get_by_role("button", name="Draft rolled back", exact=False)).to_be_visible()
            receipt.get_by_role("button", name="View receipt-agent timeline").click()
            expect(timeline.get_by_role("button", name="Draft rolled back", exact=False)).to_have_count(0)
            timeline.get_by_role("button", name="Re-brief requested", exact=False).click()
            expect(page.get_by_role("dialog")).to_be_visible()
            browser.close()
    finally:
        server.should_exit = True
        thread.join(10)

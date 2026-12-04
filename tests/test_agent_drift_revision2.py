"""Revision 2 scenarios verified independently of the historical Part 4 fixtures."""

import json

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import PROV, RDF, SH, XSD

from contextgraph.assertions import CTX, evidence, observe
from contextgraph.contract_store import ContractStore
from contextgraph.drift.drift_pipeline import run_agents
from contextgraph.drift.registry import ContextRegistry, REGISTRY, TRUTH, requirement


def graph(*rows):
    data = Graph()
    for row in rows:
        data.add(row)
    return data


@pytest.fixture
def setup(tmp_path):
    store = ContractStore(tmp_path / "quads")
    registry = ContextRegistry(store)
    project = registry.register_project("finpay", "FinPay")
    try:
        yield registry, project
    finally:
        store.close()


def agent(registry, project, key, task, **options):
    registry.register_agent(key, key.title(), "coding", project=project, task=task, **options)
    return registry.checkpoint(key)


def test_scoped_multiversion_git_api_and_uncertainty(setup, tmp_path):
    registry, project = setup
    checkout, orders, catalog = CTX.checkout, CTX.orders, CTX.catalog
    payment, api, rules = CTX.payment, CTX.paymentAPI, CTX.validation
    task, indirect, other, partial = CTX.task, CTX.indirect, CTX.other, CTX.partial
    base = graph((task, RDF.type, CTX.Task), (indirect, RDF.type, CTX.Task), (other, RDF.type, CTX.Task),
                 (partial, RDF.type, CTX.Task), (checkout, RDF.type, CTX.CodeModule),
                 (orders, RDF.type, CTX.CodeModule), (catalog, RDF.type, CTX.CodeModule),
                 (payment, RDF.type, CTX.CodeModule), (api, RDF.type, CTX.API),
                 (checkout, CTX.dependsOn, payment), (orders, CTX.dependsOn, checkout),
                 (payment, CTX.providesAPI, api), (api, CTX.returns, Literal("PaymentResult")),
                 (api, CTX.apiEndpoint, Literal("/old")), (catalog, CTX.hasVersion, Literal(1)),
                 (rules, RDF.type, CTX.CodeModule), (rules, CTX.hasVersion, Literal(1)))
    registry.publish_ground_truth(base, "v1")
    old = agent(registry, project, "checkout", task, entities=[checkout])
    agent(registry, project, "orders", indirect, entities=[orders])
    agent(registry, project, "catalog", other, entities=[catalog])
    registry.register_agent("partial", "Partial", "coding", project=project, task=partial, entities=[catalog])
    registry.checkpoint("partial", graph=graph((partial, RDF.type, CTX.Task)), context_version="v1", complete=False)
    base.set((api, CTX.returns, Literal("TransactionResult")))
    base.remove((api, CTX.apiEndpoint, None))
    base.add((api, CTX.apiMethod, Literal("POST")))
    base.add((payment, CTX.dependsOn, rules))
    record = observe(base, (api, CTX.returns, Literal("TransactionResult")),
                     evidence(CTX.Parser, "file:///payment.py", "2026-01-01T00:00:00Z",
                              1.0, "deterministic", "line 12", atLine=12))
    base.add((rules, CTX.hasVersion, Literal(2)))
    registry.publish_ground_truth(base, "v2")
    workspace = tmp_path / "checkout"
    workspace.mkdir()
    (workspace / "payment.py").write_text("PaymentResult\nFakePaymentResult\n")
    results = run_agents(registry, labels={"checkout": {"criticality": "critical"}},
                         workspaces={"checkout": workspace}, trigger={"source": "fixture"})
    agents = results["agents"]
    direct = agents["checkout"]
    assert direct["categories"] == ["Code Drift"] and direct["remediation"] == "RE-PLAN"
    assert agents["orders"]["path_severity"] == "MEDIUM"
    assert agents["orders"]["remediation"] == "RE-BRIEF"
    assert agents["catalog"]["assessment"] == "unaffected" and agents["catalog"]["remediation"] == "CONTINUE"
    assert agents["partial"]["assessment"] == "indeterminate" and agents["partial"]["uncertain_facts"]
    assert any(item["new"]["object"]["value"] == "TransactionResult" for item in direct["changes"]["modifications"])
    assert any(row["predicate"]["value"] == str(CTX.apiEndpoint) for row in direct["changes"]["removals"])
    assert any(row["predicate"]["value"] == str(CTX.apiMethod) for row in direct["changes"]["additions"])
    assert any("validation" in json.dumps(item) for item in direct["new_dependencies"])
    assert direct["severity"]["origins"]["criticality"] == "caller-supplied"
    assert sum(direct["severity"]["contributions"].values()) == pytest.approx(direct["severity"]["score"])
    assert direct["stale_symbol_references"] == [{"path": "./payment.py", "line": 1, "symbols": ["PaymentResult"]}]
    assert any(str(record) == item.get("record") for f in direct["findings"] for item in f["evidence"])
    assert registry.acknowledge(direct["patch"])["version"] == "v2"
    assert (api, CTX.returns, Literal("PaymentResult", datatype=XSD.string)) in registry.graph(old["graph"])
    assert run_agents(registry)["agents"]["checkout"]["assessment"] == "unaffected"
    with pytest.raises(ValueError, match="stale patch"):
        registry.acknowledge(direct["patch"])
    assert registry.events.rows()[-1]["event"] == "assessment"


def test_spec_registry_ears_lineage_requirements_and_persistence(setup):
    registry, project = setup
    task, module, source = CTX.taxTask, CTX.tax, URIRef("file:///srs.docx")
    document = CTX.taxRequirements
    declaration = (document, CTX.hasRequirement, Literal("The billing system shall calculate tax."))
    code_fact = (module, RDF.type, CTX.CodeModule)
    base = graph((task, RDF.type, CTX.Task), code_fact, declaration)
    ledger = observe(base, declaration, evidence(CTX.DocumentExtractor, source, "2026-01-01T00:00:00Z",
                                                1.0, "deterministic", "paragraph 4"))
    code = observe(base, code_fact, evidence(CTX.Parser, "file:///tax.py", "2026-01-01T00:00:00Z",
                                            1.0, "deterministic", "line 3"))
    registry.publish_ground_truth(base, "seed")
    def req(key="tax", text="The billing system shall calculate tax."):
        return {"id": key, "text": text, "category": "ubiquitous",
                "implemented_by": [module], "evidence": [ledger, code]}
    first = registry.register_specification("tax", project=project, source_document=source, version_id="spec1",
                                            requirements=[req()], validation_status="validated")
    snapshot = agent(registry, project, "tax", task, entities=[module], specifications=[first])
    assert registry.graph(snapshot["graph"]).value(ledger, PROV.hadPrimarySource) == source
    second = registry.register_specification("tax", project=project, source_document=source, version_id="spec2",
                                             requirements=[req(), req("audit", "The billing system shall retain invoices.")])
    result = run_agents(registry)["agents"]["tax"]
    assert result["categories"] == ["Spec Drift"]
    assert result["specification_changes"][0]["kind"] == "additive"
    assert result["remediation"] == "RE-BRIEF"
    assert (second, CTX.supersedes, first) in registry.specification("tax")
    assert (first, PROV.hadPrimarySource, source) in registry.specification("tax", 1)
    assert ledger in set(registry.specification("tax").objects(None, PROV.wasDerivedFrom))
    registry.acknowledge(result["patch"])
    registry.register_specification("tax", project=project, source_document=source, version_id="spec3",
                                    requirements=[req(text="The billing system shall include VAT.")])
    result = run_agents(registry)["agents"]["tax"]
    assert result["specification_changes"][-1]["kind"] == "breaking"
    assert result["remediation"] == "RE-PLAN"
    for syntax, category in (
        ("When payment arrives, the system shall record it.", "event-driven"),
        ("While settlement is pending, the system shall retry.", "state-driven"),
        ("If data is missing, the system shall alert.", "unwanted"),
        ("Where audit is enabled, the system shall record changes.", "optional"),
        ("While active, when payment arrives, the system shall record it.", "complex"),
    ):
        assert requirement(syntax, category) == syntax
    with pytest.raises(ValueError, match="leading when"):
        requirement("The system shall respond.", "event-driven")
    with pytest.raises(ValueError, match="already exists"):
        registry.register_specification("tax", project=project, source_document=source, version_id="spec3",
                                        requirements=[req()])
    current = registry.specification("tax")
    assert int(current.value(current.identifier, CTX.hasVersion)) == 3


def test_rdf_literal_identity_and_environment_weak_path(setup):
    registry, project = setup
    task, component, environment = CTX.observe, CTX.adapter, CTX.fhir
    base = graph((task, RDF.type, CTX.Task), (component, RDF.type, CTX.CodeModule),
                 (environment, RDF.type, CTX.Environment), (component, CTX.optionalDependency, environment),
                 (environment, CTX.hasVersion, Literal("7", datatype=XSD.string)),
                 (environment, CTX.display, Literal("production", lang="en")))
    registry.publish_ground_truth(base, "runtime1")
    agent(registry, project, "lab", task, entities=[component])
    base.set((environment, CTX.hasVersion, Literal(7)))
    base.set((environment, CTX.display, Literal("production", lang="fr")))
    registry.publish_ground_truth(base, "runtime2")
    result = run_agents(registry)["agents"]["lab"]
    assert result["categories"] == ["Environment Drift"] and result["path_severity"] == "LOW"
    assert result["remediation"] == "REFRESH"
    by_pred = {row["old"]["predicate"]["value"]: row for row in result["changes"]["modifications"]}
    assert by_pred[str(CTX.display)]["old"]["object"]["language"] == "en"
    assert by_pred[str(CTX.display)]["new"]["object"]["language"] == "fr"
    assert by_pred[str(CTX.hasVersion)]["old"]["object"]["datatype"] == str(XSD.string)
    assert by_pred[str(CTX.hasVersion)]["new"]["object"]["datatype"] == str(XSD.integer)


def test_coordination_conflict_only_stale_side_when_canonical_value_known(setup):
    registry, project = setup
    task, user_id, numeric, uuid = CTX.idTask, CTX.userId, CTX.numeric, CTX.uuid
    base = graph((task, RDF.type, CTX.Task), (user_id, RDF.type, CTX.API),
                 (numeric, RDF.type, CTX.Assumption), (numeric, CTX.about, user_id),
                 (numeric, CTX.value, Literal("Integer")), (uuid, RDF.type, CTX.Assumption),
                 (uuid, CTX.about, user_id), (uuid, CTX.value, Literal("UUID")),
                 (project, CTX.canonicalAssumption, uuid))
    registry.publish_ground_truth(base, "coord")
    agent(registry, project, "legacy", task, assumptions=[numeric])
    agent(registry, project, "modern", task, assumptions=[uuid])
    results = run_agents(registry)["agents"]
    assert results["legacy"]["categories"] == ["Coordination Drift"]
    assert results["legacy"]["invalidated_assumptions"]
    assert results["legacy"]["assumption_conflicts"][0]["canonical_values"][0]["value"] == "UUID"
    assert results["legacy"]["remediation"] == "RE-BRIEF"
    assert results["modern"]["assessment"] == "unaffected"
    registry.acknowledge(results["legacy"]["patch"])
    assert registry.agent("legacy")["assumptions"] == [str(uuid)]
    assert run_agents(registry)["agents"]["legacy"]["assessment"] == "unaffected"


def test_intent_uses_shacl_and_original_design_evidence(setup):
    registry, project = setup
    task, auth, decision = CTX.authTask, CTX.authentication, CTX.tokenDecision
    base = graph((task, RDF.type, CTX.Task), (auth, RDF.type, CTX.CodeModule),
                 (auth, CTX.tokenProtocol, Literal("JWT")), (decision, RDF.type, CTX.DesignDecision),
                 (decision, CTX.constrains, auth))
    registry.publish_ground_truth(base, "design")
    snapshot = agent(registry, project, "auth", task, entities=[auth])
    proposed = registry.graph(snapshot["graph"])
    proposed.set((auth, CTX.tokenProtocol, Literal("session-cookie")))
    shapes = Graph().parse(data=f"""
    @prefix sh: <{SH}> .
    @prefix ctx: <{CTX}> .
    ctx:JWTShape a sh:NodeShape ; sh:targetNode ctx:authentication ;
       sh:property [ sh:path ctx:tokenProtocol ; sh:hasValue "JWT" ; sh:message "Use JWT tokens." ] .
    """, format="turtle")
    result = run_agents(registry, proposed={"auth": proposed}, shapes=shapes)["agents"]["auth"]
    assert result["categories"] == ["Intent Drift"] and result["remediation"] == "ROLLBACK"
    assert result["patch"]["review_required"]
    assert result["findings"][0]["decisions"] == [str(decision)]
    with pytest.raises(ValueError, match="confirm external"):
        registry.acknowledge(result["patch"])


def test_registry_reopens_and_retains_old_snapshots(tmp_path):
    path = tmp_path / "persistent"
    store = ContractStore(path)
    registry = ContextRegistry(store)
    assert (CTX.Specification, RDF.type, URIRef("http://www.w3.org/2002/07/owl#Class")) in registry.graph(
        "urn:context_ontology")
    project = registry.register_project("test", "Test")
    registry.publish_ground_truth(graph((CTX.task, RDF.type, CTX.Task)), "now")
    checkpoint = agent(registry, project, "a", CTX.task)
    registry.checkpoint("a")
    store.close()
    store = ContractStore(path)
    registry = ContextRegistry(store)
    assert registry.agent("a")["checkpoint"]["graph"].endswith("_2")
    assert registry.snapshot_info(checkpoint["graph"])["complete"]
    assert (CTX.task, RDF.type, CTX.Task) in registry.graph(checkpoint["graph"])
    assert registry.events.rows()
    store.close()


def test_missing_fields_mark_a_partial_checkpoint_without_assuming_unaffected(setup):
    registry, project = setup
    base = graph((CTX.task, RDF.type, CTX.Task), (CTX.component, RDF.type, CTX.CodeModule),
                 (CTX.component, CTX.signature, Literal("process(int)")))
    registry.publish_ground_truth(base, "old")
    registry.register_agent("partial", "Partial", "coding", project=project, task=CTX.task, entities=[CTX.component])
    incomplete = graph((CTX.task, RDF.type, CTX.Task), (CTX.component, RDF.type, CTX.CodeModule))
    checkpoint = registry.checkpoint("partial", graph=incomplete, context_version="old")
    assert not checkpoint["complete"] and not checkpoint["missing"]
    assert checkpoint["missing_facts"][0]["predicate"] == str(CTX.signature)
    result = run_agents(registry)["agents"]["partial"]
    assert result["assessment"] == "indeterminate" and result["severity"] is None


def test_blank_node_context_retains_structure_and_does_not_false_positive(setup):
    from rdflib import BNode

    registry, project = setup
    node = BNode()
    base = graph((CTX.task, RDF.type, CTX.Task), (CTX.api, RDF.type, CTX.API),
                 (CTX.api, CTX.parameter, node), (node, CTX.parameterName, Literal("limit")))
    registry.publish_ground_truth(base, "old")
    checkpoint = agent(registry, project, "worker", CTX.task, entities=[CTX.api])
    assert Literal("limit", datatype=XSD.string) in set(
        registry.graph(checkpoint["graph"]).objects(None, CTX.parameterName))
    registry.publish_ground_truth(base, "new")
    assert run_agents(registry)["agents"]["worker"]["assessment"] == "unaffected"
    base.set((node, CTX.parameterName, Literal("offset")))
    registry.publish_ground_truth(base, "changed")
    result = run_agents(registry)["agents"]["worker"]
    assert result["categories"] == ["Code Drift"] and result["changes"]["modifications"]


def test_git_maps_paths_and_api_reads_persisted_events(setup, tmp_path):
    from fastapi.testclient import TestClient
    from git import Actor, Repo
    from contextgraph.contract_api import create_app

    registry, project = setup
    root = tmp_path / "repo"
    root.mkdir()
    repo = Repo.init(root)
    actor = Actor("Fixture Author", "fixture@example.test")
    source = root / "api.py"
    source.write_text("def f(): return 1\n")
    repo.index.add(["api.py"])
    first = repo.index.commit("initial fixture", author=actor, committer=actor)
    data = graph((CTX.task, RDF.type, CTX.Task), (CTX.apiModule, RDF.type, CTX.CodeModule),
                 (CTX.apiModule, CTX.definedIn, URIRef(source.as_uri())), (CTX.apiModule, CTX.hasVersion, Literal(1)))
    registry.publish_ground_truth(data, "old")
    agent(registry, project, "worker", CTX.task, entities=[CTX.apiModule])
    source.write_text("def f(): return 2\n")
    repo.index.add(["api.py"])
    repo.index.commit("change fixture", author=actor, committer=actor)
    data.set((CTX.apiModule, CTX.hasVersion, Literal(2)))
    registry.publish_ground_truth(data, "new")
    result = run_agents(registry, repo_path=root, since_sha=first.hexsha)
    assert result["trigger"]["git"]["modules"] == [
        {"module": str(CTX.apiModule), "path": "api.py", "source": source.as_uri()}]
    client = TestClient(create_app(registry.store, context_registry=registry))
    assert client.get("/context/agents/worker/snapshots/1").json()["metadata"]["version"] == "old"
    assert client.get("/context/agents/worker/snapshots/2").status_code == 404
    assert "Ground truth version" in client.get("/context/dashboard").text
    assert client.post("/context/assess").json()["agents"]["worker"]["assessment"] == "affected"
    assert client.get("/context/events").json()["events"][-1]["event"] == "assessment"


def test_restart_requires_explicit_last_resort_conflict():
    from contextgraph.drift.remediation import revision2

    categories = ["Code Drift", "Spec Drift"]
    assert revision2(categories, "HIGH", targeted_fix_possible=False) == "RE-PLAN"
    assert revision2(categories, "HIGH", targeted_fix_possible=False, conflicting_drifts=True) == "RESTART"

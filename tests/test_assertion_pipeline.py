"""Partition, reification, migration and verified bridge regression coverage."""

import json
from pathlib import Path

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import PROV, RDF, RDFS

from contextgraph.assertions import CTX, OBS, evidence, observe
from contextgraph.bridges import BRIDGE_PREDICATES, bridges_graph, discover_bridges
from contextgraph.contract_pipeline import run
from contextgraph.contract_store import ContractStore, GRAPH_FILES
from contextgraph.contract_validate import validate, validate_partitions
from contextgraph.normalization import add_bridges, migrate_ofbiz, read_partitions
from contextgraph.prob import code_semantic, cuad, documents, edgar
from contextgraph.prob.router import Router

HERE = Path(__file__).parent
FIXTURES = HERE / "fixtures"
DATE = "2026-01-01T00:00:00Z"


class Recorded:
    name = "ollama:assertion-fixture"

    def __init__(self, path):
        self.path = path

    def complete_json(self, *_):
        return self.path.read_text()


def native_fixture_partitions(tmp_path):
    """Use normal writers to construct all seven test partitions."""
    run(HERE / "workflow_fixtures", tmp_path, DATE)
    partitions = read_partitions(tmp_path)
    run(FIXTURES / "ofbiz", tmp_path / "ofbiz", DATE)
    partitions["urn:ofbiz_structural"] = read_partitions(tmp_path / "ofbiz")["urn:ofbiz_structural"]
    stage = partitions["urn:ofbiz_structural"]
    sample_dir = FIXTURES / "llm"
    router = lambda name: Router(Recorded(sample_dir / name))
    module = code_semantic.extract_module_semantics(
        "order", stage, router("recorded_native_order_semantic.json"), DATE)
    row = cuad.load_rows(FIXTURES / "cuad/sample_contracts.json")[0]
    contract = cuad.extract_contract(row, router("recorded_cuad_semantic.json"), stage, DATE)
    filing = edgar.extract_filing("ACME-2025-10K", FIXTURES / "edgar/sample_10k.txt",
                                  router("recorded_edgar_semantic.json"), stage, DATE)
    source = tmp_path / "design.txt"
    source.write_text("# Integration\n\nGateway depends on Party Directory.")
    model = tmp_path / "response.json"
    model.write_text(json.dumps({"claims": [{"subject": "Gateway", "predicate": "dependsOn",
        "object": "Party Directory", "confidence": 0.72,
        "evidence": ["Gateway depends on Party Directory."]}]}))
    doc = documents.process_document("design", source, Router(Recorded(model)), generated_at=DATE)
    partitions.update({family: result["graph"] for family, result in (
        ("urn:ofbiz_semantic", module), ("urn:document_semantic", doc),
        ("urn:cuad", contract), ("urn:edgar", filing))})
    return partitions


def test_all_native_writers_output_statement_provenance(tmp_path):
    partitions = native_fixture_partitions(tmp_path)
    assert set(partitions) == set(GRAPH_FILES)
    report = validate_partitions(partitions)
    assert report["conforms"], report["violations"][:12]
    assert all(s["total_assertions"] and s["observations"] for s in report["graphs"].values())
    order = partitions["urn:ofbiz_semantic"]
    assert (CTX["Module/order"], CTX.businessPurpose, Literal("order entry")) in order
    assert any(str(value) == "This service supports order entry."
               for value in order.objects(None, CTX.evidenceText))


def test_migration_recovers_legacy_parameter_ownership(tmp_path):
    facts = tmp_path / "facts.jsonl"
    manifest = tmp_path / "manifest.json"
    service = "http://example.org/ofbiz/0.1/service/findOrders"
    prov = {"file": "services.xml", "method": "xml-attribute-read", "line": 3, "xpath": "/services/service"}
    rows = [{"kind": "service", "id": service, "props": {"name": "findOrders"}, "prov": prov},
            {"kind": "service_param", "id": service + "/param/customerId",
             "props": {"name": "customerId", "mode": "IN"}, "prov": {**prov, "line": 4}}]
    facts.write_text("\n".join(map(json.dumps, rows)))
    manifest.write_text(json.dumps({"extracted_at": DATE, "files": [
        {"relpath": "services.xml", "sha256": "e" * 64}]}))
    graph = migrate_ofbiz(facts, manifest)
    records = list(graph.subjects(RDF.predicate, CTX.hasParameter))
    assert len(records) == 1
    assert graph.value(records[0], CTX.atLine) == Literal(4)
    assert graph.value(records[0], CTX.sourceHash) == Literal("e" * 64)


def test_duplicate_witnesses_malformed_provenance_and_missing_source(tmp_path):
    graph = Graph()
    s, p, o = CTX.s, CTX.dependsOn, CTX.o
    triple = (s, p, o)
    graph.add(triple)
    a = evidence(CTX.Parser, "file:///tasks.py", DATE, 0.8, "deterministic", "line 4", atLine=4)
    b = {**a, CTX.atLine: Literal(20), CTX.sourceLocation: Literal("line 20")}
    first = observe(graph, triple, a)
    assert first == observe(graph, triple, a)
    second = observe(graph, triple, b)
    assert first != second
    bad = (s, CTX.hasTask, o)
    graph.add(bad)
    track = observe(graph, bad, a)
    graph.set((track, CTX.confidence, Literal(2)))
    graph.remove((track, PROV.hadPrimarySource, None))
    graph.add((s, RDF.type, CTX.Service))
    report = validate_partitions({"urn:airflow": graph})
    assert report["total_assertions"] == 3
    assert report["valid_assertions"] == 1 and report["invalid_assertions"] == 2
    assert report["missing_provenance"] == 2
    assert report["graphs"]["urn:airflow"]["multiple_witness_assertions"] == 1
    messages = " ".join(v["message"] for v in report["violations"])
    assert "declared domain" in messages and "Required property" in messages
    shapes = HERE.parent / "ontology" / "contract-shapes.ttl"
    assert not validate(graph, shapes)["conforms"]
    store = ContractStore(tmp_path / "store")
    store.load_graph(graph, "urn:airflow")
    retry = Graph()
    retry.add(triple)
    assert first == observe(retry, triple, {**a, PROV.atTime: Literal("2026-02-01T00:00:00Z",
                                                                    datatype=a[PROV.atTime].datatype)})
    store.load_graph(retry, "urn:airflow")
    assert len(list(store.graph("urn:airflow").objects(first, PROV.atTime))) == 1
    assert store.sparql("ASK { GRAPH <urn:airflow> { ?record a rdf:Statement } }".replace(
        "rdf:Statement", "<http://www.w3.org/1999/02/22-rdf-syntax-ns#Statement>")) == [{"boolean": True}]
    assert store.validate_assertions()["total_assertions"] == 3
    from fastapi.testclient import TestClient
    from contextgraph.contract_api import create_app

    response = TestClient(create_app(store)).get("/assertions", params={
        "subject": str(s), "predicate": str(p), "graph": "urn:airflow"})
    rows = response.json()["assertions"]
    assert response.status_code == 200 and {row["line"] for row in rows} == {"4", "20"}
    store.close()


def test_verified_bridges_require_exact_owned_witnesses_and_all_five_types():
    graph = Graph()
    for name in ("structural", "tasks", "semantic", "contract", "filing", "docs"):
        graph.parse(FIXTURES / "contract/bridges" / (name + ".ttl"))
    matches = discover_bridges(graph)
    assert {match["p"] for match in matches} == set(BRIDGE_PREDICATES)
    suggestions = bridges_graph(matches)
    assert len(set(suggestions.subjects(RDF.type, CTX.BridgeCandidate))) == 5
    assert all((row["s"], CTX[row["p"]], row["o"]) not in suggestions for row in matches)
    for match in matches:
        triple = (match["s"], CTX[match["p"]], match["o"])
        graph.add(triple)
        observe(graph, triple, evidence(CTX.Reviewer, "file:///reviewed-evidence.csv", DATE,
                                        1.0, "deterministic", f"verified row {match['p']}"))
    explicit = discover_bridges(graph)
    assert len(explicit) == 5 and all(row["status"] == "verified" for row in explicit)
    verified = bridges_graph(explicit)
    assert all((row["s"], CTX[row["p"]], row["o"]) in verified for row in explicit)
    assert len(set(verified.subjects(RDF.type, OBS))) == 5
    assert all(verified.value(node, PROV.wasDerivedFrom) for node in verified.subjects(RDF.type, OBS))


def test_filing_candidate_stays_with_its_issuer_and_local_ci_path_is_exact():
    graph = Graph()
    filing, unrelated, section = CTX["Filing/one"], CTX["Filing/two"], CTX["Section/one/risk"]
    module, step, artifact = CTX["Module/order"], CTX["Step/lint"], CTX["Template/action"]
    for node, cls, label in (
        (filing, CTX.Filing, "First"), (unrelated, CTX.Filing, "Second"), (section, CTX.Section, "order risks"),
        (module, CTX.Module, "order"), (step, CTX.Step, "Lint"), (artifact, CTX.Template, "lint action"),
    ):
        graph.add((node, RDF.type, cls))
        graph.add((node, RDFS.label, Literal(label)))
    graph.add((artifact, CTX.definedIn, URIRef("file:///actions/lint.ftl")))
    triple = (step, CTX.usesAction, Literal("./actions/lint.ftl"))
    graph.add(triple)
    repo = {CTX.sourceRepository: URIRef("file:///checkout")}
    observe(graph, triple, evidence(CTX.YamlExtractor, "file:///ci.yml", DATE, 1.0,
                                    "deterministic", "line 3") | repo)
    observe(graph, (artifact, RDF.type, CTX.Template), evidence(
        CTX.FreeMarkerExtractor, "file:///actions/lint.ftl", DATE, 1.0, "deterministic", "line 1") | repo)
    bridges = discover_bridges(graph)
    assert {(item["s"], item["p"], item["status"]) for item in bridges} == {
        (filing, "referencesModule", "candidate"), (step, "referencesArtifact", "verified"),
    }


def test_review_import_checks_real_source_text(tmp_path):
    import pytest

    graph = Graph()
    graph.add((CTX.task, RDF.type, CTX.Task))
    graph.add((CTX.service, RDF.type, CTX.Service))
    source = tmp_path / "runbook.txt"
    source.write_text("The nightly task invokes the reconciliation service.\n")
    reviews = tmp_path / "reviews.json"
    row = {"subject": str(CTX.task), "predicate": "invokesService", "object": str(CTX.service),
           "source": "runbook.txt", "line": 1, "quote": "invokes the reconciliation service",
           "reviewed_by": "offline fixture reviewer"}
    reviews.write_text(json.dumps([row]))
    result = add_bridges({"urn:airflow": graph}, reviews=reviews)
    assert (CTX.task, CTX.invokesService, CTX.service) in result["urn:bridges"]
    row["quote"] = "calls the settlement service"
    reviews.write_text(json.dumps([row]))
    with pytest.raises(ValueError, match="quotation does not match"):
        add_bridges({"urn:airflow": graph}, reviews=reviews)

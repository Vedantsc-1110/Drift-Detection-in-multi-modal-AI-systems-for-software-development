"""Canonical corroboration, provenance, and confidence policy."""

from pathlib import Path

from rdflib import Dataset, Graph, Literal, URIRef
from rdflib.namespace import OWL, PROV, RDF, RDFS

from contextgraph.prob.corroboration import CTX, corroborate, load_evidence
from contextgraph.contract_pipeline import run

STAGE1 = Path(__file__).parent / "fixtures" / "llm" / "stage1_fixture.ttl"


def _claim(subject, predicate, object_, confidence=0.74, **extras):
    return {"subject": str(subject), "predicate": str(predicate), "object": str(object_),
            "confidence": confidence, **extras}


def test_direct_match_boosts_only_once_and_retains_file_evidence():
    graph = Graph().parse(STAGE1)
    claim = _claim("ctx:createOrder", "hasOutputParam", "ctx:createOrder_orderId")
    (result,) = corroborate([claim], graph)
    assert result["corroboration_status"] == "direct"
    assert result["original_confidence"] == 0.74 and result["adjusted_confidence"] == 0.87
    assert result["confidence"] < 0.95
    assert result["supporting_evidence"][0]["sources"] == ["file:///ofbiz/order/servicedef/services.xml"]
    assert result["supporting_evidence"][0]["lines"] == ["10"]


def test_partial_relationship_retains_raw_score_and_explicit_witness():
    graph = Graph()
    graph.add((CTX.first, CTX.dependsOn, CTX.second))
    (result,) = corroborate([_claim(CTX.first, "calls", CTX.second, 0.35)], graph)
    assert result["corroboration_status"] == "partial"
    assert not result["corroborated"] and result["confidence"] == 0.35
    assert result["supporting_evidence"][0]["triple"] == list(map(str, (CTX.first, CTX.dependsOn, CTX.second)))


def test_endpoint_existence_and_unrelated_predicate_leave_scores_unchanged():
    graph = Graph().parse(STAGE1)
    claims = [_claim("findOrders", "owns", "OrderHeader", 0.12, evidence=["findOrders"]),
              _claim("ctx:findOrders", "owns", "ctx:OrderHeader", 0.99)]
    (result,) = corroborate(claims, graph)
    assert result["corroboration_status"] == "none" and result["confidence"] == 0.12
    assert result["supporting_evidence"] == []
    assert [item["confidence"] for item in result["model_observations"]] == [0.12, 0.99]


def test_explicit_negative_assertion_overrides_a_positive_witness():
    dataset = Dataset()
    positive = dataset.graph(URIRef("urn:airflow"))
    negative = dataset.graph(URIRef("urn:authoritative-review"))
    positive.add((CTX.job_a, CTX.dependsOn, CTX.job_b))
    negative.add((CTX.denial, RDF.type, OWL.NegativePropertyAssertion))
    negative.add((CTX.denial, OWL.sourceIndividual, CTX.job_a))
    negative.add((CTX.denial, OWL.assertionProperty, CTX.dependsOn))
    negative.add((CTX.denial, OWL.targetIndividual, CTX.job_b))
    negative.add((CTX.denial, PROV.hadPrimarySource, URIRef("file:///review.ttl")))
    (result,) = corroborate([_claim(CTX.job_a, CTX.dependsOn, CTX.job_b)], dataset)
    assert result["corroboration_status"] == "conflicting" and result["confidence"] == 0.74
    assert result["supporting_evidence"] and result["conflicting_evidence"]
    assert {item["graph"] for item in result["conflicting_evidence"]} == {"urn:authoritative-review"}


def test_incorrect_iri_case_predicate_namespace_ambiguous_label_and_literal_do_not_match():
    graph = Graph()
    order, other = URIRef("https://source/Order"), URIRef("https://other/Order")
    graph.add((order, RDFS.label, Literal("Order")))
    graph.add((other, RDFS.label, Literal("Order")))
    graph.add((order, CTX.dependsOn, CTX.product))
    graph.add((CTX.unknown, CTX.dependsOn, Literal(str(CTX.product))))
    claims = [_claim("https://source/order", "dependsOn", CTX.product),
              _claim(other, "dependsOn", CTX.product),
              _claim(order, "https://other/dependsOn", CTX.product),
              _claim("Order", "dependsOn", CTX.product),
              _claim(CTX.unknown, "dependsOn", CTX.product)]
    assert all(result["corroboration_status"] == "none" for result in corroborate(claims, graph))


def test_exact_plain_triples_and_duplicate_model_observations():
    edge = ("https://source/A", "https://source/uses", "https://source/B")
    claims = [_claim(*edge, confidence=0.4, model="groq:first", evidence=["first"]),
              _claim(*edge, confidence=0.9, model="ollama:second", evidence=["second"])]
    (result,) = corroborate(claims, [edge, edge])
    assert result["confidence"] == 0.7
    assert [item["model"] for item in result["model_observations"]] == ["groq:first", "ollama:second"]
    assert len(result["supporting_evidence"]) == 1


def test_import_and_call_paths_require_canonical_targets():
    graph = Graph()
    for triple in [
        (CTX.service, CTX.implementedBy, CTX["Method/example.Order#submit"]),
        (CTX.order, CTX.qualifiedName, Literal("example.Order")),
        (CTX.order, CTX.hasMethod, CTX.submit),
        (CTX.submit, RDFS.label, Literal("submit")),
        (CTX.submit, CTX.hasCall, CTX.call),
        (CTX.call, RDF.type, CTX.Call),
        (CTX.call, CTX.referencesService, CTX.product),
        (CTX.product, RDF.type, CTX.Service),
        (CTX.order, CTX.usesImport, CTX.import_statement),
        (CTX.import_statement, CTX.imports, Literal("example.Product")),
        (CTX.product_class, CTX.qualifiedName, Literal("example.Product")),
        (CTX.impostor, CTX.qualifiedName, Literal("unrelated.Product")),
    ]:
        graph.add(triple)
    results = corroborate([_claim(CTX.service, "dependsOn", CTX.product),
                           _claim(CTX.order, "dependsOn", CTX.product_class),
                           _claim(CTX.order, "dependsOn", CTX.impostor)], graph)
    assert [r["corroboration_status"] for r in results] == ["direct", "direct", "none"]
    graph.add((CTX.order, CTX.hasMethod, CTX.overloaded))
    graph.add((CTX.overloaded, RDFS.label, Literal("submit")))
    assert corroborate([_claim(CTX.service, "dependsOn", CTX.product)], graph)[0]["corroboration_status"] == "none"


def test_loads_generated_airflow_cicd_and_ofbiz_graphs(tmp_path):
    fixtures = Path(__file__).parent / "fixtures"
    assert run(fixtures, tmp_path)["errors"] == []
    evidence = load_evidence(tmp_path)
    claims = [_claim(CTX["Task/orders_etl/load_orders"], "dependsOn", CTX["Task/orders_etl/transform_orders"]),
              _claim(CTX["Job/CI/lint"], "dependsOn", CTX["Job/CI/test"]),
              _claim(CTX["Service/createOrder"], "hasOutputParam", CTX["ServiceParam/createOrder/orderId"])]
    results = corroborate(claims, evidence)
    assert [r["corroboration_status"] for r in results] == ["direct", "direct", "direct"]
    assert [{ev["graph"] for ev in r["supporting_evidence"]} for r in results] == [
        {"urn:airflow"}, {"urn:cicd"}, {"urn:ofbiz_structural"}]
    assert all(any(ev["scope"] == "statement" and ev["sources"] for ev in r["supporting_evidence"]) for r in results)


def test_generated_java_and_groovy_call_sites_ground_service_dependencies(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "services.xml").write_text("""<services>
  <service name="submitOrder" engine="java" location="demo.OrderServices" invoke="submit"/>
  <service name="validateProduct" engine="entity-auto"/>
</services>""", encoding="utf-8")
    (source / "OrderServices.java").write_text("""package demo;
class OrderServices {
    void submit() { dispatcher.runSync("validateProduct"); }
}
""", encoding="utf-8")
    (source / "Pricing.groovy").write_text("""def runPricing() {
    run service: 'validateProduct', with: [:]
}
""", encoding="utf-8")
    output = tmp_path / "rdf"
    assert run(source, output)["errors"] == []
    results = corroborate([_claim("submitOrder", "dependsOn", "validateProduct"),
                           _claim("runPricing", "dependsOn", "validateProduct")],
                          load_evidence(output))
    assert [result["corroboration_status"] for result in results] == ["direct", "direct"]
    for result, filename in zip(results, ("OrderServices.java", "Pricing.groovy")):
        assert any(source.endswith(filename) for evidence in result["supporting_evidence"]
                   for source in evidence["sources"])

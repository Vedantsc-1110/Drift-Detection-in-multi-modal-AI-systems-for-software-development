import hashlib
import os

import pytest
from rdflib import Graph, Literal
from rdflib.namespace import PROV, RDF

from contextgraph import contract_pipeline as pipeline
from contextgraph import extraction_checkpoint
from contextgraph.assertions import CTX, statement_of
from contextgraph.serializer import OUTPUT_FILES
from contextgraph.triple_builder import build_graph, route_filename


STAMP = "2026-01-01T00:00:00Z"


def graphs(out):
    return {name: Graph().parse(out / name, format="turtle") for name in OUTPUT_FILES}


def test_batched_graph_matches_in_memory_projection_for_each_partition(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    (root / "services.xml").write_text(
        '<services><service name="findOrders" engine="java"><implements service="base"/>'
        '<description>First line\nSecond line</description></service></services>')
    (root / "another.xml").write_text('<services><service name="findOrders" engine="groovy"/></services>')
    airflow = root / "airflow"
    airflow.mkdir()
    (airflow / "orders.py").write_text("from airflow import DAG\ndag = DAG('orders')\n")
    workflow = root / ".github" / "workflows"
    workflow.mkdir(parents=True)
    (workflow / "ci.yml").write_text("name: CI\non: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n")
    out = tmp_path / "out"
    facts, references = [], []
    for path in pipeline._source_paths(root, out, False):
        source = pipeline.extract_source(root, path)
        facts.extend(source["facts"])
        references.extend(source["references"])
    pipeline._resolve_references(facts, references)
    result = pipeline.run(root, out, STAMP, batch_size=23, io_workers=2, bulk_chunk_size=200)
    actual = graphs(out)
    for name in OUTPUT_FILES:
        reference = build_graph([fact for fact in facts if route_filename(fact) == name], root, STAMP)
        assert len(actual[name]) == result["outputs"][name]
        assert set(actual[name]) == set(reference)
    service = (CTX["Service/findOrders"], RDF.type, CTX.Service)
    structural = actual["ofbiz_structural.ttl"]
    witnesses = {str(structural.value(record, PROV.hadPrimarySource)) for record in structural.subjects(RDF.subject, service[0])
                 if statement_of(structural, record) == service}
    assert witnesses == {"file:///another.xml", "file:///services.xml"}
    assert result["definition_conflicts"] == [
        {"kind": "service", "name": "findOrders", "sources": ["another.xml", "services.xml"]}]


def test_resume_and_content_cache_invalidate_changed_or_deleted_inputs(tmp_path, monkeypatch):
    root = tmp_path / "source"
    root.mkdir()
    service = root / "services.xml"
    service.write_bytes(b'<services><service name="findOrders"/></services>')
    call = root / "Orders.java"
    call.write_bytes(b'class Orders { void go() { dispatcher.runSync("findOrders"); } }')
    out = tmp_path / "out"
    actual_serialize = pipeline.serialize

    def stop_before_publication(*args, **kwargs):
        raise RuntimeError("interrupted after checkpoint")

    monkeypatch.setattr(pipeline, "serialize", stop_before_publication)
    with pytest.raises(RuntimeError, match="interrupted"):
        pipeline.run(root, out, STAMP, checkpoint_every=1)
    assert not (out / "contract-manifest.json").exists()
    monkeypatch.setattr(pipeline, "serialize", actual_serialize)
    resumed = pipeline.run(root, out, STAMP)
    assert resumed["reused_files"] == 2 and resumed["parsed_files"] == 0
    assert (None, CTX.referencesService, CTX["Service/findOrders"]) in graphs(out)["ofbiz_structural.ttl"]
    unchanged = pipeline.run(root, out, STAMP)
    assert unchanged["reused_outputs"]
    assert unchanged["output_sha256"] == resumed["output_sha256"]
    (out / "ofbiz_structural.ttl").write_text("# truncated output\n")
    repaired = pipeline.run(root, out, STAMP)
    assert repaired["reused_files"] == 2 and not repaired["reused_outputs"]
    assert repaired["output_sha256"] == resumed["output_sha256"]

    old = service.stat()
    service.write_bytes(service.read_bytes().replace(b"findOrders", b"listOrders"))
    os.utime(service, ns=(old.st_atime_ns, old.st_mtime_ns))
    changed = pipeline.run(root, out, STAMP)
    assert changed["reused_files"] == changed["parsed_files"] == 1
    assert changed["changed_since_cache"] == ["services.xml"]
    source = next(item for item in changed["files"] if item["relpath"] == service.name)
    assert source["sha256"] == hashlib.sha256(service.read_bytes()).hexdigest()
    graph = graphs(out)["ofbiz_structural.ttl"]
    assert (None, CTX.referencesService, Literal("findOrders")) in graph
    assert (CTX["Service/listOrders"], RDF.type, CTX.Service) in graph

    service.unlink()
    removed = pipeline.run(root, out, STAMP)
    assert removed["reused_files"] == 1 and removed["parsed_files"] == 0
    assert (CTX["Service/listOrders"], RDF.type, CTX.Service) not in graphs(out)["ofbiz_structural.ttl"]


def test_resumed_parser_upgrade_replaces_old_exports(tmp_path, monkeypatch):
    root = tmp_path / "source"
    root.mkdir()
    (root / "services.xml").write_bytes(b'<services><service name="findOrders"/></services>')
    out = tmp_path / "out"
    pipeline.run(root, out, STAMP)
    parser = pipeline.extract_source
    serializer = pipeline.serialize
    previous_fingerprint = extraction_checkpoint.parser_fingerprint()

    def upgraded(*args, **kwargs):
        extracted = parser(*args, **kwargs)
        service = next(fact for fact in extracted["facts"] if fact["kind"] == "service")
        service["props"]["engine"] = "java"
        return extracted

    def interrupt_export(*args, **kwargs):
        raise RuntimeError("stopped after the parser upgrade checkpoint")

    monkeypatch.setattr(extraction_checkpoint, "parser_fingerprint", lambda: previous_fingerprint + "-upgrade")
    monkeypatch.setattr(pipeline, "extract_source", upgraded)
    monkeypatch.setattr(pipeline, "serialize", interrupt_export)
    with pytest.raises(RuntimeError, match="upgrade"):
        pipeline.run(root, out, STAMP)
    monkeypatch.setattr(pipeline, "serialize", serializer)
    result = pipeline.run(root, out, STAMP)
    assert result["reused_files"] == 1 and not result["reused_outputs"]
    assert (CTX["Service/findOrders"], CTX.engine, Literal("java")) in graphs(out)["ofbiz_structural.ttl"]

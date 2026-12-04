"""Server loading must support the actual contract pipeline output names."""

import runpy
import sys
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient

from contextgraph.contract_store import ContractStore, GRAPH_FILES
from contextgraph.drift.registry import ContextRegistry


SERVER = runpy.run_path(str(Path(__file__).resolve().parents[1] / "serve_contract_api.py"))
TTL = '@prefix ctx: <http://context.example.org/> . ctx:Example a ctx:Service .'


def test_server_loads_all_canonical_pipeline_files(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    for name in [*GRAPH_FILES.values(), "bridges.ttl"]:
        (data / name).write_text(TTL, encoding="utf-8")
    store = ContractStore(tmp_path / "store")
    try:
        assert "load_data" in SERVER, "Server needs a reusable canonical/fixture loader"
        loaded = SERVER["load_data"](store, data)
        assert set(loaded) == {*GRAPH_FILES, "urn:bridges"}
        assert store.count() == 8
    finally:
        store.close()


def test_server_rejects_empty_directory(tmp_path):
    store = ContractStore(tmp_path / "store")
    try:
        assert "load_data" in SERVER
        with pytest.raises(ValueError, match="No recognized Turtle"):
            SERVER["load_data"](store, tmp_path)
    finally:
        store.close()


@pytest.mark.parametrize("source,options,timeout", [
    ("--data", [], 5.0),
    ("--context-store", ["--query-timeout", "8"], 8.0),
])
def test_server_cli_runs_with_bounded_query_deadline(tmp_path, monkeypatch, source, options, timeout):
    if source == "--data":
        (tmp_path / "ofbiz_structural.ttl").write_text(TTL, encoding="utf-8")
    else:
        store = ContractStore(tmp_path)
        try:
            ContextRegistry(store)
        finally:
            store.close()
    monkeypatch.setattr(sys, "argv", ["serve_contract_api.py", source, str(tmp_path), *options,
                                    "--projects-dir", str(tmp_path / "imports"), "--import-max-files", "12000",
                                    "--import-max-total-mib", "550", "--import-max-file-mib", "100"])
    original = SERVER["create_app"]
    build = SERVER["main"].__globals__
    served = []

    def create_app(*args, **kwargs):
        assert kwargs["query_timeout"] == timeout
        return original(*args, **kwargs)

    def serve(app, *, host, port, log_level):
        assert (host, port) == ("127.0.0.1", 8000)
        with TestClient(app, base_url="http://127.0.0.1:8000") as client:
            served.append(client.get("/graph/summary").status_code)
            assert client.get("/graph/summary", headers={"Host": "foreign.example"}).status_code == 400
            assert client.get("/workbench/imports").json()["limits"] == {
                "max_files": 12000, "max_total_mib": 550, "max_file_mib": 100}

    monkeypatch.setitem(build, "create_app", create_app)
    monkeypatch.setattr(uvicorn, "run", serve)
    SERVER["main"]()
    assert served == [200]


def test_server_cli_rejects_nonpositive_import_limits(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["serve_contract_api.py", "--empty", "--import-max-files", "0"])
    with pytest.raises(SystemExit) as error:
        SERVER["main"]()
    assert error.value.code == 2
    assert "GitHub import limits must be positive integers" in capsys.readouterr().err

"""Opt-in real CUAD and SEC smoke tests. Never collected by the offline runner."""

import os
import sys
from pathlib import Path

import pytest
from rdflib.namespace import RDF

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from contextgraph.prob import cuad, cuad_source, edgar  # noqa: E402
from contextgraph.prob.corroboration import CTX  # noqa: E402
from contextgraph.prob.sec_source import SECClient  # noqa: E402

pytestmark = pytest.mark.skipif(os.getenv("RUN_PUBLIC_SOURCE_TESTS") != "1",
                                reason="set RUN_PUBLIC_SOURCE_TESTS=1 to read real upstream data")


def test_original_cuad(tmp_path):
    cache = Path(os.getenv("PUBLIC_SOURCE_CACHE", str(tmp_path)))
    source_json = os.getenv("CUAD_SOURCE_JSON")
    path = Path(source_json) if source_json else cuad_source.download(cache / "cuad")
    cuad_source.verify(path)
    rows = cuad_source.load_original(path, limit=2)
    assert len(rows) == 2 and all(len(row["text"]) > 5000 for row in rows)
    result = cuad.extract_contract(rows[0], semantic=False)
    assert len(set(result["graph"].subjects(RDF.type, CTX.Clause))) > 10


@pytest.mark.skipif(not os.getenv("SEC_USER_AGENT"), reason="set SEC_USER_AGENT to a project and monitored contact")
def test_sec_latest_annual_report(tmp_path):
    cache = Path(os.getenv("PUBLIC_SOURCE_CACHE", str(tmp_path)))
    with SECClient(cache / "sec") as client:
        [record] = client.fetch("320193")
    graph = edgar.extract_sec_filing(record)["graph"]
    filing = CTX[f"Filing/{record.accession}"]
    items = {str(graph.value(node, CTX.sectionItem)) for node in graph.objects(filing, CTX.hasSection)}
    assert {"1", "1A", "7", "8"} <= items

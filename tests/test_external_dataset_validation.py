"""External data contracts use located real-source shapes or explicit test doubles."""

import json
from argparse import Namespace

from rdflib import Literal
from rdflib.namespace import RDF

from contextgraph.prob import cuad, edgar
from contextgraph.prob.corroboration import CTX
from contextgraph.prob.cuad_source import load_original
from scripts.extract_public_corpora import _manifest
from tests.test_public_corpora import native_fixture


def test_qa_rows_remain_one_contract_and_jurisdiction_keeps_source(tmp_path):
    path = tmp_path / 'cuad.json'
    native_fixture(path)
    [row] = load_original(path)
    result = cuad.extract_contract(row, semantic=False)
    graph = result['graph']
    [contract] = set(graph.subjects(RDF.type, CTX.Contract))
    assert graph.value(contract, CTX.governingLaw) == Literal('New York law governs this agreement.')
    assert len(row['clauses']) > 1
    assert all(graph.value(node, CTX.sourceHash) for node in graph.subjects(RDF.type, RDF.Statement))


def test_internal_controls_are_kept_separate_from_financial_section():
    text = ('ITEM 8. FINANCIAL STATEMENTS\nRevenue increased during the year.\n'
            'ITEM 9A. CONTROLS AND PROCEDURES\nManagement assessed internal controls over financial reporting.\n'
            'ITEM 9B. OTHER INFORMATION\nOther text.')
    sections = {section['item']: section for section in edgar.split_sections(text)}
    assert 'internal controls' in sections['9A']['text']
    assert 'Other text' not in sections['9A']['text']
    assert 'internal controls' not in sections['8']['text']


def test_failed_dataset_run_has_explicit_manifest(tmp_path):
    args = Namespace(command='edgar', cik=['320193', '789019'], out=tmp_path, semantic=True)
    _manifest(args, [], ['SEC identity unavailable'])
    report = json.loads((tmp_path / 'edgar-manifest.json').read_text())
    assert report['requested'] == 2 and report['verified'] is False
    assert report['documents'] == [] and report['output'] is None and report['failures']


def test_partial_run_cannot_claim_verified_without_published_output(tmp_path):
    args = Namespace(command='cuad', limit=25, out=tmp_path, semantic=False)
    _manifest(args, [{'id': 'one', 'shacl_conforms': True, 'errors': []}], [])
    report = json.loads((tmp_path / 'cuad-manifest.json').read_text())
    assert report['verified'] is False


def test_named_graph_validator_executes_all_four_queries(tmp_path, monkeypatch):
    from scripts.validate_external_datasets import main
    data = tmp_path / 'data'
    data.mkdir()
    (data / 'cuad.ttl').write_text('''@prefix ctx: <http://context.example.org/> .
        ctx:c a ctx:Contract; ctx:hasClause ctx:clause .
        ctx:clause ctx:clauseType "Governing Law"; ctx:charStart 0; ctx:charEnd 10 .''')
    report = tmp_path / 'report.json'
    monkeypatch.setattr('sys.argv', ['validate', '--data', str(data), '--store', str(tmp_path / 'store'),
                                    '--report', str(report)])
    main()
    result = json.loads(report.read_text())
    assert result['loaded_graphs'] == {'urn:cuad': 5}
    assert [len(rows) for rows in result['query_results']] == [1, 0, 0, 0]
    assert result['verified_links'] == 0

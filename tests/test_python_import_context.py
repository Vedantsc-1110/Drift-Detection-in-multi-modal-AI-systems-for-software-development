from pathlib import PurePosixPath

from rdflib import Literal
from rdflib.namespace import RDF

from contextgraph.assertions import CTX
from contextgraph.drift.incremental import normalize_commit, python_imports, resolve_python_imports, source_module


def test_python_import_resolution_and_assertion_witness(tmp_path):
    code = b'from . import models\nfrom pkg.feature import build\nimport outside\n'
    imports = python_imports(code)
    paths = {'pkg/main.py', 'pkg/models.py', 'pkg/feature.py'}
    assert set(resolve_python_imports('pkg/main.py', imports, paths)) == {
        ('pkg/models.py', 1), ('pkg/feature.py', 2)}
    rows = {path: {'source': True, 'blob': 'abc', 'sha256': 'a' * 64,
                   'extracted_at': '2026-01-01T00:00:00Z', 'extraction': None,
                   'python_imports': imports if path.endswith('main.py') else []} for path in paths}
    graph = normalize_commit(tmp_path, {'files': rows}, '2026-01-01T00:00:00Z')['urn:ofbiz_structural']
    subject = source_module(PurePosixPath('pkg/main.py'))
    target = source_module(PurePosixPath('pkg/feature.py'))
    assert (subject, CTX.dependsOn, target) in graph
    witness = next(node for node in graph.subjects(RDF.subject, subject)
                   if (node, RDF.predicate, CTX.dependsOn) in graph and (node, RDF.object, target) in graph)
    assert graph.value(witness, CTX.atLine) == Literal(2)
    assert graph.value(witness, CTX.sourceHash) == Literal('a' * 64)
    del rows['pkg/feature.py']
    graph = normalize_commit(tmp_path, {'files': rows}, '2026-01-01T00:00:00Z')['urn:ofbiz_structural']
    assert (subject, CTX.dependsOn, target) not in graph

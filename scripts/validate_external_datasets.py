"""Load actual dataset exports in named graphs and record cross-graph query results."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from contextgraph.contract_store import ContractStore
from contextgraph.contract_store import GRAPH_FILES
from contextgraph.bridges import bridges_graph, discover_bridges
from rdflib import Graph
from pyoxigraph import NamedNode, RdfFormat


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--store', type=Path, required=True, help='New validation store directory.')
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    if args.store.exists():
        parser.error('use a fresh validation store directory')
    inputs = [(name, args.data / filename) for name, filename in GRAPH_FILES.items()
              if (args.data / filename).is_file()]
    if not inputs:
        parser.error('no Turtle exports supplied')
    # Cross-artifact discovery requires more than one artifact family.
    bridges = []
    if len(inputs) > 1:
        graph = Graph()
        for _, path in inputs:
            graph.parse(path)
        bridges = discover_bridges(graph)
        del graph
    store = ContractStore(args.store)
    try:
        loaded = {}
        previous = 0
        for name, path in inputs:
            store._store.bulk_load(path=path, format=RdfFormat.TURTLE, to_graph=NamedNode(name))
            total = len(store._store)
            loaded[name] = total - previous
            previous = total
        bridge_graph = bridges_graph(bridges)
        store.load_graph(bridge_graph, 'urn:bridges')
        query_file = Path(__file__).resolve().parents[1] / 'evaluation/external_dataset_queries.sparql'
        queries = ['PREFIX' + part for part in query_file.read_text().split('PREFIX')[1:]]
        queries = [query.split('\n#')[0].strip() for query in queries]
        results = [store.sparql(query) for query in queries]
        report = {'loaded_graphs': loaded, 'verified_links': sum(b['status'] == 'verified' for b in bridges),
                  'candidate_links': sum(b['status'] == 'candidate' for b in bridges), 'query_results': results}
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        print(json.dumps({key: value for key, value in report.items() if key != 'query_results'}))
    finally:
        store.close()


if __name__ == '__main__':
    main()

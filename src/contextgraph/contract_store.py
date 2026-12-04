"""Contract quad store: seven §4 Named Graphs in pyoxigraph (PART3 Task 3.3).

Companion to store.py (default-graph prototype store): this module loads one
contract .ttl file per Named Graph, verifies §5 metadata per subject, and
exports per-graph Turtle. No network access.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from threading import RLock

import rdflib
from pyoxigraph import NamedNode, Quad, QueryBoolean, QueryTriples, RdfFormat, Store
from rdflib.namespace import PROV as PROV_TERMS, RDF

CTX = "http://context.example.org/"
PROV = "http://www.w3.org/ns/prov#"

# CONTRACT.md §4 Named Graphs in load order.
GRAPH_FILES = {
    "urn:ofbiz_structural": "ofbiz_structural.ttl",
    "urn:airflow": "airflow.ttl",
    "urn:cicd": "cicd.ttl",
    "urn:ofbiz_semantic": "ofbiz_semantic.ttl",
    "urn:document_semantic": "document_semantic.ttl",
    "urn:cuad": "cuad.ttl",
    "urn:edgar": "edgar.ttl",
}

REQUIRED_METADATA = ("confidence", "factType")


def _value(term):
    if term is None:
        return None
    value = getattr(term, "value", None)
    return value if value is not None else str(term)


def _bare(term) -> str:
    """String form without N-Triples <> wrapping."""
    return str(term).strip("<>")


class ContractStore:
    """Persistent pyoxigraph store holding the seven contract Named Graphs."""

    def __init__(self, path):
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=True)
        self._store = Store(str(self.path))
        self._context_lock = RLock()

    def load_file(self, ttl_path, graph_uri: str) -> int:
        """Parse Turtle with rdflib, add quads to graph_uri. Returns count."""
        graph = rdflib.Graph()
        graph.parse(str(ttl_path), format="turtle")
        return self.load_graph(graph, graph_uri)

    def load_initial_file(self, ttl_path, graph_uri: str) -> int:
        """Use native bulk loading for a partition in a disposable startup store."""
        target = NamedNode(graph_uri)
        with self._context_lock:
            if self._store.contains_named_graph(target):
                raise ValueError("bulk startup load requires a new named graph")
            self._store.bulk_load(path=Path(ttl_path), format=RdfFormat.TURTLE, to_graph=target)
            self._store.add_graph(target)
            self._store.flush()
            return sum(1 for _ in self._store.quads_for_pattern(None, None, None, target))

    def load_graph(self, graph, graph_uri):
        from .assertions import CTX

        target = NamedNode(graph_uri)
        self._store.add_graph(target)
        existing = {quad.subject.value for quad in self._store.quads_for_pattern(
            None, _node(RDF.type), _node(RDF.Statement), target)
            if quad.subject.value.startswith(str(CTX["Assertion/"]))}
        time_fields = {PROV_TERMS.atTime, PROV_TERMS.generatedAtTime}
        skip = set()
        for predicate in time_fields:
            for subject, value in graph.subject_objects(predicate):
                if str(subject) not in existing or not isinstance(value, rdflib.Literal):
                    continue
                # Read prior metadata before opening Oxigraph's write transaction.
                times = list(graph.objects(subject, predicate))
                prior = list(self._store.quads_for_pattern(_node(subject), _node(predicate), None, target))
                incoming = value.toPython()
                previous = _rdflib(prior[0].object).toPython() if len(prior) == 1 else None
                if (len(times) == 1 and isinstance(incoming, datetime) and incoming.tzinfo
                        and isinstance(previous, datetime) and previous.tzinfo):
                    skip.add((subject, predicate, value))
        self._store.extend(_quad(*triple, target) for triple in graph
                           if triple not in skip)
        self._store.flush()
        return len(graph)

    def graph(self, graph_uri, *, subject=None):
        target = NamedNode(graph_uri)
        graph = rdflib.Graph()
        subject_node = _node(subject) if subject is not None else None
        for quad in self._store.quads_for_pattern(subject_node, None, None, target):
            graph.add((_rdflib(quad.subject), _rdflib(quad.predicate), _rdflib(quad.object)))
        return graph

    def validate_assertions(self):
        from .contract_validate import validate_partitions

        operational = {"urn:ground_truth", "urn:context_registry", "urn:spec_registry",
                       "urn:context_ontology", "urn:context_shapes"}
        return validate_partitions({uri: self.graph(uri) for uri in self.graphs()
                                    if uri not in operational and not uri.startswith(
                                        ("urn:truth-version:", "urn:agent:"))})

    def load_directory(self, directory) -> dict:
        """Load every §4 file found in directory. Returns {graph: count}."""
        directory = Path(directory)
        result = {}
        for graph_uri, filename in GRAPH_FILES.items():
            path = directory / filename
            if path.is_file():
                result[graph_uri] = self.load_file(path, graph_uri)
        return result

    def graphs(self) -> list:
        return sorted(_bare(graph) for graph in self._store.named_graphs() if _bare(graph).startswith("urn:"))

    def count(self, graph_uri: str | None = None) -> int:
        if graph_uri is None:
            return len(self._store)
        target = NamedNode(graph_uri)
        return sum(1 for q in self._store if q.graph_name == target)

    def sparql(self, query: str) -> list:
        result = self._store.query(query)
        if isinstance(result, QueryBoolean):
            return [{"boolean": bool(result)}]
        if isinstance(result, QueryTriples):
            return [{"subject": _value(row.subject), "predicate": _value(row.predicate),
                     "object": _value(row.object)} for row in result]
        var_names = [v.value for v in result.variables]
        return [{name: _value(terms[i]) for i, name in enumerate(var_names)} for terms in (list(s) for s in result)]

    def export_graph(self, graph_uri: str, out_path) -> int:
        """Dump one Named Graph to plain Turtle. Returns triple count."""
        target = NamedNode(graph_uri)
        graph = rdflib.Graph()
        for quad in self._store:
            if quad.graph_name == target:
                graph.add((_rdflib(quad.subject), _rdflib(quad.predicate), _rdflib(quad.object)))
        Path(out_path).write_text(graph.serialize(format="turtle"), encoding="utf-8")
        return len(graph)

    def verify_metadata(self, graph_uri: str, borrowed: frozenset = frozenset()) -> list:
        """§5 metadata per subject: confidence, factType, wasGeneratedBy,
        hadPrimarySource. Returns error strings (empty = clean).

        borrowed: subject URIs defined elsewhere (e.g. deterministic
        endpoints of probabilistic edges) — exempt, mirroring the Part 2
        validator; their provenance lives in their home graph.
        """
        target = NamedNode(graph_uri)
        by_subject: dict[str, set] = {}
        for quad in self._store:
            if quad.graph_name == target:
                by_subject.setdefault(_bare(quad.subject), set()).add(_bare(quad.predicate))
        errors = []
        for subject in sorted(by_subject):
            if subject in borrowed:
                continue
            predicates = by_subject[subject]
            for prop in ("confidence", "factType"):
                if CTX + prop not in predicates:
                    errors.append("%s: missing ctx:%s in %s" % (subject, prop, graph_uri))
            for prop in ("wasGeneratedBy", "hadPrimarySource"):
                if PROV + prop not in predicates:
                    errors.append("%s: missing prov:%s in %s" % (subject, prop, graph_uri))
        return errors

    def clear(self):
        self._store.clear()
        self._store.flush()

    def close(self):
        if self._store is not None:
            self._store.flush()
            self._store = None


def _quad(subj, pred, obj, graph_name: NamedNode) -> Quad:
    return Quad(_node(subj), _node(pred), _node(obj), graph_name)


def _node(term):
    from pyoxigraph import BlankNode, Literal

    if isinstance(term, rdflib.BNode):
        return BlankNode(str(term))
    if isinstance(term, rdflib.Literal):
        if term.datatype:
            return Literal(str(term), datatype=NamedNode(str(term.datatype)))
        if term.language:
            return Literal(str(term), language=str(term.language))
        return Literal(str(term))
    return NamedNode(str(term))


def _rdflib(term):
    from pyoxigraph import BlankNode, Literal, NamedNode as OxNamed

    if isinstance(term, BlankNode):
        return rdflib.BNode(term.value)
    if isinstance(term, Literal):
        if term.language:
            return rdflib.Literal(term.value, lang=term.language)
        datatype = rdflib.URIRef(term.datatype.value) if term.datatype else None
        return rdflib.Literal(term.value, datatype=datatype)
    if isinstance(term, OxNamed):
        return rdflib.URIRef(term.value)
    return rdflib.Literal(str(term))


__all__ = ["ContractStore", "GRAPH_FILES"]

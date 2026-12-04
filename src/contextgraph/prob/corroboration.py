"""Resolve canonical RDF terms and score independently witnessed claims."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import quote, unquote

from rdflib import Dataset, Graph, Literal, Namespace, URIRef
from rdflib.namespace import OWL, PROV, RDF, RDFS, XSD
from rdflib.term import Identifier

CTX = Namespace("http://context.example.org/")
POLICY = "direct-evidence-mean-v1"
DETERMINISTIC_FILES = {
    "ofbiz_structural.ttl": "urn:ofbiz_structural",
    "airflow.ttl": "urn:airflow",
    "cicd.ttl": "urn:cicd",
}
_LITERAL_PREDICATES = {CTX.engine, CTX.businessPurpose, CTX.paramType, CTX.fieldType,
                       CTX.operatorType, CTX.scheduledAt, CTX.governingLaw}
_RELATED = {
    CTX.calls: (CTX.dependsOn, CTX.referencesService, CTX.invokesService),
    CTX.dependsOn: (CTX.referencesService,),
    CTX.referencesService: (CTX.dependsOn,),
}
_IRI = re.compile(r"""^[A-Za-z][A-Za-z0-9+.-]*:[^\s<>"{}|^`\\]+$""")
_LOCAL = re.compile(r"[\w.-]+")


def load_evidence(directory):
    """Load the deterministic contract outputs with their named-graph identities."""
    directory = Path(directory)
    paths = [(directory / filename, name) for filename, name in DETERMINISTIC_FILES.items()
             if (directory / filename).is_file()]
    if not paths:
        raise ValueError(f"no deterministic Turtle outputs found in {directory}")
    dataset = Dataset()
    for path, name in paths:
        dataset.graph(URIRef(name)).parse(path, format="turtle")
    return dataset


def load_legacy_evidence(facts, dataset=None):
    """Index resolved baseline JSONL assertions with their source evidence."""
    dataset = dataset if dataset is not None else Dataset()
    graph = dataset.graph(URIRef("urn:ofbiz_legacy"))
    for ordinal, fact in enumerate(facts):
        props, provenance = fact.get("props", {}), fact.get("prov", {})
        if fact["kind"] == "edge":
            s, p, o = (props.get(field, "") for field in ("from", "predicate", "to"))
            if not s or not p or not o or not _IRI.fullmatch(s) or not _IRI.fullmatch(o):
                continue
            source, predicate, target = URIRef(s), _term(p) or CTX[p], URIRef(o)
            graph.add((source, predicate, target))
            record = URIRef(f"urn:ofbiz_legacy:edge:{ordinal}")
            graph.add((record, RDF.subject, source))
            graph.add((record, RDF.predicate, predicate))
            graph.add((record, RDF.object, target))
        elif props.get("name") and _IRI.fullmatch(fact.get("id", "")):
            record = URIRef(fact["id"])
            graph.add((record, RDFS.label, Literal(props["name"])))
        else:
            continue
        if provenance.get("file"):
            graph.add((record, PROV.hadPrimarySource, URIRef("file:///" + quote(provenance["file"], safe="/"))))
        if provenance.get("line") is not None:
            graph.add((record, CTX.atLine, Literal(provenance["line"])))
        if provenance.get("sha256"):
            graph.add((record, CTX.sourceHash, Literal(provenance["sha256"])))
    return dataset


def _term(value):
    if value.startswith("ctx:") and re.fullmatch(r"[\w./%#~-]+", value[4:]):
        return CTX[value[4:]]
    return URIRef(value) if _IRI.fullmatch(value) else None


def _rdf_node(value):
    return value if isinstance(value, Identifier) else URIRef(value)


class _NamedEvidenceGraph:
    """Read patterns in an existing Oxigraph partition without copying it to RDFLib."""

    def __init__(self, store, name):
        from pyoxigraph import NamedNode

        self.store, self.name = store, NamedNode(name)
        self.identifier = URIRef(name)

    def triples(self, pattern):
        from ..contract_store import _node, _rdflib

        try:
            terms = tuple(_node(term) if term is not None else None for term in pattern)
        except ValueError:
            return
        for quad in self.store.quads_for_pattern(*terms, self.name):
            yield _rdflib(quad.subject), _rdflib(quad.predicate), _rdflib(quad.object)

    def __contains__(self, pattern):
        return next(self.triples(pattern), None) is not None

    def subjects(self, predicate, target):
        return (subject for subject, _, _ in self.triples((None, predicate, target)))

    def objects(self, subject, predicate):
        return (target for _, _, target in self.triples((subject, predicate, None)))

    def value(self, subject, predicate):
        return next(self.objects(subject, predicate), None)


class EvidenceIndex:
    @classmethod
    def from_store(cls, directory):
        """Read only structural, workflow and CI/CD named graphs."""
        from pyoxigraph import Store

        store = Store.read_only(str(directory))
        available = {node.value for node in store.named_graphs() if hasattr(node, "value")}
        index = cls()
        index.graphs = [_NamedEvidenceGraph(store, name) for name in DETERMINISTIC_FILES.values() if name in available]
        if not index.graphs:
            raise ValueError("no deterministic named graphs found in the Oxigraph store")
        return index

    def __init__(self, deterministic=None):
        if isinstance(deterministic, Dataset):
            self.graphs = sorted(deterministic.graphs(), key=lambda graph: str(graph.identifier))
        elif isinstance(deterministic, Graph):
            self.graphs = [deterministic]
        else:
            graph = Graph()
            for s, p, o in deterministic or ():
                if None not in (s, p, o):
                    graph.add(tuple(_rdf_node(term) for term in (s, p, o)))
            self.graphs = [graph]
        self.probabilistic = {}
        for graph in self.graphs:
            if (None, RDF.type, CTX.ProbabilisticClaim) not in graph:
                continue
            statements = {"probabilistic": set(), "deterministic": set()}
            for kind, values in statements.items():
                for kind_value in (Literal(kind), Literal(kind, datatype=XSD.string)):
                    for record in graph.subjects(CTX.factType, kind_value):
                        if (record, RDF.type, RDF.Statement) in graph:
                            values.add(tuple(graph.value(record, prop) for prop in (RDF.subject, RDF.predicate, RDF.object)))
            self.probabilistic[graph.identifier] = statements["probabilistic"] - statements["deterministic"]

    def triples(self, pattern):
        for graph in self.graphs:
            for triple in graph.triples(pattern):
                if (triple not in self.probabilistic.get(graph.identifier, ())
                        and not any(str(kind) == "probabilistic" for kind in graph.objects(triple[0], CTX.factType))):
                    yield graph, triple

    def _known(self, term):
        return (next(self.triples((term, None, None)), None) is not None
                or next(self.triples((None, None, term)), None) is not None)

    def grounding(self, text, entities, limit=24):
        """Bounded deterministic neighbors for source-local, unambiguous aliases."""
        tokens = re.findall(r"[\w.-]{3,}", text)
        names = dict.fromkeys([entity["text"] for entity in entities] + tokens)
        predicates = (RDFS.label, RDF.type, CTX.implementedBy, CTX.dependsOn, CTX.calls,
                      CTX.invokesService, CTX.referencesService)
        result, seen = [], set()
        for name in names:
            subject = self.resolve(name)
            if subject is None or subject in seen:
                continue
            seen.add(subject)
            for predicate in predicates:
                for graph, triple in self.triples((subject, predicate, None)):
                    result.append({"graph": str(graph.identifier), "triple": [term.n3() for term in triple]})
                    if len(result) >= limit:
                        return result
        return result

    def resolve(self, value, rdf_class=None):
        if not isinstance(value, str) or not value.strip():
            return None
        value = value.strip()
        explicit = _term(value)
        if explicit is not None:
            matches = {explicit} if self._known(explicit) else set()
        else:
            matches = {
                subject for predicate in (RDFS.label, CTX.qualifiedName)
                for label in (Literal(value), Literal(value, datatype=XSD.string))
                for _, (subject, _, _) in self.triples((None, predicate, label))
                if isinstance(subject, URIRef)
            }
            if _LOCAL.fullmatch(value):
                matches.update(term for term in (URIRef(value), CTX[value]) if self._known(term))
        if rdf_class is not None:
            matches = {term for term in matches if next(self.triples((term, RDF.type, rdf_class)), None)}
        return next(iter(matches)) if len(matches) == 1 else None

    def predicate(self, value):
        explicit = _term(value)
        if explicit is not None:
            return explicit
        if not _LOCAL.fullmatch(value):
            return None
        opaque = URIRef(value)
        return opaque if next(self.triples((None, opaque, None)), None) else CTX[value]

    def _method(self, method):
        """Join the contract's legacy implementation IRI to a unique AST method."""
        prefix = str(CTX["Method/"])
        if not isinstance(method, URIRef):
            return None, []
        if not str(method).startswith(prefix):
            return method, []
        qualified, separator, name = str(method)[len(prefix):].partition("#")
        if not separator:
            return None, []
        matches = {}
        for owner_edge in self.triples((None, CTX.qualifiedName, Literal(unquote(qualified)))):
            owner = owner_edge[1][0]
            for method_edge in self.triples((owner, CTX.hasMethod, None)):
                identifier = method_edge[1][2]
                for label_edge in self.triples((identifier, RDFS.label, Literal(unquote(name)))):
                    matches.setdefault(identifier, []).extend((owner_edge, method_edge, label_edge))
        if len(matches) == 1:
            return next(iter(matches.items()))
        return None, []

    def dependency_witness(self, subject, target):
        witnesses = [item for predicate in (CTX.calls, CTX.invokesService)
                     for item in self.triples((subject, predicate, target))]
        if witnesses:
            return witnesses

        if self.resolve(str(target), CTX.Service) is not None:
            sources = [(subject, [])]
            for implementation in self.triples((subject, CTX.implementedBy, None)):
                method, proof = self._method(implementation[1][2])
                if method is not None:
                    sources.append((method, [implementation, *proof]))
            for method, proof in sources:
                for call_edge in self.triples((method, CTX.hasCall, None)):
                    call = call_edge[1][2]
                    call_type = next(self.triples((call, RDF.type, CTX.Call)), None)
                    if call_type is None:
                        continue
                    invocation = list(self.triples((call, CTX.referencesService, target)))
                    if invocation:
                        witnesses.extend([*proof, call_edge, call_type, *invocation])

        # Only a literal qualified class import identifies an import target.
        for declaration in self.triples((subject, CTX.usesImport, None)):
            imported = declaration[1][2]
            if next(self.triples((imported, CTX.staticImport, Literal(True))), None):
                continue
            for target_name in self.triples((target, CTX.qualifiedName, None)):
                spelling = target_name[1][2]
                if isinstance(spelling, Literal) and self.resolve(str(spelling)) == target:
                    imports = list(self.triples((imported, CTX.imports, spelling)))
                    if imports:
                        witnesses.extend([declaration, target_name, *imports])
        return witnesses

    def conflicting(self, subject, predicate, target):
        target_pred = OWL.targetValue if isinstance(target, Literal) else OWL.targetIndividual
        result = []
        for graph, triple in self.triples((None, OWL.sourceIndividual, subject)):
            assertion = triple[0]
            other = [(assertion, RDF.type, OWL.NegativePropertyAssertion),
                     (assertion, OWL.assertionProperty, predicate), (assertion, target_pred, target)]
            if all(item in graph for item in other):
                result.extend((graph, item) for item in [triple, *other])
        return result


def _provenance(graph, triple):
    subject, predicate, target = triple
    observations = [node for node in graph.subjects(RDF.subject, subject)
                    if (node, RDF.predicate, predicate) in graph and (node, RDF.object, target) in graph]
    for node in observations or [subject]:
        files = set(graph.objects(node, PROV.hadPrimarySource)) | set(graph.objects(node, CTX.definedIn))
        lines = set(graph.objects(node, CTX.atLine))
        extractors = set(graph.objects(node, PROV.wasGeneratedBy))
        yield {
            "triple": [str(subject), str(predicate), str(target)],
            "object_term": target.n3(),
            "graph": str(graph.identifier) if isinstance(graph.identifier, URIRef) else None,
            "scope": "statement" if observations else "subject" if files else "graph",
            "observation": str(node) if observations and isinstance(node, URIRef) else None,
            "sources": sorted(map(str, files)),
            "lines": sorted(map(str, lines)),
            "extractors": sorted(map(str, extractors)),
            "source_hashes": sorted(map(str, graph.objects(node, CTX.sourceHash))),
            "locations": sorted(map(str, graph.objects(node, CTX.sourceLocation))),
            "xpaths": sorted(map(str, graph.objects(node, CTX.sourceXPath))),
            "columns": sorted(map(str, graph.objects(node, CTX.sourceColumn))),
        }


def corroborate(claims: list, deterministic) -> list:
    """Score each unique relationship once, retaining duplicate model observations."""
    index = deterministic if isinstance(deterministic, EvidenceIndex) else EvidenceIndex(deterministic)
    by_key = {}
    for claim in claims:
        s, p, o = (claim[field] for field in ("subject", "predicate", "object"))
        subject, predicate = index.resolve(s), index.predicate(p)
        target = Literal(o) if predicate in _LITERAL_PREDICATES else index.resolve(o)
        key = (subject or s, predicate or p, target if target is not None else o)
        raw = claim["confidence"]
        if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not 0 <= raw <= 1:
            raise ValueError("confidence must be a number in [0, 1]")
        observation = {"model": claim.get("model", ""), "provider": claim.get("provider", ""),
                       "model_id": claim.get("model_id", ""), "confidence": raw,
                       "evidence": list(claim.get("evidence") or [])}
        source_support = claim.get("source_support", claim.get("document_support"))
        if source_support is not None:
            observation["source_support"] = source_support
            observation["locations"] = claim.get("located_evidence") or claim.get("document_evidence", [])
        if key in by_key:
            unique = by_key[key]
            unique["model_observations"].append(observation)
            if (source_support == "DIRECT"
                    and claim.get("model") == unique.get("model")
                    and unique.get("source_support", unique.get("document_support")) == "DIRECT"):
                for field in ("located_evidence", "document_evidence"):
                    if field in claim:
                        current = unique.get(field, [])
                        unique[field] = [*current, *(item for item in claim[field] if item not in current)]
            continue

        status, evidence, counterevidence = "none", [], []
        if subject is not None and predicate is not None and target is not None:
            counterevidence = index.conflicting(subject, predicate, target)
            evidence = list(index.triples((subject, predicate, target)))
            if not evidence and predicate == CTX.dependsOn:
                evidence = index.dependency_witness(subject, target)
            if counterevidence:
                status = "conflicting"
            elif evidence:
                status = "direct"
            else:
                evidence = [witness for related in _RELATED.get(predicate, ())
                            for witness in index.triples((subject, related, target))]
                if evidence:
                    status = "partial"

        def records(witnesses):
            unique = {repr(record): record for graph, triple in witnesses for record in _provenance(graph, triple)}
            return [unique[key] for key in sorted(unique)]

        adjusted = round((raw + 1.0) / 2, 12) if status == "direct" else raw
        by_key[key] = {
            **claim, "original_confidence": raw, "confidence": adjusted, "adjusted_confidence": adjusted,
            "corroborated": status == "direct", "corroboration_status": status,
            "supportType": {"direct": "DIRECT", "partial": "INDIRECT"}.get(status, "UNRESOLVED"),
            "confidence_rule": POLICY if status == "direct" else "unchanged",
            "canonical_subject": str(subject) if subject is not None else None,
            "canonical_predicate": str(predicate) if predicate is not None else None,
            "canonical_object": str(target) if isinstance(target, URIRef) else None,
            "matched_triple": tuple(map(str, (subject, predicate, target))) if status == "direct" else None,
            "supporting_evidence": records(evidence), "conflicting_evidence": records(counterevidence),
            "model_observations": [observation],
        }
    return list(by_key.values())

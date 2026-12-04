"""Contract SHACL validation reports (PART3 Task 3.5, §7.2 3.5).

Runs PySHACL over an rdflib data graph and returns a report dict; violations
are REPORTED, never silently discarded, and this module never modifies the
data graph to "fix" them (read-only by construction: it only queries).
"""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import rdflib
from rdflib.namespace import RDF

SH = "http://www.w3.org/ns/shacl#"


def validate(data: rdflib.Graph, shapes_path) -> dict:
    """Validate data against a shapes file. Returns a report dict."""
    import pyshacl

    shapes = shapes_path if isinstance(shapes_path, rdflib.Graph) else rdflib.Graph().parse(
        str(shapes_path), format="turtle")
    before = len(data)
    conforms, results_graph, results_text = pyshacl.validate(
        data, shacl_graph=shapes, inference="none", advanced=False, inplace=True, abort_on_first=False)
    assert len(data) == before, "validation must not modify the data graph"
    violations = []
    for result in results_graph.subjects(RDF.type, rdflib.URIRef(SH + "ValidationResult")):
        violations.append({
            "focus": str(results_graph.value(result, rdflib.URIRef(SH + "focusNode"))),
            "path": str(results_graph.value(result, rdflib.URIRef(SH + "resultPath"))),
            "message": str(results_graph.value(result, rdflib.URIRef(SH + "resultMessage"))),
            "severity": str(results_graph.value(result, rdflib.URIRef(SH + "resultSeverity"))).rsplit("#", 1)[-1],
            "shape": str(results_graph.value(result, rdflib.URIRef(SH + "sourceShape"))),
        })
    violations.sort(key=lambda v: (v["message"], v["focus"]))
    return {"conforms": bool(conforms), "violations": violations, "text": results_text}


def format_console(report: dict) -> str:
    """Human-readable rendering of a validation report."""
    lines = ["SHACL validation: %s" % ("CONFORMS" if report["conforms"] else "VIOLATIONS: %d" % len(report["violations"]))]
    for violation in report["violations"]:
        lines.append("- [%s] %s (%s: %s)" % (violation["severity"], violation["message"], violation["focus"], violation["path"]))
    return "\n".join(lines) + "\n"


def validate_file(data_path, shapes_path, out_json=None) -> dict:
    """File-level entry: validate a .ttl file, optionally write JSON report."""
    import json

    data = rdflib.Graph()
    data.parse(str(data_path), format="turtle")
    report = validate(data, shapes_path)
    if out_json is not None:
        serializable = {"conforms": report["conforms"], "violations": report["violations"]}
        Path(out_json).write_text(json.dumps(serializable, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(format_console(report), end="")
    return report


def validate_disk_file(data_path, shapes_path, *, scratch=None):
    """Run the same complete PySHACL check without an in-memory data graph."""
    from pyoxigraph import RdfFormat
    from rdflib.namespace import XSD

    from .serializer import _temporary_store

    # Oxigraph returns RDF 1.1 simple literals with the xsd:string datatype.
    # Match that representation in shape terms, especially sh:in list items.
    source_shapes = shapes_path if isinstance(shapes_path, rdflib.Graph) else rdflib.Graph().parse(
        str(shapes_path), format="turtle")
    shapes = rdflib.Graph(bind_namespaces="none")
    for prefix, namespace in source_shapes.namespaces():
        shapes.bind(prefix, namespace)
    for subject, predicate, value in source_shapes:
        if isinstance(value, rdflib.Literal) and value.language is None and value.datatype is None:
            value = rdflib.Literal(str(value), datatype=XSD.string)
        shapes.add((subject, predicate, value))

    data_path = Path(data_path).resolve()
    with TemporaryDirectory(prefix=".shacl-data-", dir=scratch) as temp:
        store = _temporary_store(Path(temp))
        try:
            start = perf_counter()
            store.bulk_load(path=data_path, format=RdfFormat.TURTLE,
                            base_iri=data_path.as_uri())
            load_seconds = perf_counter() - start
            start = perf_counter()
            report = validate(store, shapes)
            report["timings_seconds"] = {"load": load_seconds, "pyshacl": perf_counter() - start}
            report["triples"] = len(store)
            return report
        finally:
            store = None


def assertion_metadata_errors(graph, record):
    """Validate provenance on a single witness without substituting subject metadata."""
    from datetime import datetime
    from decimal import Decimal
    from math import isfinite
    from rdflib import Literal, URIRef
    from rdflib.namespace import PROV, XSD
    from .assertions import CTX, REQUIRED

    def uri(value):
        text = str(value)
        return isinstance(value, URIRef) and ":" in text and not any(c.isspace() for c in text)

    def timestamp(value):
        return (isinstance(value, Literal) and value.datatype == XSD.dateTime
                and isinstance(value.toPython(), datetime) and value.toPython().tzinfo is not None)

    def confidence(value):
        number = value.toPython() if isinstance(value, Literal) else None
        if type(number) is Decimal and not number.is_finite():
            return False
        if type(number) is float and not isfinite(number):
            return False
        return type(number) in {int, float, Decimal} and 0 <= number <= 1

    def nonempty_text(value):
        return isinstance(value, Literal) and value.datatype in {None, XSD.string} and bool(str(value).strip())

    checks = {
        PROV.wasGeneratedBy: uri, PROV.hadPrimarySource: uri, PROV.atTime: timestamp,
        CTX.confidence: confidence,
        CTX.factType: lambda value: nonempty_text(value) and str(value) in {"deterministic", "probabilistic"},
        CTX.sourceLocation: nonempty_text,
        CTX.atLine: lambda value: isinstance(value, Literal) and type(value.toPython()) is int and int(value) > 0,
        CTX.sourcePage: lambda value: isinstance(value, Literal) and type(value.toPython()) is int and int(value) > 0,
        CTX.sourceXPath: lambda value: isinstance(value, Literal) and str(value).startswith("/"),
        CTX.sourceSection: nonempty_text,
    }
    errors = []
    for predicate, check in checks.items():
        values = list(graph.objects(record, predicate))
        if (predicate in REQUIRED or values) and (len(values) != 1 or not check(values[0])):
            errors.append(predicate)
    return errors


def _schema_checks(ontology, shapes=None):
    from rdflib import Literal, URIRef
    from rdflib.namespace import OWL, RDFS, XSD
    from .assertions import CTX

    classes = set(ontology.subjects(RDF.type, OWL.Class))
    objects = set(ontology.subjects(RDF.type, OWL.ObjectProperty))
    data = set(ontology.subjects(RDF.type, OWL.DatatypeProperty))
    generic = set(ontology.subjects(RDF.type, RDF.Property))
    # Membership and relationships extend the original contract's §3 declarations.
    pairs = {
        CTX.hasTask: ((CTX.DAG,), (CTX.Task,)),
        CTX.hasJob: ((CTX.Workflow,), (CTX.Job,)),
        CTX.hasStep: ((CTX.Job,), (CTX.Step,)),
        CTX.mentionsEntity: ((CTX.Document, CTX.Contract, CTX.Clause), (CTX.Entity,)),
        CTX.referencesModule: ((CTX.Filing,), (CTX.Module, CTX.BuildModule)),
        CTX.hasField: ((CTX.Entity, CTX.ViewEntity), (CTX.Field, CTX.ViewAlias)),
        CTX.relatesTo: ((CTX.Entity, CTX.ViewEntity, CTX.Relation), (CTX.Entity, CTX.ViewEntity)),
        CTX.mentionsProcess: ((CTX.Section, CTX.Filing), (CTX.Service,)),
        CTX.hasParty: ((CTX.Contract,), (CTX.Party,)),
        CTX.hasSection: ((CTX.Filing,), (CTX.Section,)),
        CTX.hasRiskFactor: ((CTX.Section,), (CTX.RiskFactor,)),
        CTX.filedBy: ((CTX.Filing,), (CTX.Organization,)),
        CTX.hasFinancialFact: ((CTX.Filing,), (CTX.FinancialFact,)),
        CTX.hasDownstream: ((CTX.Task,), (CTX.Task,)),
        CTX.usesCallable: ((CTX.Task, CTX.DAG), (CTX.PythonFunction,)),
        CTX.hasMethod: ((CTX.JavaClass,), (CTX.JavaMethod,)),
        CTX.hasCall: ((CTX.JavaMethod, CTX.JavaClass), (CTX.Call,)),
    }
    # Writers retain deliberately unresolved references as literals.
    mixed = {CTX.dependsOn, CTX.triggeredBy, CTX.usesAction, CTX.referencesService, CTX.triggersService,
             CTX.triggeredOnEntity, CTX.triggeredOnService, CTX.operatesOn, CTX.relationTo,
             CTX.viewMemberEntity, CTX.rendersView, CTX.referencesTemplate, CTX.includesTemplate,
             CTX.referencesField, CTX.classDependency, CTX.callsService}

    def declared(prop, field):
        for term in ontology.objects(prop, field):
            if choices := ontology.value(term, OWL.unionOf):
                yield from ontology.items(choices)
            elif term in classes:
                yield term

    for prop in objects - pairs.keys():
        pairs[prop] = (tuple(declared(prop, RDFS.domain)), tuple(declared(prop, RDFS.range)))
    ranges = {prop: ontology.value(prop, RDFS.range) for prop in data}
    if shapes is not None:
        from rdflib import BNode, Namespace
        from rdflib.collection import Collection

        sh = Namespace(SH)

        def allowed(shape, kinds, *, allow_literal=False):
            if len(kinds) == 1 and not allow_literal:
                shapes.add((shape, sh["class"], kinds[0]))
            else:
                alternatives = []
                for kind in kinds:
                    option = BNode()
                    shapes.add((option, sh["class"], kind))
                    alternatives.append(option)
                if allow_literal:
                    option = BNode()
                    shapes.add((option, sh.nodeKind, sh.Literal))
                    alternatives.append(option)
                head = BNode()
                Collection(shapes, head, alternatives)
                shapes.add((shape, sh["or"], head))

        for prop in objects | data | set(pairs):
            if prop in {CTX.confidence, CTX.factType}:
                continue  # AssertionShape handles the numeric family and enumerated type.
            node, value = BNode(), BNode()
            domain, targets = pairs.get(prop, ((), ()))
            shapes.add((node, sh.targetSubjectsOf, prop))
            shapes.add((node, sh.property, value))
            shapes.add((value, sh.path, prop))
            if domain:
                allowed(node, domain)
            if targets:
                allowed(value, targets, allow_literal=prop in mixed)
            elif prop in objects and prop not in mixed:
                shapes.add((value, sh.nodeKind, sh.BlankNodeOrIRI))
            elif prop in data and prop not in mixed:
                shapes.add((value, sh.nodeKind, sh.Literal))
            if ranges.get(prop):
                shapes.add((value, sh.datatype, ranges[prop]))

    def check(triple, types):
        subject, pred, obj = triple
        if pred == RDF.type and str(obj).startswith(str(CTX)) and obj not in classes:
            return "Undeclared entity class."
        if pred == RDF.type and not isinstance(obj, URIRef):
            return "rdf:type must identify a class IRI."
        if pred == RDFS.label and not isinstance(obj, Literal):
            return "rdfs:label must be a literal."
        if not str(pred).startswith(str(CTX)):
            return None
        if pred not in objects and pred not in data and pred not in generic:
            return "Undeclared contract property."
        if pred not in mixed:
            if pred in objects and isinstance(obj, Literal):
                return "Object property requires a resource."
            if pred in data and not isinstance(obj, Literal):
                return "Datatype property requires a literal."
        domain, target = pairs.get(pred, ((), ()))
        if domain and not types.get(subject, set()).intersection(domain):
            return "Relationship subject does not satisfy the declared domain."
        if target and not isinstance(obj, Literal) and not types.get(obj, set()).intersection(target):
            return "Relationship object does not satisfy the declared range."
        datatype = ranges.get(pred)
        if datatype and isinstance(obj, Literal) and (obj.datatype or XSD.string) != datatype:
            return "Literal does not satisfy the declared datatype."
        return None

    return check


def validate_partitions(partitions, *, ontology_path=None, pyshacl_check=False):
    """Report each unique payload quad and its witness validity, retaining all input."""
    from collections import defaultdict
    from rdflib import BNode, URIRef
    from rdflib.namespace import PROV
    from .assertions import CTX, OBS, REQUIRED, TERMS, is_payload, statement_of
    from .contract_store import GRAPH_FILES

    root = Path(__file__).resolve().parents[2] / "ontology"
    ontology = rdflib.Graph().parse(ontology_path or root / "contract-ontology.ttl")
    check = _schema_checks(ontology)
    types = defaultdict(set)
    for graph in partitions.values():
        for s, _, t in graph.triples((None, RDF.type, None)):
            types[s].add(t)

    totals = {"total_assertions": 0, "valid_assertions": 0, "invalid_assertions": 0, "missing_provenance": 0}
    summary, violations = {}, []

    for name in sorted(set(GRAPH_FILES) | partitions.keys()):
        graph = partitions.get(name)
        info = {**totals.fromkeys(totals, 0), "present": graph is not None, "observations": 0,
                "candidate_bridges": 0, "multiple_witness_assertions": 0, "shacl_violations": 0}
        summary[name] = info
        if graph is None:
            continue
        start = len(violations)

        def report(focus, path, message, **terms):
            violations.append({"graph": name, "focus": str(focus), "path": str(path),
                               "message": message, "severity": "Violation", **terms})

        witnesses = defaultdict(list)
        statement_nodes = set(graph.subjects(RDF.type, RDF.Statement))
        record_nodes = statement_nodes | set(graph.subjects(RDF.type, CTX.ProbabilisticClaim)) | set(
            graph.subjects(RDF.type, OBS)) | set(graph.subjects(RDF.type, CTX.BridgeCandidate))
        for record in record_nodes - set(graph.subjects(RDF.type, CTX.ProbabilisticClaim)):
            candidate = (record, RDF.type, CTX.BridgeCandidate) in graph
            if candidate:
                info["candidate_bridges"] += 1
            elif record not in statement_nodes and not str(record).startswith(str(CTX["Assertion/"])):
                # Old observations remain visible but do not prove coverage.
                continue
            else:
                info["observations"] += 1
            triple = statement_of(graph, record)
            shape_ok = (record in statement_nodes and all(len(list(graph.objects(record, p))) == 1 for p in TERMS)
                        and isinstance(triple[0], (URIRef, BNode)) and isinstance(triple[1], URIRef))
            if not shape_ok:
                report(record, RDF.Statement, "Malformed RDF statement reification.")
                continue
            metadata_errors = assertion_metadata_errors(graph, record)
            for field in metadata_errors:
                report(record, field, "Missing or malformed assertion provenance.",
                       subject=triple[0].n3(), predicate=triple[1].n3(), object=triple[2].n3())
            if candidate and triple in graph:
                report(record, RDF.Statement, "A bridge candidate must remain unasserted.")
            elif candidate:
                if problem := check(triple, types):
                    report(record, triple[1], problem)
            elif not candidate and triple not in graph:
                report(record, RDF.Statement, "Assertion witness points to a triple missing from its source partition.")
            elif not candidate:
                witnesses[triple].append(not metadata_errors)

        required = {CTX.Service: CTX.definedIn, CTX.Contract: CTX.hasClause,
                    CTX.Clause: CTX.clauseType, CTX.FinancialFact: CTX.financialEvidence,
                    CTX.RiskFactor: CTX.sourceText, CTX.BuildModule: rdflib.RDFS.label}
        for triple in graph:
            subject, predicate, obj = triple
            if subject in record_nodes or not is_payload(triple):
                continue
            info["total_assertions"] += 1
            attached = witnesses.get(triple, [])
            if len(attached) > 1:
                info["multiple_witness_assertions"] += 1
            if not any(attached):
                info["missing_provenance"] += 1
                if not attached:
                    report(subject, predicate, "Payload has no assertion-level provenance in this partition.",
                           subject=subject.n3(), predicate=predicate.n3(), object=obj.n3())
            problem = check(triple, types)
            if predicate == RDF.type and obj in required and (subject, required[obj], None) not in graph:
                problem = f"Required property {required[obj]} is absent."
            if problem:
                report(subject, predicate, problem)
            info["invalid_assertions" if problem or not attached or not all(attached) else "valid_assertions"] += 1
        info["shacl_violations"] = len(violations) - start
        for key in totals:
            totals[key] += info[key]

    report = {**totals, "graphs": summary, "conforms": not violations, "shacl_violations": len(violations),
              "violations": sorted(violations, key=lambda item: (item["graph"], item["focus"], item["path"], item["message"]))}
    if pyshacl_check:
        populated = [graph for graph in partitions.values() if len(graph)]
        if len(populated) == 1:
            union = populated[0]
        else:
            union = rdflib.Graph()
            for graph in populated:
                union += graph
        shapes = rdflib.Graph().parse(root / "contract-shapes.ttl")
        _schema_checks(ontology, shapes)
        result = validate(union, shapes)
        report["pyshacl"] = {key: result[key] for key in ("conforms", "violations")}
        report["conforms"] &= result["conforms"]
    return report

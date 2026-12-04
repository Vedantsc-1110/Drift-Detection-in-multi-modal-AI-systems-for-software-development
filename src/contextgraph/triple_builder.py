"""Build the existing ctx: contract graph from extracted facts."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import PROV, RDF, RDFS, XSD

from . import NAMESPACE
from .assertions import AssertionGraph, PreparedEvidence, evidence, observe, utc_now

CTX = Namespace("http://context.example.org/")

EXTRACTOR_BY_METHOD = {
    "xml-attribute-read": CTX.XmlEtreeExtractor,
    "xml-literal-reference": CTX.XmlEtreeExtractor,
    "tree-sitter-java": CTX.TreeSitterExtractor,
    "tree-sitter-groovy": CTX.TreeSitterExtractor,
    "freemarker-static": CTX.FreeMarkerExtractor,
    "python-ast": CTX.PythonAstExtractor,
    "yaml-read": CTX.YamlExtractor,
    "gradle-dependency-read": CTX.XmlEtreeExtractor,
}

GRAPH_AIRFLOW = "urn:airflow"
GRAPH_CICD = "urn:cicd"


def _slug(text: str) -> str:
    return quote(str(text), safe="-_.")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


@lru_cache(maxsize=2048)
def file_uri(relpath: str) -> URIRef:
    return URIRef("file:///" + quote(relpath, safe="/"))


def subject_for(kind: str, props: dict, fact_id: str = "", relpath: str = "") -> URIRef:
    """Deterministic ctx: subject URI per fact kind.

    Service and entity resources keep their name-based IRIs. Declarations
    and call sites use source-qualified identities.
    """
    if kind == "service":
        return CTX["Service/" + _slug(props.get("name", ""))]
    if kind == "service_param":
        return CTX["ServiceParam/" + _slug(props.get("service", "") or "") + "/" + _slug(props.get("name", ""))]
    if kind == "entity":
        return CTX["Entity/" + _slug(props.get("name", ""))]
    if kind == "view_entity":
        return CTX["ViewEntity/" + _slug(props.get("name", ""))]
    if kind == "entity_field":
        return CTX["Field/" + _slug(props.get("entity", "")) + "/" + _slug(props.get("name", ""))]
    if kind == "eca":
        segments = fact_id.rsplit("/", 2)
        return CTX["ECA/" + "/".join(_slug(part) for part in segments[-2:])]
    if kind == "module":
        return CTX["BuildModule/" + _slug(props["name"])]
    if kind == "template":
        return CTX["Template/" + quote(props["name"], safe="/")]
    if kind in _SITE_CLASSES and fact_id:
        digest = hashlib.sha256((relpath + "|" + fact_id).encode()).hexdigest()[:24]
        return CTX[f"{_SITE_CLASSES[kind]}/{digest}"]
    if kind == "airflow_dag":
        return CTX["DAG/" + _slug(props.get("dag_id", ""))]
    if kind == "airflow_task":
        return CTX["Task/" + _slug(props.get("dag", "")) + "/" + _slug(props.get("task_id", ""))]
    if kind == "airflow_function":
        return CTX["PythonFunction/" + _slug(fact_id.removeprefix(NAMESPACE))]
    if kind in {"cicd_workflow", "cicd_job", "cicd_step"}:
        key = _slug(props.get("name", "")) if kind == "cicd_workflow" else _slug(props.get("workflow", ""))
        if props.get("workflow_file"):
            key += "/" + _slug(props["workflow_file"])
        if kind == "cicd_workflow":
            return CTX["Workflow/" + key]
        if kind == "cicd_job":
            return CTX["Job/" + key + "/" + _slug(props.get("job_id", ""))]
        return CTX["Step/" + key + "/" + _slug(props.get("job", "")) + "/" + _slug(props.get("step_index", props.get("name", "")))]
    if kind == "edge":
        return CTX["Edge/" + _slug(props.get("predicate", "")) + "/" + _slug(props.get("from", "").rsplit("/", 1)[-1]) + "/" + _slug(props.get("to", "").rsplit("/", 1)[-1])]
    return CTX["Fact/" + _slug(props.get("name", kind))]


_SITE_CLASSES = {
    "relation": "Relation", "condition": "Condition", "eca_action": "ECAAction",
    "route": "Route", "module_dependency": "ModuleDependency",
    "java_class": "JavaClass", "java_method": "JavaMethod", "java_import": "Import", "java_call": "Call",
    "controller_event": "ControllerEvent", "controller_view": "ControllerView",
    "controller_response": "ControllerResponse", "controller_include": "ControllerInclude",
    "url_pattern": "UrlPattern", "template_reference": "TemplateReference",
    "component": "Component", "resource_loader": "ResourceLoader",
    "resource": "ComponentResource", "webapp": "Webapp", "extend_entity": "EntityExtension",
    "view_alias": "ViewAlias",
}

CLASS_BY_KIND = {
    **{kind: CTX[name] for kind, name in _SITE_CLASSES.items()},
    "module": CTX.BuildModule,
    "template": CTX.Template,
    "service": CTX.Service,
    "service_param": CTX.ServiceParam,
    "entity": CTX.Entity,
    "view_entity": CTX.ViewEntity,
    "entity_field": CTX.Field,
    "eca": CTX.ECA,
    "airflow_dag": CTX.DAG,
    "airflow_task": CTX.Task,
    "airflow_function": CTX.PythonFunction,
    "cicd_workflow": CTX.Workflow,
    "cicd_job": CTX.Job,
    "cicd_step": CTX.Step,
}

# kinds whose subjects are reified statements, not domain individuals
SKIP_SUBJECT_KINDS = {"edge", "permission_check", "param_override", "auto_attributes", "view_member", "view_link"}


def _label(kind: str, props: dict) -> str:
    for key in ("name", "dag_id", "task_id", "job_id", "uri", "import", "callee",
                "invoke", "value", "trigger_entity", "trigger_service", "service", "location", "depends_on"):
        if props.get(key):
            return str(props[key])
    return kind


def build_graph(facts: list, repo_root, generated_at: str = "", *, manifest_hashes=None,
                repository_uri=None, source_times=None) -> Graph:
    graph = AssertionGraph()
    graph.bind("ctx", CTX)
    graph.bind("prov", PROV)
    write_graph(graph, facts, repo_root, generated_at, manifest_hashes=manifest_hashes,
                repository_uri=repository_uri, source_times=source_times)
    return graph


def write_graph(graph, facts, repo_root, generated_at="", *, manifest_hashes=None,
                repository_uri=None, source_times=None):
    """Map fact dicts to a CONTRACT-style rdflib Graph (deterministic).

    Pass 1 mints a subject per domain fact with full provenance. Pass 2
    attaches edge triples between minted subjects (mirroring the §7.2 1.1
    example: hasInputParam lives on the Service subject). Edge endpoints
    without a minted subject (out-of-scope references) become Literals —
    reported, never invented as nodes.
    """
    repo_root = Path(repo_root)
    hashes: dict[str, str] = dict(manifest_hashes or {})
    observed_at = generated_at or utc_now()
    source_times = source_times or {}
    repository = URIRef(repository_uri or repo_root.resolve().as_uri())

    def source_hash(relpath: str) -> str:
        if relpath not in hashes:
            candidate = repo_root / relpath
            hashes[relpath] = sha256_file(candidate) if candidate.is_file() else ""
        return hashes[relpath]

    def stamp(subject, prov):
        relpath = prov.get("file", "")
        line = prov.get("line") or 0
        method = prov.get("method", "")
        source = file_uri(relpath)
        graph.add((subject, CTX.definedIn, source))
        graph.add((subject, CTX.atLine, Literal(int(line), datatype=XSD.integer)))
        graph.add((subject, PROV.hadPrimarySource, source))
        graph.add((subject, PROV.wasGeneratedBy, EXTRACTOR_BY_METHOD.get(method, CTX.XmlEtreeExtractor)))
        graph.add((subject, CTX.sourceLocation, Literal(f"{relpath}:{line}")))
        graph.add((subject, CTX.sourceHash, Literal(source_hash(relpath))))
        graph.add((subject, CTX.confidence, Literal(1.0, datatype=XSD.double)))
        graph.add((subject, CTX.factType, Literal("deterministic")))
        if method:
            graph.add((subject, CTX.extractionMethod, Literal(method)))
        if prov.get("column"):
            graph.add((subject, CTX.sourceColumn, Literal(prov["column"], datatype=XSD.integer)))
        if prov.get("xpath"):
            graph.add((subject, CTX.sourceXPath, Literal(prov["xpath"])))
        if generated_at:
            graph.add((subject, PROV.generatedAtTime,
                       Literal(source_times.get(relpath, generated_at), datatype=XSD.dateTime)))

    def observation(fact, subject=None, statement=None):
        kind, props, prov = fact["kind"], fact["props"], fact["prov"]
        key = json.dumps([prov["file"], prov.get("xpath"), kind, fact["id"],
                          [term.n3() for term in statement] if statement else None], ensure_ascii=False)
        record = CTX["ExtractionObservation/" + hashlib.sha256(key.encode()).hexdigest()[:24]]
        graph.add((record, RDF.type, CTX.ExtractionObservation))
        graph.add((record, RDF.value, Literal(json.dumps(props, sort_keys=True), datatype=RDF.JSON)))
        if subject is not None:
            graph.add((record, PROV.specializationOf, subject))
        if statement is not None:
            graph.add((record, RDF.type, RDF.Statement))
            for predicate, term in zip((RDF.subject, RDF.predicate, RDF.object), statement):
                graph.add((record, predicate, term))
            graph.add((record, PROV.atTime, Literal(source_times.get(prov["file"], observed_at), datatype=XSD.dateTime)))
        stamp(record, prov)

    @lru_cache(maxsize=2048)
    def make_witness(path, line, method, xpath, column, extraction_type):
        metadata = evidence(
            EXTRACTOR_BY_METHOD.get(method, CTX.XmlEtreeExtractor), file_uri(path), source_times.get(path, observed_at),
            1.0, "deterministic", f"{path}:{line}" if line else path or "source file",
            atLine=line if line and line > 0 else None, sourceXPath=xpath, sourceColumn=column,
            extractionMethod=method, sourceHash=source_hash(path),
        )
        metadata[CTX.sourceRepository] = repository
        if extraction_type:
            metadata[CTX.supportType] = Literal("DIRECT" if extraction_type == "direct" else "INDIRECT")
        return PreparedEvidence(metadata)

    def witness(prov):
        return make_witness(prov.get("file", ""), prov.get("line"), prov.get("method", ""),
                            prov.get("xpath"), prov.get("column"), prov.get("extraction_type"))

    id_to_subject = {}
    fields, dependencies, children = [], [], []
    services, methods = [], defaultdict(set)
    class_names = {fact["id"]: fact["props"].get("qualified_name") for fact in facts if fact["kind"] == "java_class"}
    method_classes = {fact["props"]["to"]: class_names.get(fact["props"]["from"]) for fact in facts
                      if fact["kind"] == "edge" and fact["props"].get("predicate") == "hasMethod"}
    entity_kinds = {"entity", "view_entity"}
    entities = {}
    field_owners = set()
    for fact in facts:
        if fact["kind"] in entity_kinds:
            name = fact["props"]["name"]
            entities[name] = subject_for(fact["kind"], fact["props"])
            field_owners.add((fact["kind"], name))
    workflow_facts = [fact for fact in facts if fact["kind"] == "cicd_workflow"]
    workflow_names = Counter(fact["props"]["name"] for fact in workflow_facts)
    workflows = {(fact["prov"]["file"], fact["props"]["name"]): fact["id"] for fact in workflow_facts}
    for fact in sorted(facts, key=lambda f: (f["kind"], f["id"])):
        kind, props, prov = fact["kind"], fact["props"], fact["prov"]
        if kind == "edge":
            continue
        if kind in SKIP_SUBJECT_KINDS:
            if prov.get("xpath"):
                observation(fact)
            continue
        relpath = prov.get("file", "")
        if kind in {"cicd_workflow", "cicd_job", "cicd_step"}:
            workflow_name = props["name"] if kind == "cicd_workflow" else props["workflow"]
            if workflow_names[workflow_name] > 1:
                props = {**props, "workflow_file": relpath}
        subject = subject_for(kind, props, fact["id"], relpath)
        previous = id_to_subject.setdefault(fact["id"], subject)
        if previous != subject:
            raise ValueError(f"fact identifier {fact['id']} maps to both {previous} and {subject}")
        with graph.witness(witness(prov)):
            graph.add((subject, RDF.type, CLASS_BY_KIND.get(kind, CTX.Fact)))
            graph.add((subject, RDFS.label, Literal(_label(kind, props))))
            _add_domain(graph, kind, subject, props, entities)
        stamp(subject, prov)
        if kind == "service" and props.get("location") and props.get("invoke"):
            services.append((subject, props, prov))
        if kind == "java_method" and (scope := method_classes.get(fact["id"])):
            methods[scope, props["name"]].add(subject)
        if prov.get("xpath"):
            observation(fact, subject)
        if kind == "entity_field":
            fields.append(("entity", props["entity"], subject, prov))
        elif kind == "view_alias":
            fields.append(("view_entity", props["view"], subject, prov))
        elif kind == "service_param":
            children.append((NAMESPACE + "service/" + props["service"], CTX.hasParameter, subject, prov))
        elif kind in {"condition", "eca_action"}:
            predicate = CTX.hasCondition if kind == "condition" else CTX.hasAction
            children.append((props["eca"], predicate, subject, prov))
        elif kind == "module_dependency" and props.get("dependency_kind"):
            dependencies.append((props, subject, prov))

    for kind, name, target, prov in fields:
        if (kind, name) in field_owners:
            with graph.witness(witness(prov)):
                graph.add((subject_for(kind, {"name": name}), CTX.hasField, target))

    for owner, predicate, child, prov in children:
        if owner in id_to_subject:
            with graph.witness(witness(prov)):
                graph.add((id_to_subject[owner], predicate, child))

    for service, props, prov in services:
        location, method = props["location"], props["invoke"]
        targets = methods[location, method] if props.get("engine") == "java" else ()
        statement = ((service, CTX.implementedBy, next(iter(targets))) if len(targets) == 1 else
                     (service, CTX.implementationReference, Literal(f"{location}#{method}")))
        graph.add(statement)
        observe(graph, statement, witness(prov))

    def workflow_edge(fact, from_id, predicate, to_id):
        source, target = id_to_subject.get(from_id), id_to_subject.get(to_id)
        if source is not None and target is not None:
            statement = (source, predicate, target)
            graph.add(statement)
            observe(graph, statement, witness(fact["prov"]))
            observation({**fact, "id": f"{fact['id']}@{predicate}", "props": {}}, statement=statement)

    for fact in facts:
        kind, props = fact["kind"], fact["props"]
        if kind == "airflow_task":
            workflow_edge(fact, NAMESPACE + "dag/" + props["dag"], CTX.hasTask, fact["id"])
        if kind in {"airflow_dag", "airflow_task"} and props.get("callable"):
            workflow_edge(fact, fact["id"], CTX.usesCallable, props["callable"])
        if kind == "cicd_job":
            workflow = workflows.get((fact["prov"]["file"], props["workflow"]))
            if workflow:
                workflow_edge(fact, workflow, CTX.hasJob, fact["id"])

    for props, declaration, prov in dependencies:
        owner = id_to_subject.get(NAMESPACE + "module/" + props["module"])
        if owner is None:
            continue
        target = props["depends_on"]
        target_node = None
        if props["dependency_kind"] == "project" and target.startswith(":applications:") and target.count(":") == 2:
            target_node = id_to_subject.get(NAMESPACE + "module/" + target.split(":")[-1])
        with graph.witness(witness(prov)):
            graph.add((owner, CTX.hasDependency, declaration))
            graph.add((owner, CTX.dependsOn, target_node if target_node is not None else Literal(target)))

    for fact in facts:
        if fact["kind"] == "edge":
            statement = _add_edge(graph, fact["props"], id_to_subject)
            if statement is None:
                continue
            observe(graph, statement, witness(fact["prov"]))
            scope = fact["props"].get("graph")
            if scope == GRAPH_AIRFLOW and statement[1] == CTX.dependsOn and isinstance(statement[2], URIRef):
                inverse = (statement[2], CTX.hasDownstream, statement[0])
                graph.add(inverse)
                observe(graph, inverse, witness(fact["prov"]))
            if scope in {GRAPH_AIRFLOW, GRAPH_CICD} or fact["prov"].get("xpath") or fact["prov"].get("method") == "freemarker-static":
                observation(fact, statement=statement)


_EDGE_PREDICATES = {
    "hasInput": CTX.hasInputParam,
    "hasOutput": CTX.hasOutputParam,
    "dependsOn": CTX.dependsOn,
    "triggeredBy": CTX.triggeredBy,
    "hasStep": CTX.hasStep,
    "usesAction": CTX.usesAction,
    "referencesService": CTX.referencesService,
    "triggersService": CTX.triggersService,
    "triggeredOnEntity": CTX.triggeredOnEntity,
    "triggeredOnService": CTX.triggeredOnService,
    "operatesOn": CTX.operatesOn,
    "relationTo": CTX.relationTo,
    "viewMemberEntity": CTX.viewMemberEntity,
    "hasEvent": CTX.hasEvent,
    "hasResponse": CTX.hasResponse,
    "rendersView": CTX.rendersView,
    "referencesTemplate": CTX.referencesTemplate,
    "includesTemplate": CTX.includesTemplate,
    "referencesField": CTX.referencesField,
    "hasMethod": CTX.hasMethod,
    "hasCall": CTX.hasCall,
    "usesImport": CTX.usesImport,
    "classDependency": CTX.classDependency,
}


_SITE_PROPERTIES = {
    "controller_event": {"type": CTX.eventType, "invoke": CTX.eventInvoke, "path": CTX.mappingPath},
    "controller_view": {"type": CTX.mappingType, "page": CTX.mappingPath, "content-type": CTX.contentType},
    "controller_response": {"type": CTX.mappingType, "value": CTX.mappingPath},
    "url_pattern": {"uri": CTX.uri, "servlet": CTX.servletName},
    "webapp": {"mount_point": CTX.mountPoint, "location": CTX.mappingPath},
}


def _add_domain(graph: Graph, kind: str, subject: URIRef, props: dict, entities) -> None:
    """Domain properties per kind (mirrors the §7.2 1.1 example shape)."""
    if kind == "service":
        if props.get("engine"):
            graph.add((subject, CTX.engine, Literal(props["engine"])))
        if props.get("description"):
            graph.add((subject, RDFS.comment, Literal(props["description"])))
    elif kind == "service_param":
        if props.get("type"):
            graph.add((subject, CTX.paramType, Literal(props["type"])))
        if props.get("mode"):
            graph.add((subject, CTX.mode, Literal(props["mode"])))
    elif kind == "entity_field":
        if props.get("type"):
            graph.add((subject, CTX.fieldType, Literal(props["type"])))
        graph.add((subject, CTX.isPrimaryKey, Literal(bool(props.get("is_primary_key", False)), datatype=XSD.boolean)))
    elif kind == "relation":
        if props.get("type"):
            graph.add((subject, CTX.relationType, Literal(props["type"])))
        if name := props.get("rel_entity_name"):
            if name in entities:
                graph.add((subject, CTX.relatesTo, entities[name]))
            else:
                graph.add((subject, CTX.relatedEntityName, Literal(name)))
        for km in props.get("key_maps", []):
            graph.add(
                (
                    subject,
                    CTX.keyMap,
                    Literal("%s->%s" % (km.get("field_name", ""), km.get("rel_field_name", ""))),
                )
            )
    elif kind == "eca":
        for key, pred in (("trigger_entity", CTX.triggerEntity), ("trigger_service", CTX.triggerService),
                          ("operation", CTX.operation), ("event", CTX.event)):
            if props.get(key):
                graph.add((subject, pred, Literal(props[key])))
    elif kind == "condition":
        for key, pred in (("field", CTX.condField), ("operator", CTX.condOperator), ("value", CTX.condValue)):
            if props.get(key):
                graph.add((subject, pred, Literal(props[key])))
    elif kind == "eca_action":
        if props.get("service"):
            graph.add((subject, CTX.callsService, CTX["Service/" + _slug(props["service"])]))
        if props.get("mode"):
            graph.add((subject, CTX.mode, Literal(props["mode"])))
    elif kind == "route":
        if props.get("uri"):
            graph.add((subject, CTX.uri, Literal(props["uri"])))
        if props.get("event_type"):
            graph.add((subject, CTX.eventType, Literal(props["event_type"])))
        if props.get("event_invoke"):
            graph.add((subject, CTX.eventInvoke, Literal(props["event_invoke"])))
    elif kind == "module_dependency":
        if props.get("depends_on"):
            graph.add((subject, CTX.dependsOnModule, Literal(props["depends_on"])))
        if props.get("configuration"):
            graph.add((subject, CTX.configuration, Literal(props["configuration"])))
    elif kind == "java_method":
        if props.get("return_type"):
            graph.add((subject, CTX.returnType, Literal(props["return_type"])))
        for param in props.get("params", []):
            graph.add((subject, CTX.hasParam, Literal("%s:%s" % (param.get("name", ""), param.get("type", "")))))
    elif kind == "java_call":
        graph.add((subject, CTX.calleeName, Literal(props["callee"])))
        if props.get("receiver"):
            graph.add((subject, CTX.receiver, Literal(props["receiver"])))
    elif kind == "java_import":
        graph.add((subject, CTX.imports, Literal(props["import"])))
        if props.get("alias"):
            graph.add((subject, CTX.importAlias, Literal(props["alias"])))
        if props.get("static"):
            graph.add((subject, CTX.staticImport, Literal(True)))
    elif kind == "java_class":
        graph.add((subject, CTX.qualifiedName, Literal(props["qualified_name"])))
    elif kind in _SITE_PROPERTIES:
        for key, predicate in _SITE_PROPERTIES[kind].items():
            if props.get(key):
                graph.add((subject, predicate, Literal(props[key])))
    elif kind in {"airflow_dag", "airflow_task", "airflow_function"}:
        _add_airflow(graph, kind, subject, props)
    elif kind in {"cicd_workflow", "cicd_job", "cicd_step"}:
        _add_workflow(graph, kind, subject, props)
    if props.get("language"):
        graph.add((subject, CTX.sourceLanguage, Literal(props["language"])))
    if kind == "module_dependency" and props.get("dependency_kind"):
        graph.add((subject, CTX.dependencyKind, Literal(props["dependency_kind"])))
        graph.add((subject, CTX.buildModule, Literal(props["module"])))


def _json_value(value):
    return Literal(json.dumps(value, sort_keys=True), datatype=RDF.JSON)


def _add_airflow(graph, kind, subject, props):
    if props.get("docstring"):
        graph.add((subject, RDFS.comment, Literal(props["docstring"])))
    if kind == "airflow_dag":
        graph.add((subject, CTX.dagId, Literal(props["dag_id"])))
        if props.get("schedule"):
            graph.add((subject, CTX.scheduledAt, Literal(props["schedule"])))
        if props.get("schedule_kind"):
            graph.add((subject, CTX.scheduleKind, Literal(props["schedule_kind"])))
        if props.get("description"):
            graph.add((subject, CTX.description, Literal(props["description"])))
        for comment in props.get("comments", []):
            graph.add((subject, CTX.sourceComment, _json_value(comment)))
    elif kind == "airflow_task":
        graph.add((subject, CTX.taskId, Literal(props["task_id"])))
        if props.get("operator"):
            graph.add((subject, CTX.operatorType, Literal(props["operator"])))
        if props.get("dag"):
            graph.add((subject, CTX.inDAG, CTX["DAG/" + _slug(props["dag"])]))


def _add_workflow(graph, kind, subject, props):
    if kind == "cicd_workflow":
        for trigger in props.get("triggers", []):
            graph.add((subject, CTX.triggerConfiguration, _json_value(trigger)))
    elif kind == "cicd_job":
        graph.add((subject, CTX.jobId, Literal(props["job_id"])))
        if props.get("uses"):
            graph.add((subject, CTX.usesWorkflow, Literal(props["uses"])))
    else:
        if props.get("step_index") is not None:
            graph.add((subject, CTX.stepIndex, Literal(props["step_index"])))
        if props.get("step_id"):
            graph.add((subject, CTX.stepId, Literal(props["step_id"])))
        if props.get("uses"):
            graph.add((subject, CTX.usesAction, Literal(props["uses"])))
        if props.get("run"):
            graph.add((subject, CTX.runCommand, Literal(props["run"])))
    if props.get("configuration"):
        graph.add((subject, CTX.automationConfiguration, _json_value(props["configuration"])))
    for key, predicate in (("env_names", CTX.environmentVariable), ("env_refs", CTX.referencesEnv),
                           ("secrets", CTX.usesSecret)):
        for name in props.get(key, []):
            graph.add((subject, predicate, Literal(name)))


def _add_edge(graph: Graph, props: dict, id_to_subject: dict):
    pred = props.get("predicate", "")
    if pred not in _EDGE_PREDICATES:
        return
    from_subj = id_to_subject.get(props.get("from", ""))
    if from_subj is None:
        return
    to_raw = props.get("to", "")
    to_subj = id_to_subject.get(to_raw)
    if to_subj is None:
        if to_raw.startswith(NAMESPACE):
            to_raw = to_raw.rsplit("/", 1)[-1]
        to_subj = Literal(to_raw)
    statement = (from_subj, _EDGE_PREDICATES[pred], to_subj)
    graph.add(statement)
    return statement


def route_filename(fact: dict) -> str:
    """Output file per fact: airflow / cicd / ofbiz_structural."""
    if fact["props"].get("graph") == GRAPH_AIRFLOW or fact["kind"] in ("airflow_dag", "airflow_task", "airflow_function"):
        return "airflow.ttl"
    if fact["props"].get("graph") == GRAPH_CICD or fact["kind"] in ("cicd_workflow", "cicd_job", "cicd_step"):
        return "cicd.ttl"
    return "ofbiz_structural.ttl"

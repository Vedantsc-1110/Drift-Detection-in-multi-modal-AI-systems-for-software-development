"""Revision 2 registries and immutable context graphs in the contract Oxigraph store."""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from rdflib import BNode, Graph, Literal, URIRef
from rdflib.namespace import PROV, RDF, RDFS, XSD

from ..assertions import CTX, OBS, is_payload, utc_now
from ..contract_store import ContractStore
from .context_scope import scope_paths
from .event_log import ContextEventLog

TRUTH = URIRef("urn:ground_truth")
REGISTRY = URIRef("urn:context_registry")
SPECS = URIRef("urn:spec_registry")
SCHEMA = URIRef("urn:context_ontology")
REGISTRY_SHAPES = URIRef("urn:context_shapes")
STATE = CTX.CurrentContext
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*\Z")
_IRI = re.compile(r"""[a-zA-Z][a-zA-Z0-9+.-]*:[^\s<>"{}|^`\\]+\Z""")
_AGENT_LISTS = {"specifications": CTX.assignedSpecification, "entities": CTX.relevantEntity,
                "services": CTX.relevantService, "documents": CTX.relevantDocument,
                "dependencies": CTX.dependsOn, "assumptions": CTX.assumes}
EARS = {"ubiquitous", "event-driven", "state-driven", "unwanted", "optional", "complex"}


def iri(value):
    if not isinstance(value, str) or not _IRI.fullmatch(value):
        raise ValueError(f"expected an absolute IRI: {value!r}")
    return URIRef(value)


def identifier(value):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError(f"invalid identifier: {value!r}")
    return value


def timestamp(value=None):
    value = value or utc_now()
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("timestamp requires a timezone")
    return Literal(value, datatype=XSD.dateTime)


def requirement(text, category):
    """Validate EARS clause structure with one obligatory shall response."""
    if not isinstance(text, str) or not isinstance(category, str) or category not in EARS:
        raise ValueError(f"invalid EARS category: {category!r}")
    normalized = " ".join(text.split())
    matched = re.fullmatch(r"(?P<subject>.+?)\s+shall\s+(?P<response>.+)", normalized, re.I)
    if not matched:
        raise ValueError("EARS requirement must include a system and a shall response")
    clause = matched["subject"]
    prefixes = {"event-driven": "when", "state-driven": "while", "unwanted": "if", "optional": "where"}
    clauses = [part.strip() for part in clause.split(",")]
    triggers = {part.split(maxsplit=1)[0].lower() for part in clauses[:-1] if len(part.split()) > 1}
    if category in prefixes and not (clause.lower().startswith(prefixes[category] + " ")
                                     and triggers == {prefixes[category]} and clauses[-1]):
        raise ValueError(f"EARS {category} wording requires a leading {prefixes[category]} clause and a system")
    if category == "ubiquitous" and clause.split()[0].lower() in prefixes.values():
        raise ValueError("EARS ubiquitous requirements have no trigger clause")
    if category == "complex" and (len(triggers.intersection(prefixes.values())) < 2 or not clauses[-1]):
        raise ValueError("EARS complex requirements require multiple trigger clauses and a system")
    if len(re.findall(r"\bshall\b", text, re.I)) != 1:
        raise ValueError("EARS requirements have exactly one shall response")
    return text.strip()


def _blocks(uri, triples):
    body = "\n".join(" ".join(term.n3() for term in row) + " ." for row in triples)
    return f"GRAPH {uri.n3()} {{\n{body}\n}}"


def _add_links(graph, subject, predicate, values):
    if isinstance(values, str):
        raise ValueError(f"expected a list of IRIs for {predicate}")
    for value in values:
        graph.add((subject, predicate, iri(value)))


class ContextRegistry:
    """Own a single writer lock for coordinated updates to the persistent quad store."""

    def __init__(self, store: ContractStore):
        self.store = store
        self._lock = store._context_lock
        self.events = ContextEventLog(store.path.with_name(store.path.name + "-events.sqlite"))
        ontology = Path(__file__).resolve().parents[3] / "ontology"
        with self._lock:
            existing = set(store.graphs())
            for name, uri in (("contract-ontology.ttl", SCHEMA), ("agent-shapes.ttl", REGISTRY_SHAPES)):
                if str(uri) not in existing:
                    store.load_file(ontology / name, str(uri))

    def _graph(self, uri):
        return self.store.graph(str(uri))

    def graph(self, uri):
        """Retrieve stored RDF terms, including literal datatypes and languages."""
        uri = iri(uri)
        if str(uri) not in self.store.graphs():
            raise KeyError(str(uri))
        return self._graph(uri)

    def _sparql_update(self, statements):
        self.store._store.update(";\n".join(statements))
        self.store._store.flush()

    def _replace(self, graph, subject, triples):
        return [f"DELETE WHERE {{ GRAPH {graph.n3()} {{ {subject.n3()} ?p ?o }} }}",
                f"INSERT DATA {{ {_blocks(graph, triples)} }}"]

    def register_project(self, project_id, name):
        project = CTX["Project/" + identifier(project_id)]
        if not isinstance(name, str) or not name.strip():
            raise ValueError("project name is required")
        item = [(project, RDF.type, CTX.Project), (project, RDFS.label, Literal(name))]
        with self._lock:
            self._sparql_update(self._replace(REGISTRY, project, item))
            self.events.log("project_registered", {"project": str(project)})
        return project

    def latest(self):
        meta = self._graph(REGISTRY)
        if (version := meta.value(STATE, CTX.currentGroundTruth)) is None:
            raise ValueError("publish ground truth before creating checkpoints")
        return {"graph": str(TRUTH), "version_graph": str(version),
                "version": str(meta.value(version, CTX.contextVersion)),
                "created_at": str(meta.value(version, PROV.generatedAtTime))}

    def _include_profiles(self, graph, meta):
        for kind in (CTX.Project, CTX.Agent):
            for node in meta.subjects(RDF.type, kind):
                fields = {RDFS.label}
                if kind == CTX.Agent:
                    fields.update({CTX.agentId, CTX.agentRole, CTX.inProject, CTX.assignedTo, *_AGENT_LISTS.values()})
                for predicate in fields:
                    graph.remove((node, predicate, None))
                for row in meta.triples((node, None, None)):
                    graph.add(row)

    def compose_ground_truth(self, graph):
        payload = self._graph(SPECS)
        payload += graph
        self._include_profiles(payload, self._graph(REGISTRY))
        return payload

    def _publication(self, graph, version, created_at, *, journal=None):
        uri = URIRef("urn:truth-version:" + identifier(version))
        meta = self._graph(REGISTRY)
        if (uri, RDF.type, CTX.Checkpoint) in meta:
            raise ValueError(f"context version {version!r} already exists")
        if journal is None:
            self._include_profiles(graph, meta)
        metadata = [(uri, RDF.type, CTX.Checkpoint), (uri, CTX.contextVersion, Literal(version)),
                    (uri, PROV.generatedAtTime, created_at), (STATE, CTX.currentGroundTruth, uri)]
        if parent := meta.value(STATE, CTX.currentGroundTruth):
            metadata.append((uri, CTX.parentContextVersion, parent))
        if journal:
            metadata += [(uri, CTX.gitCommit, Literal(journal["commit_sha"])),
                         (uri, CTX.versionDigest, Literal(journal["rdf"]["sha256"]))]
        return [f"CREATE GRAPH {uri.n3()}",
                f"INSERT DATA {{ {_blocks(uri, graph)} }}",
                f"COPY GRAPH {uri.n3()} TO GRAPH {TRUTH.n3()}",
                f"CREATE SILENT GRAPH {TRUTH.n3()}",
                f"DELETE WHERE {{ GRAPH {REGISTRY.n3()} {{ {STATE.n3()} {CTX.currentGroundTruth.n3()} ?v }} }}",
                f"INSERT DATA {{ {_blocks(REGISTRY, metadata)} }}"]

    def publish_ground_truth(self, graph, version, *, created_at=None):
        """Publish a full authored project state, retaining registered spec history."""
        with self._lock:
            payload = self._graph(SPECS)
            payload += graph
            self._sparql_update(self._publication(payload, version, timestamp(created_at)))
            result = self.latest()
            self.events.log("ground_truth_published", result)
            return result

    def publish_prepared(self, graph, manifest, *, partitions=None):
        """Atomically publish staged bytes only onto their recorded RDF parent."""
        with self._lock:
            meta = self._graph(REGISTRY)
            parent = meta.value(STATE, CTX.currentGroundTruth)
            if (str(parent) if parent else None) != manifest["parent_graph"]:
                raise ValueError("staged version no longer matches the current ground-truth parent")
            updates = self._publication(graph, manifest["version_id"],
                                        timestamp(manifest["created_at"]), journal=manifest)
            if partitions is not None:
                from ..contract_store import GRAPH_FILES

                names = {*GRAPH_FILES, "urn:bridges"}
                if partitions.keys() - names:
                    raise ValueError("unexpected named partition in staged version")
                for name in sorted(names):
                    partition = URIRef(name)
                    updates.append(f"DROP SILENT GRAPH {partition.n3()}")
                    if name in partitions:
                        updates.extend([f"CREATE GRAPH {partition.n3()}",
                                        f"INSERT DATA {{ {_blocks(partition, partitions[name])} }}"])
            self._sparql_update(updates)
            return self.latest()

    def register_specification(self, spec_id, *, project, source_document, requirements, version_id,
                               entities=(), dependencies=(), assumptions=(), constraints=(), component=None,
                               validation_status="draft", created_at=None):
        """Store a versioned specification and publish it into ground truth atomically."""
        key, project, source = identifier(spec_id), iri(project), iri(source_document)
        if validation_status not in {"draft", "validated", "rejected"}:
            raise ValueError("validation_status must be draft, validated, or rejected")
        if not requirements:
            raise ValueError("specification needs at least one requirement")
        now = timestamp(created_at)
        family = CTX["SpecSeries/" + key]
        with self._lock:
            meta = self._graph(REGISTRY)
            if (project, RDF.type, CTX.Project) not in meta and (project, RDF.type, CTX.Project) not in self._graph(TRUTH):
                raise ValueError("register the project before registering its specification")
            previous = meta.value(family, CTX.currentSpecification)
            history = self._graph(SPECS)
            version = int(history.value(previous, CTX.hasVersion)) + 1 if previous else 1
            spec = CTX[f"Specification/{key}/v{version}"]
            if previous and history.value(previous, CTX.inProject) != project:
                raise ValueError("a specification series cannot move between projects")
            rows = Graph()
            for predicate, value in ((RDF.type, CTX.Specification), (CTX.sourceIdentifier, Literal(key)),
                                     (CTX.inProject, project), (PROV.hadPrimarySource, source),
                                     (PROV.generatedAtTime, now), (CTX.hasVersion, Literal(version)),
                                     (CTX.validationStatus, Literal(validation_status))):
                rows.add((spec, predicate, value))
            if component:
                rows.add((spec, CTX.applicableComponent, iri(component)))
            for predicate, values in ((CTX.relevantEntity, entities), (CTX.dependsOn, dependencies),
                                      (CTX.assumes, assumptions), (CTX.hasConstraint, constraints)):
                _add_links(rows, spec, predicate, values)
            seen = set()
            for item in requirements:
                req_id = identifier(item["id"])
                if req_id in seen:
                    raise ValueError(f"duplicate requirement ID {req_id!r}")
                seen.add(req_id)
                node = CTX[f"Requirement/{key}/{req_id}/v{version}"]
                label = requirement(item["text"], item["category"])
                for s, p, o in ((spec, CTX.contains, node), (node, RDF.type, CTX.Requirement),
                                (node, CTX.sourceIdentifier, Literal(req_id)), (node, CTX.requirementText, Literal(label)),
                                (node, CTX.earsCategory, Literal(item["category"])),
                                (node, PROV.hadPrimarySource, iri(item.get("source_document", source)))):
                    rows.add((s, p, o))
                _add_links(rows, node, CTX.implementedBy, item.get("implemented_by", ()))
                _add_links(rows, node, PROV.wasDerivedFrom, item.get("evidence", ()))
                _add_links(rows, node, CTX.dependsOn, item.get("dependencies", ()))
                if previous:
                    for old in history.objects(previous, CTX.contains):
                        if history.value(old, CTX.sourceIdentifier) == Literal(req_id):
                            rows.add((node, CTX.supersedes, old))
            if previous:
                rows.add((spec, CTX.supersedes, previous))
            truth = self._graph(TRUTH)
            truth += rows
            update = [f"INSERT DATA {{ {_blocks(SPECS, rows)} }}"]
            update += self._replace(REGISTRY, family, [(family, CTX.currentSpecification, spec)])
            update += self._publication(truth, version_id, now)
            self._sparql_update(update)
            self.events.log("specification_published", {"specification": str(spec), "version": version_id,
                                                         "supersedes": str(previous) if previous else None})
        return spec

    def specification(self, spec_id, version=None):
        key = identifier(spec_id)
        history = self._graph(SPECS)
        node = (self._graph(REGISTRY).value(CTX["SpecSeries/" + key], CTX.currentSpecification)
                if version is None else CTX[f"Specification/{key}/v{int(version)}"])
        if not node or (node, RDF.type, CTX.Specification) not in history:
            raise KeyError(key)
        result = Graph(identifier=node)
        for subject in (node, *history.objects(node, CTX.contains)):
            for triple in history.triples((subject, None, None)):
                result.add(triple)
        return result

    def register_agent(self, agent_id, name, role, *, project, task, **scope):
        if not isinstance(name, str) or not name.strip() or not isinstance(role, str) or not role.strip():
            raise ValueError("agent name and role are required")
        unknown = scope.keys() - _AGENT_LISTS.keys()
        if unknown:
            raise ValueError(f"unknown agent scope fields: {sorted(unknown)}")
        key = identifier(agent_id)
        node, project, task = CTX["Agent/" + key], iri(project), iri(task)
        graph = Graph()
        for p, o in ((RDF.type, CTX.Agent), (RDFS.label, Literal(name)), (CTX.agentRole, Literal(role)),
                     (CTX.agentId, Literal(key)), (CTX.inProject, project), (CTX.assignedTo, task)):
            graph.add((node, p, o))
        for field, predicate in _AGENT_LISTS.items():
            _add_links(graph, node, predicate, scope.get(field, ()))
        with self._lock:
            prior = self._graph(REGISTRY)
            if (project, RDF.type, CTX.Project) not in prior and (project, RDF.type, CTX.Project) not in self._graph(TRUTH):
                raise ValueError("register the agent's project first")
            previous_project = prior.value(node, CTX.inProject)
            if previous_project and previous_project != project:
                raise ValueError("agent ID already belongs to a different project")
            self._sparql_update(self._replace(REGISTRY, node, graph))
            self.events.log("agent_registered", {"agent": key, "project": str(project), "task": str(task)})
        return self.agent(key)

    def agents(self):
        graph = self._graph(REGISTRY)
        return sorted(map(str, graph.objects(None, CTX.agentId)))

    def agent(self, agent_id):
        key = identifier(agent_id)
        graph = self._graph(REGISTRY)
        node = CTX["Agent/" + key]
        if (node, RDF.type, CTX.Agent) not in graph:
            raise KeyError(key)
        result = {"agent_id": key, "uri": str(node), "name": str(graph.value(node, RDFS.label)),
                  "role": str(graph.value(node, CTX.agentRole)), "project": str(graph.value(node, CTX.inProject)),
                  "task": str(graph.value(node, CTX.assignedTo))}
        for field, predicate in _AGENT_LISTS.items():
            result[field] = sorted(map(str, graph.objects(node, predicate)))
        checkpoint = graph.value(CTX["AgentState/" + key], CTX.currentCheckpoint)
        result["checkpoint"] = self.snapshot_info(str(checkpoint), graph=graph) if checkpoint else None
        return result

    def checkpoint(self, agent_id, *, graph=None, complete=True, created_at=None, context_version=None,
                   _updates=None, _patch_id=None):
        """Create a scoped checkpoint, or persist supplied agent context as observed."""
        if type(complete) is not bool:
            raise ValueError("complete must be a boolean")
        now = timestamp(created_at)
        with self._lock:
            agent = self.agent(agent_id)
            agent.update(_updates or {})
            latest = self.latest()
            version = context_version or latest["version"]
            version_graph = URIRef("urn:truth-version:" + identifier(version))
            meta = self._graph(REGISTRY)
            if (version_graph, RDF.type, CTX.Checkpoint) not in meta:
                raise ValueError(f"unknown ground-truth version: {version}")
            if graph is not None and context_version is None:
                raise ValueError("supplied agent context must declare its known context_version")
            truth = self._graph(version_graph)
            scope = scope_paths([truth], agent)
            payload = Graph()
            observed = set()
            input_graph = truth if graph is None else graph
            for s, p, o in input_graph:
                if graph is not None or s in scope:
                    payload.add((s, p, o))
                    if p != RDF.type or o != OBS:
                        observed.add(s)
            if graph is None:
                for witness in truth.subjects(RDF.type, OBS):
                    if truth.value(witness, RDF.subject) in scope:
                        for triple in truth.triples((witness, None, None)):
                            payload.add(triple)
                sources = {node for node in payload.objects(None, PROV.wasDerivedFrom) if isinstance(node, URIRef)}
                expanded = set()
                while sources:
                    source = sources.pop()
                    expanded.add(source)
                    for row in truth.triples((source, None, None)):
                        payload.add(row)
                        if row[1] == PROV.wasDerivedFrom and isinstance(row[2], URIRef) and row[2] not in expanded:
                            sources.add(row[2])
                pending = {obj for obj in payload.objects() if isinstance(obj, BNode)}
                visited = set()
                while pending:
                    node = pending.pop()
                    visited.add(node)
                    for triple in truth.triples((node, None, None)):
                        payload.add(triple)
                        if isinstance(triple[2], BNode) and triple[2] not in visited:
                            pending.add(triple[2])
            state = CTX["AgentState/" + agent_id]
            index = int(meta.value(state, CTX.checkpointNumber) or 0) + 1
            uri = URIRef(f"urn:agent:{agent_id}:checkpoint_{index}")
            declared = set(scope)
            missing = declared - observed
            expected = Counter((s, p) for s in scope for s, p, o in truth.triples((s, None, None))
                               if p == CTX.sourceHash or is_payload((s, p, o)))
            actual = Counter((s, p) for s, p, o in payload
                             if s in scope and (p == CTX.sourceHash or is_payload((s, p, o))))
            uncovered = [{"subject": str(s), "predicate": str(p), "expected": expected[s, p],
                          "captured": actual[s, p]} for s, p in sorted(expected - actual)]
            known_complete = complete and not missing and not uncovered
            rows = Graph()
            declaration = {key: agent[key] for key in ("task", *_AGENT_LISTS)}
            for p, o in ((RDF.type, CTX.Checkpoint), (CTX.forAgent, iri(agent["uri"])),
                         (CTX.contextVersion, Literal(version)), (PROV.generatedAtTime, now),
                         (CTX.snapshotComplete, Literal(known_complete)),
                         (CTX.scopeDeclaration, Literal(json.dumps(declaration, sort_keys=True), datatype=RDF.JSON)),
                         (CTX.scopeGaps, Literal(json.dumps(uncovered), datatype=RDF.JSON)),
                         (CTX.observed, version_graph)):
                rows.add((uri, p, o))
            _add_links(rows, uri, CTX.coveredResource, sorted(observed & declared))
            _add_links(rows, uri, CTX.missingResource, sorted(missing))
            _add_links(rows, uri, CTX.assignedSpecification, agent["specifications"])
            assumptions = set(agent["assumptions"]) | set(input_graph.objects(iri(agent["uri"]), CTX.assumes))
            _add_links(rows, uri, CTX.assumes, assumptions)
            if _patch_id:
                rows.add((uri, CTX.appliedPatch, iri(_patch_id)))
            update = [f"CREATE GRAPH {uri.n3()}", f"INSERT DATA {{ {_blocks(uri, payload)} }}"]
            update += self._replace(REGISTRY, state, [(state, CTX.currentCheckpoint, uri),
                                                       (state, CTX.checkpointNumber, Literal(index))])
            update += [f"INSERT DATA {{ {_blocks(REGISTRY, rows)} }}"]
            for key, values in (_updates or {}).items():
                subject, predicate = iri(agent["uri"]), _AGENT_LISTS[key]
                links = [(subject, predicate, iri(value)) for value in values]
                update += [f"DELETE WHERE {{ GRAPH {REGISTRY.n3()} {{ {subject.n3()} {predicate.n3()} ?v }} }}",
                           f"INSERT DATA {{ {_blocks(REGISTRY, links)} }}"]
            self._sparql_update(update)
            result = self.snapshot_info(str(uri))
            self.events.log("checkpoint_created", result)
            return result

    def snapshot_info(self, uri, *, graph=None):
        node = iri(uri)
        meta = self._graph(REGISTRY) if graph is None else graph
        agent = meta.value(node, CTX.forAgent)
        if agent is None:
            raise KeyError(uri)
        values = {"coverage": CTX.coveredResource, "missing": CTX.missingResource,
                  "specifications": CTX.assignedSpecification, "assumptions": CTX.assumes}
        declaration = meta.value(node, CTX.scopeDeclaration)
        gaps = meta.value(node, CTX.scopeGaps)
        return {"graph": str(node), "agent": str(agent), "version": str(meta.value(node, CTX.contextVersion)),
                "created_at": str(meta.value(node, PROV.generatedAtTime)),
                "complete": bool(meta.value(node, CTX.snapshotComplete).toPython()),
                "declared_scope": json.loads(str(declaration)) if declaration else {},
                "missing_facts": json.loads(str(gaps)) if gaps else [],
                **{key: sorted(map(str, meta.objects(node, predicate))) for key, predicate in values.items()}}

    def snapshots(self, agent_id):
        agent = self.agent(agent_id)
        graph = self._graph(REGISTRY)
        records = sorted(graph.subjects(CTX.forAgent, iri(agent["uri"])),
                         key=lambda node: int(str(node).rsplit("_", 1)[-1]))
        return [self.snapshot_info(str(node), graph=graph) for node in records]

    def acknowledge(self, patch, *, external_resolution=False):
        """Create the next checkpoint after an agent confirms receiving a current patch."""
        key = patch["agent_id"]
        action = patch["remediation_level"]
        if action not in {"REFRESH", "RE-BRIEF", "RE-PLAN", "ROLLBACK", "RESTART"}:
            raise ValueError("unknown patch action")
        if action in {"ROLLBACK", "RESTART"} and external_resolution is not True:
            raise ValueError("confirm external resolution before checkpointing a rollback or restart")
        with self._lock:
            agent = self.agent(key)
            if patch.get("patch_id"):
                meta = self._graph(REGISTRY)
                already = next(meta.subjects(CTX.appliedPatch, iri(patch["patch_id"])), None)
                if already:
                    raise ValueError("stale patch; already acknowledged")
            checkpoint = agent["checkpoint"]
            if (not checkpoint or checkpoint["graph"] != patch.get("from_checkpoint")
                    or self.latest()["version"] != patch["context_version"]):
                raise ValueError("stale patch; reassess against the current checkpoint and ground truth")
            meta, truth = self._graph(REGISTRY), self._graph(TRUTH)
            specs = []
            for value in agent["specifications"]:
                node = iri(value)
                spec_id = truth.value(node, CTX.sourceIdentifier)
                family = CTX["SpecSeries/" + str(spec_id)]
                specs.append(meta.value(family, CTX.currentSpecification) or node)
            canonical = {}
            clashes = set()
            for node in truth.objects(iri(agent["project"]), CTX.canonicalAssumption):
                identity = truth.value(node, CTX.about), truth.value(node, CTX.assumptionKey) or Literal("value")
                if identity in canonical:
                    clashes.add(identity)
                canonical[identity] = node
            if "Coordination Drift" in patch.get("drift_type", ()):
                assumptions = []
                rejected = {entry["assumption"] for entry in patch["invalidated_assumptions"]}
                old_context = self._graph(iri(checkpoint["graph"]))
                for value in agent["assumptions"]:
                    node = iri(value)
                    identity = (old_context.value(node, CTX.about),
                                old_context.value(node, CTX.assumptionKey) or Literal("value"))
                    assumptions.append(canonical.get(identity, node) if value in rejected and identity not in clashes else node)
            else:
                assumptions = agent["assumptions"]
            result = self.checkpoint(key, _updates={"specifications": specs, "assumptions": assumptions},
                                     _patch_id=patch.get("patch_id"))
            self.events.log("patch_acknowledged", {"agent": key, "action": action, "checkpoint": result["graph"]})
            return result

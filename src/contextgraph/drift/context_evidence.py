"""Recover comparison evidence from a checkpoint's immutable context version."""

from functools import lru_cache

from rdflib import BNode, URIRef
from rdflib.namespace import RDF

from ..assertions import CTX, OBS, statement_of
from ..bridges import _qualified_witness
from .context_scope import scope_paths

# Cross-artifact predicates that require an assertion witness. Declared workflow
# invocations and ordinary code dependency predicates also have structural producers.
_CROSS_ARTIFACT = {CTX.constrains, CTX.supports, CTX.mentionsEntity, CTX.mentionsService,
                   CTX.referencesArtifact, CTX.referencesModule}
_RECOVERY_SUBJECT_LIMIT = 256


def _evidence_status(graphs, row, *, edge=False):
    witnesses = []
    for graph in graphs:
        for node in graph.subjects(RDF.subject, row[0]):
            if (node, RDF.type, RDF.Statement) not in graph or statement_of(graph, node) != row:
                continue
            if (node, RDF.type, OBS) not in graph:
                continue
            if str(graph.value(node, CTX.bridgeStatus)) == "candidate":
                continue
            if not _qualified_witness(graph, node):
                witnesses.append(("unknown", None))
                continue
            confidence = float(graph.value(node, CTX.confidence))
            kind = str(graph.value(node, CTX.factType))
            verified = str(graph.value(node, CTX.bridgeStatus)) == "verified"
            status = "confirmed" if kind == "deterministic" or verified else "inferred"
            witnesses.append((status, confidence))
    if witnesses:
        return max(witnesses, key=lambda item: (
            {"unknown": 0, "inferred": 1, "confirmed": 2}[item[0]], item[1] if item[1] is not None else -1))
    candidate = any((node, RDF.type, CTX.BridgeCandidate) in graph or
                    str(graph.value(node, CTX.bridgeStatus)) == "candidate"
                    for graph in graphs for node in graph.subjects(RDF.subject, row[0])
                    if statement_of(graph, node) == row)
    if candidate or (edge and row[1] in _CROSS_ARTIFACT):
        return "unknown", None
    return "confirmed", None


class PartialContext:
    """Separate observed paths, historical inference and unresolved scope."""

    def __init__(self, agent, snapshot, baseline, current, scope, paths, keep_old, keep_baseline):
        checkpoint = agent["checkpoint"]
        previous = {**agent, **checkpoint["declared_scope"]}
        observed = set(map(URIRef, checkpoint["coverage"]))
        self.version = "urn:truth-version:" + checkpoint["version"]

        @lru_cache(maxsize=4096)
        def old_edge(row):
            return _evidence_status((snapshot, baseline), row, edge=True)

        @lru_cache(maxsize=4096)
        def new_edge(row):
            return _evidence_status((current,), row, edge=True)

        self.old_edge, self.new_edge = old_edge, new_edge
        self.observed = scope_paths([snapshot], previous, roots=observed,
                                    edge_allowed=lambda row: old_edge(row)[0] == "confirmed")
        historical = scope_paths([baseline], previous, roots=observed,
                                 edge_allowed=lambda row: old_edge(row)[0] == "confirmed")
        self.old = {**historical, **self.observed}
        self.new = scope_paths([current], agent, roots=observed & self.old.keys(),
                               edge_allowed=lambda row: new_edge(row)[0] == "confirmed")
        self.old_fact = lru_cache(maxsize=4096)(lambda row: _evidence_status((snapshot, baseline), row))
        self.new_fact = lru_cache(maxsize=4096)(lambda row: _evidence_status((current,), row))
        self.unknown = set()
        self.recovered = set()
        candidates = sorted(self.old, key=lambda node: (
            node not in self.observed, self.old[node]["hops"], len(self.old[node]["path"]), str(node)))
        for subject in candidates[:_RECOVERY_SUBJECT_LIMIT]:
            for row in baseline.triples((subject, None, None)):
                if (keep_baseline(row) and row not in snapshot and not isinstance(row[2], BNode)
                        and (subject, RDF.type, CTX.Assumption) not in baseline):
                    status = old_edge(row)[0] if row[1] in _CROSS_ARTIFACT else self.old_fact(row)[0]
                    if status == "confirmed":
                        self.recovered.add(row)

        self.report = {"baseline_graph": self.version, "confirmed": [], "inferred": [], "unknown": [],
                       "retrieval_limit": _RECOVERY_SUBJECT_LIMIT, "scope_open": True,
                       "retrieval_truncated": len(candidates) > _RECOVERY_SUBJECT_LIMIT}
        for node in sorted(scope):
            path = self.old.get(node) or self.new.get(node) or paths[node]
            edges = [(step, old_edge(step[:3]) if step[:3] in baseline or step[:3] in snapshot
                      else new_edge(step[:3])) for step in path["path"][1:]]
            confidence = [score for _, (_, score) in edges if score is not None]
            exists = any(keep_old(row) for row in snapshot.triples((node, None, None))) or any(
                keep_baseline(row) for row in baseline.triples((node, None, None)))
            if node in self.observed and exists:
                status, reason = "confirmed", "observed scoped path"
            elif node in self.old and exists:
                status, reason = "inferred", "typed historical path from an observed root"
            elif node in self.new and any(current.predicate_objects(node)):
                status, reason = "inferred", "typed current path from an observed root"
            elif (path["path"][0][2] in observed and any(status == "inferred" for _, (status, _) in edges)
                  and all(status != "unknown" for _, (status, _) in edges)):
                status, reason = "inferred", "probabilistic path without independent verification"
            else:
                status = "unknown"
                reason = "unresolved resource" if not exists and not any(current.predicate_objects(node)) else (
                    "no trusted path from an observed root")
            self.report[status].append({"resource": str(node), "reason": reason,
                                        "eligible_for_delta": node in self.old or node in self.new,
                                        "edge_confidence": min(confidence) if confidence else None})

    def partition(self, added, removed):
        """Keep witnesses for confirmed changes and defer unsupported deltas."""
        safe_added = {row for row in added if (row[0] in self.old or row[0] in self.new)
                      and self.new_fact(row)[0] == "confirmed"
                      and (row[1] not in _CROSS_ARTIFACT or self.new_edge(row)[0] == "confirmed")}
        safe_removed = {row for row in removed if row[0] in self.old
                        and self.old_fact(row)[0] == "confirmed"
                        and (row[1] not in _CROSS_ARTIFACT or self.old_edge(row)[0] == "confirmed")}
        self.unknown.update((added - safe_added) | (removed - safe_removed))
        return safe_added, safe_removed

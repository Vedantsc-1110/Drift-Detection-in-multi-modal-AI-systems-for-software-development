"""Trace the proposal's dependent-to-dependency paths from an agent's declared work."""

from __future__ import annotations

import heapq
from itertools import count

from rdflib import URIRef

from ..assertions import CTX

# Registry/task/requirement links establish scope without increasing the
# dependency hop count. Reverse traversal is restricted to named semantics.
FORWARD = {
    CTX.implements: 0, CTX.implementedBy: 0, CTX.contains: 0,
    CTX.applicableComponent: 0, CTX.hasConstraint: 0, CTX.assumes: 0,
    CTX.hasRequirement: 0, CTX.hasComplianceRequirement: 0,
    CTX.about: 0, CTX.dependsOn: 1, CTX.dependsOnAPI: 1, CTX.usesEnvironment: 1,
    CTX.invokesService: 1, CTX.referencesService: 1, CTX.calls: 1,
    CTX.referencesModule: 1, CTX.mentionsEntity: 0, CTX.mentionsService: 0,
    CTX.referencesArtifact: 0, CTX.hasClause: 0, CTX.belongsToConcept: 0,
    CTX.optionalDependency: 1, CTX.weakDependency: 1, CTX.providesAPI: 0,
    CTX.hasCodeArtifact: 0, CTX.relevantDocument: 0, CTX.relevantEntity: 0, CTX.relevantService: 0,
}
REVERSE = {CTX.contains: 0, CTX.supersedes: 0, CTX.constrains: 0, CTX.supports: 0,
           CTX.implementedBy: 0, CTX.applicableComponent: 0, CTX.mentionsEntity: 0, CTX.hasClause: 0}
WEAK = {CTX.optionalDependency, CTX.weakDependency}
RELATIONSHIPS = set(FORWARD) | set(REVERSE) | {CTX.assignedTo, CTX.changes, CTX.observed}


def scope_paths(graphs, agent, *, roots=None, edge_allowed=None):
    """Return the strongest then shortest evidence path to each in-scope resource."""
    queue, result, sequence = [], {}, count()
    sources = {CTX.assignedTo: [agent["task"]], CTX.assignedSpecification: agent["specifications"],
               CTX.relevantEntity: agent["entities"], CTX.relevantService: agent["services"],
               CTX.relevantDocument: agent["documents"], CTX.dependsOn: agent["dependencies"],
               CTX.assumes: agent["assumptions"]}
    agent_uri = URIRef(agent["uri"])
    for predicate, targets in sources.items():
        for target in sorted(targets):
            node = URIRef(target)
            if roots is not None and node not in roots:
                continue
            root_hops = int(predicate == CTX.dependsOn)
            heapq.heappush(queue, (False, root_hops, 1, next(sequence), node,
                                   [(agent_uri, predicate, node, "forward")]))

    while queue:
        weak, hops, length, _, node, path = heapq.heappop(queue)
        if node in result:
            continue
        result[node] = {"weak": weak, "hops": hops, "path": path}
        moves = set()
        for graph in graphs:
            for triple in graph.triples((node, None, None)):
                s, p, o = triple
                if p in FORWARD and isinstance(o, URIRef) and (edge_allowed is None or edge_allowed(triple)):
                    moves.add((o, FORWARD[p], p in WEAK, (*triple, "forward")))
            for triple in graph.triples((None, None, node)):
                s, p, o = triple
                if p in REVERSE and isinstance(s, URIRef) and (edge_allowed is None or edge_allowed(triple)):
                    moves.add((s, REVERSE[p], False, (*triple, "reverse")))
        for target, cost, optional, step in sorted(moves):
            if target not in result:
                heapq.heappush(queue, (weak or optional, hops + cost, length + 1, next(sequence),
                                       target, [*path, step]))
    return result


def impact_category(path):
    if path is None:
        return "NONE"
    if path["weak"]:
        return "LOW"
    return "HIGH" if path["hops"] <= 1 else "MEDIUM"

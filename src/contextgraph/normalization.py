"""Normalize source partitions while retaining legacy files and namespaces."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote, unquote

from rdflib import Graph

from . import NAMESPACE
from .bridges import BRIDGES_GRAPH, bridges_graph, discover_bridges, reviewed_evidence
from .contract_store import GRAPH_FILES
from .triple_builder import build_graph, route_filename

def read_partitions(directory):
    root = Path(directory)
    if not root.is_dir():
        raise ValueError(f"canonical source directory does not exist: {root}")
    partitions = {}
    for uri, name in {**GRAPH_FILES, BRIDGES_GRAPH: "bridges.ttl"}.items():
        if (path := root / name).is_file():
            partitions[uri] = Graph().parse(path, format="turtle")
    return partitions


def migrate_ofbiz(facts_path, manifest_path, *, repo_root=None):
    """Rebuild canonical assertions from the original legacy evidence ledger."""
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    timestamp = manifest.get("extracted_at")
    if not timestamp:
        raise ValueError("legacy migration requires extracted_at in the extraction manifest")
    facts = []
    with Path(facts_path).open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                fact = json.loads(line)
                if route_filename(fact) != "ofbiz_structural.ttl":
                    raise ValueError("legacy ledger contains a non-OFBiz fact")
                props = fact["props"]
                for kind, owner, prefix, separator in (
                    ("service_param", "service", "service/", "/param/"),
                    ("entity_field", "entity", "entity/", "/field/"),
                    ("view_alias", "view", "entity/", "/alias/"),
                ):
                    if fact["kind"] == kind and not props.get(owner):
                        reference = fact["id"].removeprefix(NAMESPACE + prefix)
                        name, found, _ = reference.partition(separator)
                        if not found or not name:
                            raise ValueError(f"cannot recover {owner} for {fact['id']}")
                        props[owner] = unquote(name)
                facts.append(fact)
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"invalid legacy fact on line {number}: {exc}") from exc
    if not facts:
        raise ValueError("legacy ledger contains no facts")
    hashes = {row["relpath"]: row["sha256"] for row in manifest.get("files", ()) if row.get("sha256")}
    repository = (Path(repo_root).resolve().as_uri() if repo_root else
                  "urn:ofbiz-baseline:" + quote(manifest.get("repository", "legacy"), safe=""))
    return build_graph(facts, repo_root or Path(facts_path).parent, timestamp, manifest_hashes=hashes,
                       repository_uri=repository)


def add_bridges(partitions, reviews=None):
    union = Graph()
    for name, graph in partitions.items():
        if name in GRAPH_FILES:
            union += graph
    authored = reviewed_evidence(reviews, union) if reviews else Graph()
    graph = bridges_graph(discover_bridges(union + authored))
    graph += authored
    previous = partitions.get(BRIDGES_GRAPH)
    if previous is not None:
        graph += previous
    return {**partitions, BRIDGES_GRAPH: graph}

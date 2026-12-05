"""Bounded read models for the Context Atlas Command Center."""

import json
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Annotated
from urllib.parse import unquote, urlsplit

from fastapi import HTTPException, Query
from fastapi.responses import FileResponse
from pyoxigraph import Literal

from .graph_edges import graph_edges

EVALUATION = Path(__file__).resolve().parents[2] / "evaluation" / "final-research"
RESEARCH_RESULTS = ("https://github.com/Vedantsc-1110/Drift-Detection-in-multi-modal-AI-systems-for-software-development"
                    "/tree/main/evaluation/final-research")
SOURCE_PATTERN = """{
  ?subject (prov:hadPrimarySource|ctx:definedIn) ?source .
  FILTER NOT EXISTS { ?subject a rdf:Statement }
} UNION {
  ?witness a rdf:Statement ; rdf:subject ?subject ; prov:hadPrimarySource ?source .
}
FILTER(isIRI(?subject) && isIRI(?source))
"""
TEXT_TYPES = {".java", ".groovy", ".xml", ".py", ".yaml", ".yml", ".md", ".txt",
              ".gradle", ".ftl", ".json", ".adoc", ".js", ".jsx", ".ts", ".tsx",
              ".html", ".css", ".sql", ".go", ".rs", ".rb", ".php", ".toml", ".properties"}
DOCUMENT_TYPES = {".pdf": "application/pdf",
                  ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}


def _local_source(root, source):
    if root is None:
        return None
    try:
        uri = urlsplit(source)
    except ValueError:
        return None
    if uri.scheme != "file" or uri.netloc:
        return None
    # File IRIs emitted by the extractors contain repository-relative paths.
    raw = unquote(uri.path)
    relative = PurePosixPath(raw.lstrip("/"))
    if ".." in relative.parts or any(token in raw for token in (":", chr(92), chr(0))):
        return None
    if relative.suffix.lower() not in TEXT_TYPES.union(DOCUMENT_TYPES):
        return None
    try:
        path = root.joinpath(*relative.parts).resolve()
        if path.is_relative_to(root) and path.is_file():
            return path
    except (OSError, RuntimeError, ValueError):
        return None
    return None


def _working_copy(path):
    if path is None or path.suffix.lower() not in TEXT_TYPES:
        return None
    try:
        with path.open("rb") as handle:
            data = handle.read(48_001)
    except OSError:
        return None
    return {"text": data[:48_000].decode("utf-8", errors="replace"),
            "truncated": len(data) > 48_000, "type": path.suffix.lower()[1:]}


@lru_cache(maxsize=1)
def _evaluation():
    acceptance = json.loads((EVALUATION / "acceptance.json").read_text(encoding="utf-8"))
    research = json.loads((EVALUATION / "results.json").read_text(encoding="utf-8"))
    experiments = research["experiments"]
    ofbiz = experiments["ofbiz"]
    cuad = experiments["semantics"]["cuad_expert_span_selection"]
    return {
        "test_runs": acceptance["test_runs"],
        "acceptance_commit": acceptance["git_commit"],
        "local_agent_demo": acceptance.get("live_agent_demo", {}).get("execution"),
        "ofbiz": {"inventory": ofbiz["aggregate"], "triples": ofbiz["triples"],
                  "wall_seconds": ofbiz["cold"]["wall_seconds"], "peak_bytes": ofbiz["cold"]["peak_bytes"],
                  "limitations": ofbiz["oracle_limitations"]},
        "cuad": {**{key: cuad.get(key) for key in ("n", "completed_cases", "status", "origin")},
                 "methods": {name: {key: item.get(key) for key in
                                     ("semantic_accuracy", "corroboration_rate", "unsupported_claim_rate")}
                             for name, item in cuad.get("methods", {}).items()}},
        "bridges": {name: {"query_accuracy": item["query_accuracy"],
                          "validation": {"shacl_conforms": item["validation"]["shacl_conforms"]}}
                    for name, item in experiments["graph"]["metrics"].items()},
        "bridge_review": experiments["graph"]["independent_enterprise_bridge_review"],
        "semantic_review": experiments["semantics"]["reviewed_open_ended"],
        "edgar": experiments["graph"]["sources"]["edgar"],
        "determinism": {"extraction": experiments["determinism"]["deterministic_extraction"],
                        "verdicts": {"identical": experiments["determinism"]["verdicts"]["identical"],
                                     "runs": len(experiments["determinism"]["verdicts"]["verdict_hashes"])}},
        "timing": research["timing_summary"],
    }


def attach_workbench(app, store, prefixes, browse_values, iri, edge_props, source_root):
    root = Path(source_root).resolve() if source_root else None

    @app.get("/workbench/sources")
    def sources(search: Annotated[str, Query(max_length=250)] = "", graph: str = "",
                limit: Annotated[int, Query(ge=1, le=100)] = 40,
                offset: Annotated[int, Query(ge=0, le=10000)] = 0):
        scope = browse_values(graph)
        needle = Literal(search)
        rows = store.sparql(prefixes + f"""SELECT DISTINCT ?source WHERE {{
            VALUES ?g {{ {scope} }}
            GRAPH ?g {{
                {{ ?subject (prov:hadPrimarySource|ctx:definedIn) ?source }}
                FILTER(isIRI(?source))
                FILTER(CONTAINS(LCASE(STR(?source)), LCASE({needle})))
            }}
        }} ORDER BY ?source LIMIT {limit + 1} OFFSET {offset}""")
        return {"sources": rows[:limit], "next_offset": offset + limit if len(rows) > limit else None,
                "working_copy_available": root is not None}

    @app.get("/workbench/source")
    def source(source: Annotated[str, Query(min_length=1, max_length=2048)], graph: str = ""):
        scope = browse_values(graph)
        rows = store.sparql(prefixes + f"""SELECT DISTINCT ?subject ?label ?g ?excerpt WHERE {{
            VALUES ?g {{ {scope} }}
            GRAPH ?g {{
                {{ {SOURCE_PATTERN} }}
                FILTER(STR(?source) = {Literal(source)})
                OPTIONAL {{ ?subject rdfs:label ?label }}
                OPTIONAL {{ ?subject ctx:sourceText ?text . BIND(SUBSTR(STR(?text), 1, 4000) AS ?excerpt) }}
            }}
        }} ORDER BY DESC(BOUND(?excerpt)) ?subject ?g LIMIT 41""")
        if not rows:
            raise HTTPException(404, "source is absent from the selected graph")
        excerpt = next((row["excerpt"] for row in rows if row.get("excerpt")), None)
        path = _local_source(root, source)
        return {"source": source, "subjects": [{key: value for key, value in row.items() if key != "excerpt"}
                                               for row in rows[:40]], "truncated": len(rows) > 40,
                "excerpt": excerpt, "working_copy": _working_copy(path),
                "document_download": path is not None and path.suffix.lower() in DOCUMENT_TYPES}

    @app.get("/workbench/document", include_in_schema=False)
    def document(source: Annotated[str, Query(min_length=1, max_length=2048)], graph: str = ""):
        scope = browse_values(graph)
        match = store.sparql(prefixes + f"""SELECT ?subject WHERE {{
            VALUES ?g {{ {scope} }}
            GRAPH ?g {{ {{ {SOURCE_PATTERN} }} FILTER(STR(?source) = {Literal(source)}) }}
        }} LIMIT 1""")
        path = _local_source(root, source) if match else None
        if path is None or path.suffix.lower() not in DOCUMENT_TYPES:
            raise HTTPException(404, "the registered document is unavailable under the configured root")
        return FileResponse(path, filename=path.name, media_type=DOCUMENT_TYPES[path.suffix.lower()],
                            headers={"X-Content-Type-Options": "nosniff"})

    @app.get("/workbench/evaluation")
    def evaluation():
        try:
            return _evaluation()
        except FileNotFoundError:
            return {"available": False, "reason": "Published research results are packaged on the full main branch.",
                    "results_url": RESEARCH_RESULTS}
        except (ValueError, KeyError) as exc:
            raise HTTPException(503, "published evaluation evidence is unavailable") from exc

    @app.get("/workbench/neighborhood")
    def neighborhood(uri: Annotated[str, Query(min_length=1, max_length=2048)], graph: str = ""):
        scope = browse_values(graph)
        focus = iri(uri)
        predicates = ", ".join("ctx:" + prop for prop in edge_props)
        edges = store.sparql(prefixes + f"""SELECT DISTINCT ?from ?to ?p ?g WHERE {{
            VALUES ?g {{ {scope} }}
            GRAPH ?g {{
              {{ BIND({focus} AS ?from) ?from ?p ?to }} UNION
              {{ BIND({focus} AS ?to) ?from ?p ?to }}
              FILTER(isIRI(?from) && isIRI(?to) && ?p IN ({predicates}))
            }}
        }} ORDER BY ?from ?to ?p ?g LIMIT 61""")
        ids = {uri}
        for edge in edges[:60]:
            ids.update((edge["from"], edge["to"]))
        selected = " ".join(map(iri, sorted(ids)))
        descriptions = store.sparql(prefixes + f"""SELECT ?s ?g ?class ?label ?confidence ?ft WHERE {{
            VALUES ?g {{ {scope} }} VALUES ?s {{ {selected} }}
            GRAPH ?g {{
              ?s a ?class .
              OPTIONAL {{ ?s rdfs:label ?label }}
              OPTIONAL {{ ?s ctx:confidence ?confidence }}
              OPTIONAL {{ ?s ctx:factType ?ft }}
            }}
        }} ORDER BY ?s ?g ?class LIMIT 300""")
        nodes = {}
        for row in descriptions:
            subject = row["s"]
            label = row["label"] or subject.rsplit("/", 1)[-1].rsplit("#", 1)[-1]
            nodes.setdefault(subject, {"id": subject, "label": label, "class": row["class"],
                                       "graph": row["g"], "confidence": row["confidence"], "factType": row["ft"]})
        return {"nodes": list(nodes.values()), "truncated": len(edges) > 60 or len(descriptions) == 300,
                "edges": graph_edges(store, prefixes, [
                    edge for edge in edges[:60] if edge["from"] in nodes and edge["to"] in nodes])}

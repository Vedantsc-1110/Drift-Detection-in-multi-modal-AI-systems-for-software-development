"""FastAPI graph explorer, predefined queries, and context monitoring."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from pyoxigraph import Literal

from .monitoring import attach_monitoring, current_version, public_graphs
from .query_budget import QueryBudget
from .graph_edges import graph_edges
from .workbench import attach_workbench
from .extension_bridge import attach_extension_bridge

DASHBOARD_PATH = Path(__file__).resolve().parent.parent.parent / "dashboard" / "index.html"

PREFIXES = """PREFIX ctx: <http://context.example.org/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX prov: <http://www.w3.org/ns/prov#>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
"""

# Q2 reads input/output *parameters* as the read/write proxy: the contract
# vocabulary has no Service→Entity data-flow property, so parameter names
# are the answerable surface (documented limitation, not a silent gap).
QUERIES = {
    # 1. Services defined in the Order component (via source path).
    "order_services": PREFIXES + """SELECT ?service WHERE {
      GRAPH <urn:ofbiz_structural> {
        ?s a ctx:Service ; rdfs:label ?service ; ctx:definedIn ?src .
        FILTER(CONTAINS(STR(?src), "/order/")) } } ORDER BY ?service""",
    # 2. createInvoice input/output parameter names.
    "invoice_io": PREFIXES + """SELECT ?param WHERE {
      GRAPH <urn:ofbiz_structural> {
        ?service rdfs:label "createInvoice" .
        { ?service ctx:hasInputParam ?p } UNION { ?service ctx:hasOutputParam ?p }
        ?p rdfs:label ?param } } ORDER BY ?param""",
    # 3. DAGs with a task invoking findOrders.
    "dags_for_findorders": PREFIXES + """SELECT DISTINCT ?dag WHERE {
      GRAPH <urn:airflow> { ?d a ctx:DAG ; rdfs:label ?dag ; ctx:hasTask ?task }
      GRAPH <urn:bridges> { ?task ctx:invokesService ?service }
      GRAPH <urn:ofbiz_structural> { ?service rdfs:label "findOrders" } }""",
    # 4. Policies constraining createInvoice.
    "policies_for_invoice": PREFIXES + """SELECT ?policy WHERE {
      GRAPH <urn:bridges> { ?node ctx:constrains ?service }
      GRAPH <urn:ofbiz_semantic> { ?node rdfs:label ?policy }
      GRAPH <urn:ofbiz_structural> { ?service rdfs:label "createInvoice" } }""",
    # 5. Contracts mentioning entities defined in the Order component
    # (directly on the contract or through its clauses).
    "contracts_for_order": PREFIXES + """SELECT DISTINCT ?contract WHERE {
      GRAPH <urn:cuad> { ?c rdfs:label ?contract .
        { ?c ctx:mentionsEntity ?entity } UNION
        { ?c ctx:hasClause ?clause . ?clause ctx:mentionsEntity ?entity } }
      GRAPH <urn:ofbiz_structural> { ?entity ctx:definedIn ?src .
        FILTER(CONTAINS(STR(?src), "/order/")) } }""",
    # 6. Probabilistic facts with confidence below 0.7.
    "low_confidence": PREFIXES + """SELECT ?subject ?confidence WHERE {
      GRAPH ?g { ?subject ctx:confidence ?confidence ;
        ctx:factType "probabilistic" ; rdfs:label ?label .
        FILTER(?confidence < 0.7) } } ORDER BY ?subject""",
}


class SparqlBody(BaseModel):
    query: str = Field(min_length=1, max_length=16000)
    limit: int = Field(default=200, ge=1, le=1000)


# --- §4.2 dashboard data layer (the dashboard's query surface) ---

CONFIDENCE_BANDS = {"high": 0.85, "medium": 0.60, "all": 0.0}
EDGE_PROPS = ("invokesService", "constrains", "mentionsEntity",
              "referencesModule", "relatedTo", "dependsOn", "hasTask", "hasJob", "usesCallable",
              "referencesService", "hasEvent", "hasResponse", "rendersView", "referencesTemplate",
              "includesTemplate", "hasDependency", "hasMethod", "hasCall", "usesImport",
              "hasStep", "hasInputParam", "hasOutputParam", "belongsToConcept",
              "calls", "implementedBy", "hasField", "relatesTo", "hasClause",
              "hasParameter", "imports", "mentionsProcess", "mentionsService", "referencesArtifact",
              "hasCodeArtifact", "assignedTo", "implements", "contains", "hasRequirement",
              "hasComplianceRequirement", "providesAPI",
              "dependsOnAPI", "usesEnvironment", "optionalDependency", "weakDependency", "supersedes")
NODE_LIMIT, EDGE_LIMIT = 300, 1200


def _iri(value: str) -> str:
    """Validate an absolute RDF IRI before embedding it in SPARQL."""
    # Reject SPARQL delimiters and controls at the input boundary.
    if (not re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:.+", value)
            or re.search(r'[<>"{}|^`\\\x00-\x20]', value)):
        raise HTTPException(status_code=400, detail="invalid graph or node URI")
    return "<" + value + ">"


def _nodes_query(fact_type, min_confidence, graphs, search, source=""):
    filters = ["""?s a ?class . FILTER(isIRI(?s))
        FILTER(?class NOT IN (rdf:Statement, prov:Entity, ctx:ExtractionObservation, ctx:BridgeCandidate, ctx:ProbabilisticClaim))
        OPTIONAL { ?s rdfs:label ?recordedLabel }
        OPTIONAL { ?s ctx:confidence ?confidence }
        OPTIONAL { ?s ctx:factType ?ft }
        BIND(COALESCE(?recordedLabel, REPLACE(STR(?s), "^.*[/#]", "")) AS ?label)"""]
    if fact_type != "both":
        filters.append(f'FILTER(?ft = "{fact_type}")')
    if min_confidence:
        filters.append(f"FILTER(?confidence >= {min_confidence})")
    if search:
        filters.append(f"FILTER(CONTAINS(LCASE(?label), LCASE({Literal(search)})))")
    if source:
        filters.append(f"""FILTER EXISTS {{
            {{ ?s prov:hadPrimarySource ?src }} UNION
            {{ ?s ctx:definedIn ?src }} UNION
            {{ ?w rdf:subject ?s ; prov:hadPrimarySource ?src }}
            FILTER(CONTAINS(LCASE(STR(?src)), LCASE({Literal(source)})))
        }}""")
    values = " ".join(map(_iri, graphs))
    return PREFIXES + f"""SELECT ?s ?label ?class ?confidence ?ft ?g WHERE {{
      VALUES ?g {{ {values} }} GRAPH ?g {{ {' '.join(filters)} }}
    }} ORDER BY ?s ?g ?class LIMIT {NODE_LIMIT + 1}"""


def _edges_query(node_uris, graphs):
    values = " ".join(map(_iri, node_uris))
    members = ", ".join("ctx:" + p for p in EDGE_PROPS)
    scopes = " ".join(map(_iri, graphs))
    return PREFIXES + f"""SELECT DISTINCT ?from ?p ?to ?g WHERE {{
      VALUES ?g {{ {scopes} }} VALUES ?from {{ {values} }} VALUES ?to {{ {values} }}
      GRAPH ?g {{ ?from ?p ?to . FILTER(?p IN ({members})) }}
    }} ORDER BY ?from ?p ?to ?g LIMIT {EDGE_LIMIT + 1}"""


def _check_name(service: str) -> None:
    if not service.strip() or len(service) > 250 or any(ord(c) < 32 for c in service) or chr(34) in service or chr(92) in service:
        raise HTTPException(status_code=400, detail="invalid service name")


def create_app(store, *, data_info: dict | None = None, context_registry=None, intent_shapes=None,
               orchestrator=None, lifespan=None, query_timeout=5.0, source_root=None) -> FastAPI:
    """Build the §4.1 API bound to a ContractStore."""
    app = FastAPI(title="Enterprise Context API", lifespan=lifespan)
    budget = QueryBudget(store, timeout=query_timeout)

    def sources(graph=""):
        if graph:
            if not graph.startswith("urn:"):
                raise HTTPException(400, "invalid graph")
            return [graph]
        available = public_graphs(store, context_registry)
        return ["urn:ground_truth"] if "urn:ground_truth" in available else available

    def partition_values(*partitions):
        graph_uris = ("urn:ground_truth",) if current_version(context_registry) else partitions
        return " ".join(map(_iri, graph_uris))

    def browse_values(graph):
        return " ".join(map(_iri, [graph] if graph else sources()))

    @app.get("/", include_in_schema=False)
    def home(request: Request):
        return RedirectResponse(request.scope.get("root_path", "") + "/command-center")

    @app.get("/graph/summary")
    def graph_summary():
        graphs = " ".join(map(_iri, public_graphs(store, context_registry)))
        rows = store.sparql(f"""SELECT ?g (COUNT(?s) AS ?count) WHERE {{
          VALUES ?g {{ {graphs} }} OPTIONAL {{ GRAPH ?g {{ ?s ?p ?o }} }}
        }} GROUP BY ?g ORDER BY ?g""")
        return {"mode": (data_info or {}).get("mode", "local"),
                "source": (data_info or {}).get("source", "Connected local graph store"),
                "liveMonitoring": context_registry is not None,
                "contextVersion": current_version(context_registry),
                "graphs": [{"id": row["g"], "triples": int(row["count"])} for row in rows]}

    @app.post("/sparql")
    async def sparql(body: SparqlBody):
        return await budget.query(body.query, body.limit)

    @app.get("/services/order")
    def order_services():
        return {"rows": store.sparql(PREFIXES + f"""SELECT DISTINCT ?service WHERE {{
          VALUES ?g {{ {partition_values("urn:ofbiz_structural")} }}
          GRAPH ?g {{ ?s a ctx:Service ; rdfs:label ?service ; ctx:definedIn ?src .
                     FILTER(CONTAINS(STR(?src), "/order/")) }}
        }} ORDER BY ?service LIMIT 200""")}

    @app.get("/services/createInvoice/io")
    def invoice_io():
        return {"rows": store.sparql(PREFIXES + f"""SELECT DISTINCT ?param WHERE {{
          VALUES ?code {{ {partition_values("urn:ofbiz_structural")} }}
          GRAPH ?code {{
            ?service a ctx:Service ; rdfs:label "createInvoice" ;
              (ctx:hasInputParam|ctx:hasOutputParam) ?parameter .
            ?parameter rdfs:label ?param
          }}
        }} ORDER BY ?param LIMIT 200""")}

    @app.get("/dags/for-service")
    def dags_for_service(service: str = "findOrders"):
        _check_name(service)
        return {"rows": store.sparql(PREFIXES + f"""SELECT DISTINCT ?dag WHERE {{
          VALUES ?flow {{ {partition_values("urn:airflow")} }}
          VALUES ?link {{ {partition_values("urn:bridges", "urn:airflow")} }}
          VALUES ?code {{ {partition_values("urn:ofbiz_structural")} }}
          GRAPH ?flow {{ ?d a ctx:DAG ; rdfs:label ?dag ; ctx:hasTask ?task .
                         ?task ctx:dependsOn* ?caller }}
          GRAPH ?link {{ ?caller (ctx:invokesService|ctx:referencesService) ?service }}
          GRAPH ?code {{ ?service a ctx:Service ; rdfs:label {Literal(service)} }}
        }} ORDER BY ?dag LIMIT 200""")}

    @app.get("/services/dependencies")
    def dependencies(service: str):
        _check_name(service)
        return {"rows": store.sparql(PREFIXES + f"""SELECT DISTINCT ?dependency ?via ?label WHERE {{
          VALUES ?code {{ {partition_values("urn:ofbiz_structural")} }}
          VALUES ?link {{ {partition_values("urn:ofbiz_structural", "urn:ofbiz_semantic", "urn:bridges")} }}
          GRAPH ?code {{ ?service a ctx:Service ; rdfs:label {Literal(service)} }}
          {{ VALUES ?via {{ ctx:dependsOn ctx:referencesService ctx:invokesService ctx:calls }}
             GRAPH ?link {{ ?service ?via ?dependency }}
          }} UNION {{
             GRAPH ?link {{ ?service ctx:implementedBy/ctx:hasCall/ctx:referencesService ?dependency }}
             BIND(ctx:referencesService AS ?via)
          }}
          OPTIONAL {{ GRAPH ?code {{ ?dependency rdfs:label ?label }} }}
        }} ORDER BY ?dependency ?via LIMIT 200""")}

    @app.get("/documents/for-service")
    def documents_for_service(service: str):
        _check_name(service)
        return {"rows": store.sparql(PREFIXES + f"""SELECT DISTINCT ?document ?title WHERE {{
          VALUES ?code {{ {partition_values("urn:ofbiz_structural")} }}
          VALUES ?docs {{ {partition_values("urn:document_semantic")} }}
          VALUES ?link {{ {partition_values("urn:document_semantic", "urn:bridges")} }}
          GRAPH ?code {{ ?service a ctx:Service ; rdfs:label {Literal(service)} }}
          GRAPH ?docs {{ ?document a ctx:Document ; rdfs:label ?title }}
          GRAPH ?link {{ ?document (ctx:mentionsService|ctx:referencesService) ?service }}
        }} ORDER BY ?title LIMIT 200""")}

    @app.get("/contracts/for-entity")
    def contracts_for_entity(entity: str):
        _check_name(entity)
        return {"rows": store.sparql(PREFIXES + f"""SELECT DISTINCT ?contract ?title WHERE {{
          VALUES ?code {{ {partition_values("urn:ofbiz_structural")} }}
          VALUES ?contracts {{ {partition_values("urn:cuad")} }}
          VALUES ?links {{ {partition_values("urn:cuad", "urn:bridges")} }}
          GRAPH ?code {{
            VALUES ?kind {{ ctx:Entity ctx:ViewEntity }}
            ?entity a ?kind ; rdfs:label {Literal(entity)} .
          }}
          GRAPH ?contracts {{ ?contract a ctx:Contract ; rdfs:label ?title }}
          {{ GRAPH ?links {{ ?contract ctx:mentionsEntity ?entity }} }} UNION {{
            GRAPH ?contracts {{ ?contract ctx:hasClause ?clause }}
            GRAPH ?links {{ ?clause ctx:mentionsEntity ?entity }}
          }}
        }} ORDER BY ?title LIMIT 200""")}

    @app.get("/policies/for-service")
    def policies_for_service(service: str = "createInvoice"):
        _check_name(service)
        return {"rows": store.sparql(PREFIXES + f"""SELECT DISTINCT ?policy WHERE {{
          VALUES ?code {{ {partition_values("urn:ofbiz_structural")} }}
          VALUES ?docs {{ {partition_values("urn:ofbiz_semantic", "urn:document_semantic")} }}
          VALUES ?links {{ {partition_values("urn:bridges", "urn:ofbiz_semantic", "urn:document_semantic")} }}
          GRAPH ?code {{ ?service a ctx:Service ; rdfs:label {Literal(service)} }}
          GRAPH ?links {{ ?node ctx:constrains ?service }}
          GRAPH ?docs {{ ?node a ctx:Policy ; rdfs:label ?policy }}
        }} ORDER BY ?policy LIMIT 200""")}

    @app.get("/contracts/for-module")
    def contracts_for_module(module: str = "order"):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", module):
            raise HTTPException(400, "invalid module name")
        return {"rows": store.sparql(PREFIXES + f"""SELECT DISTINCT ?contract WHERE {{
          VALUES ?code {{ {partition_values("urn:ofbiz_structural")} }}
          VALUES ?contracts {{ {partition_values("urn:cuad")} }}
          VALUES ?links {{ {partition_values("urn:cuad", "urn:bridges")} }}
          GRAPH ?code {{
            VALUES ?kind {{ ctx:Entity ctx:ViewEntity }}
            ?entity a ?kind ; ctx:definedIn ?source .
            FILTER(CONTAINS(LCASE(STR(?source)), {Literal("/" + module.lower() + "/")}) ||
                   STRENDS(LCASE(STR(?source)), {Literal("/" + module.lower() + "-entitymodel.xml")}))
          }}
          GRAPH ?contracts {{ ?owner a ctx:Contract ; rdfs:label ?contract }}
          {{ GRAPH ?links {{ ?owner ctx:mentionsEntity ?entity }} }} UNION {{
            GRAPH ?contracts {{ ?owner ctx:hasClause ?clause }}
            GRAPH ?links {{ ?clause ctx:mentionsEntity ?entity }}
          }}
        }} ORDER BY ?contract LIMIT 200""")}

    @app.get("/facts/low-confidence")
    def low_confidence(threshold: Annotated[float, Query(ge=0, le=1)] = 0.7):
        return {"rows": store.sparql(PREFIXES + f"""SELECT DISTINCT ?subject ?confidence WHERE {{
          VALUES ?g {{ {browse_values("")} }}
          GRAPH ?g {{
            {{ ?subject ctx:confidence ?confidence ; ctx:factType "probabilistic" ; rdfs:label ?label }}
            UNION {{
              ?record a ctx:ExtractionObservation, rdf:Statement ; rdf:subject ?subject ;
                ctx:confidence ?confidence ; ctx:factType "probabilistic"
            }}
            FILTER(?confidence < {float(threshold)})
          }}
        }} ORDER BY ?subject ?confidence LIMIT 200""")}

    @app.get("/graph/nodes")
    def graph_nodes(confidence: str = "all", factType: str = "both",
                    graph: str = "", search: Annotated[str, Query(max_length=250)] = "",
                    source: Annotated[str, Query(max_length=250)] = ""):
        """§4.2 node/edge payload honoring dashboard filters."""
        if confidence not in CONFIDENCE_BANDS:
            raise HTTPException(status_code=400, detail="invalid confidence band")
        if factType not in ("deterministic", "probabilistic", "both"):
            raise HTTPException(status_code=400, detail="invalid factType")
        visible = sources(graph)
        rows = store.sparql(_nodes_query(factType, CONFIDENCE_BANDS[confidence], visible, search, source))
        truncated = len(rows) > NODE_LIMIT
        rows = rows[:NODE_LIMIT]
        node_ids = {r["s"] for r in rows}
        by_id = {}
        for row in rows:
            uri = row["s"]
            membership = row.get("g", graph)
            if uri not in by_id:
                by_id[uri] = {"id": uri, "label": row["label"], "class": row["class"],
                              "confidence": row["confidence"], "factType": row["ft"],
                              "graph": membership, "graphs": [], "classes": []}
            node = by_id[uri]
            if membership not in node["graphs"]:
                node["graphs"].append(membership)
            if row["class"] not in node["classes"]:
                node["classes"].append(row["class"])
        nodes = list(by_id.values())
        edges = []
        if node_ids:
            edge_rows = store.sparql(_edges_query(sorted(node_ids), visible))
            truncated |= len(edge_rows) > EDGE_LIMIT
            edges = graph_edges(store, PREFIXES, [row for row in edge_rows[:EDGE_LIMIT] if row["to"] in node_ids])
        return {"nodes": nodes, "edges": edges, "truncated": truncated}

    @app.get("/node")
    def node_provenance(uri: str, graph: str = ""):
        """§4.2 provenance panel payload for one node."""
        subject = _iri(uri)
        scope = browse_values(graph)
        query = PREFIXES + """SELECT ?label ?class ?confidence ?ft ?extractedBy ?source ?line ?location ?generatedBy ?generatedAt ?g WHERE {
          VALUES ?g { %s }
          GRAPH ?g { %s a ?class .
            OPTIONAL { %s rdfs:label ?label }
            OPTIONAL { %s ctx:confidence ?confidence }
            OPTIONAL { %s ctx:factType ?ft }
            OPTIONAL { %s ctx:extractedBy ?extractedBy }
            OPTIONAL { %s prov:hadPrimarySource ?source }
            OPTIONAL { %s ctx:atLine ?line }
            OPTIONAL { %s ctx:sourceLocation ?location }
            OPTIONAL { %s prov:wasGeneratedBy ?generatedBy }
            OPTIONAL { %s prov:generatedAtTime ?generatedAt }
          } } ORDER BY ?g ?class LIMIT 1""" % (scope, *((subject,) * 10))
        rows = store.sparql(query)
        if not rows:
            raise HTTPException(status_code=404, detail="unknown node")
        return JSONResponse({"uri": uri, **rows[0], "graph": rows[0].get("g") or graph})

    @app.get("/assertions")
    def assertion_provenance(subject: str, predicate: str = "", graph: str = "", object: str = ""):
        """Return statement witnesses, including source coordinates and bridge status."""
        match = ("VALUES ?predicate { %s }" % _iri(predicate)) if predicate else ""
        if object:
            match += " VALUES ?object { %s }" % _iri(object)
        scope = browse_values(graph)
        query = PREFIXES + """PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
          SELECT ?record ?predicate ?object ?partition ?source ?location ?extractor ?time
                 ?confidence ?factType ?line ?xpath ?page ?section ?bridgeStatus
                 ?supportType ?modelId ?originalConfidence ?sourceHash ?relationshipLabel WHERE {
            VALUES ?partition { %s }
            GRAPH ?partition {
              ?record a rdf:Statement ; rdf:subject %s ; rdf:predicate ?predicate ; rdf:object ?object .
              %s
              OPTIONAL { ?record prov:hadPrimarySource ?source }
              OPTIONAL { ?record prov:wasGeneratedBy ?extractor }
              OPTIONAL { ?record prov:atTime ?time }
              OPTIONAL { ?record ctx:sourceLocation ?location }
              OPTIONAL { ?record ctx:confidence ?confidence }
              OPTIONAL { ?record ctx:factType ?factType }
              OPTIONAL { ?record ctx:atLine ?line }
              OPTIONAL { ?record ctx:sourceXPath ?xpath }
              OPTIONAL { ?record ctx:sourcePage ?page }
              OPTIONAL { ?record ctx:sourceSection ?section }
              OPTIONAL { ?record ctx:bridgeStatus ?bridgeStatus }
              OPTIONAL { ?record ctx:supportType ?supportType }
              OPTIONAL { ?record ctx:modelId ?modelId }
              OPTIONAL { ?record ctx:originalConfidence ?originalConfidence }
              OPTIONAL { ?record ctx:sourceHash ?sourceHash }
              OPTIONAL { ?record ctx:relationshipLabel ?relationshipLabel }
            }
          } ORDER BY ?record ?partition LIMIT 200""" % (scope, _iri(subject), match)
        rows = store.sparql(query)
        for row in rows:
            row["partition"] = row["partition"] or graph
        return {"assertions": rows}

    @app.get("/dashboard", response_class=HTMLResponse)
    def dashboard():
        page = DASHBOARD_PATH.read_text(encoding="utf-8")
        return HTMLResponse(page)

    @app.get("/command-center", response_class=HTMLResponse)
    def command_center():
        return HTMLResponse(DASHBOARD_PATH.with_name("command-center.html").read_text(encoding="utf-8"))

    @app.get("/assets/{name}", include_in_schema=False)
    def dashboard_asset(name: str):
        # Serve only the authored assets, never arbitrary filesystem paths.
        if name not in {"dashboard.css", "dashboard.js", "monitoring.js",
                        "command-center.css", "command-center.js", "command-graph.js"}:
            raise HTTPException(status_code=404, detail="unknown dashboard asset")
        media_type = "text/css" if name.endswith(".css") else "application/javascript"
        return FileResponse(DASHBOARD_PATH.parent / name, media_type=media_type)

    @app.get("/vendor/{name}")
    def vendor(name: str):
        from fastapi.responses import Response

        if not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
            raise HTTPException(status_code=400, detail="invalid vendor file")
        path = DASHBOARD_PATH.parent / "vendor" / name
        if path.suffix != ".js" or not path.is_file():
            raise HTTPException(status_code=404, detail="unknown vendor file")
        return Response(path.read_bytes(), media_type="application/javascript")

    if context_registry is not None:
        from .drift.api import attach_context_routes

        attach_context_routes(app, context_registry, shapes=intent_shapes)
    attach_monitoring(app, store, context_registry, EDGE_PROPS, orchestrator=orchestrator)
    attach_workbench(app, store, PREFIXES, browse_values, _iri, EDGE_PROPS, source_root)
    attach_extension_bridge(app, context_registry, PREFIXES, _iri, EDGE_PROPS, store)
    return app

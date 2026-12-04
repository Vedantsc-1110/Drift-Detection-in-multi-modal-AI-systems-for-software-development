"""Presentation labels from the witnesses of already-selected graph edges."""

from pyoxigraph import NamedNode


def graph_edges(store, prefixes, rows):
    if not rows:
        return []
    keys = [(row["g"], row["from"], row["p"], row["to"]) for row in rows]
    values = " ".join("(" + " ".join(str(NamedNode(term)) for term in key) + ")" for key in keys)
    labels = {}
    for row in store.sparql(prefixes + f"""SELECT ?g ?from ?p ?to ?label WHERE {{
        VALUES (?g ?from ?p ?to) {{ {values} }}
        GRAPH ?g {{ ?witness a ctx:ExtractionObservation, rdf:Statement ;
          rdf:subject ?from ; rdf:predicate ?p ; rdf:object ?to ; ctx:relationshipLabel ?label .
          FILTER(isLiteral(?label))
        }}
    }} ORDER BY ?label"""):
        key = (row["g"], row["from"], row["p"], row["to"])
        items = labels.setdefault(key, [])
        if row["label"] not in items:
            items.append(row["label"])
    result = []
    for key in keys:
        graph, source, predicate, target = key
        edge = {"from": source, "to": target, "predicate": predicate, "graph": graph,
                "label": predicate.rsplit("/", 1)[-1].rsplit("#", 1)[-1]}
        if details := labels.get(key):
            edge["displayLabel"] = details[0] + (f" (+{len(details) - 1})" if len(details) > 1 else "")
        result.append(edge)
    return result

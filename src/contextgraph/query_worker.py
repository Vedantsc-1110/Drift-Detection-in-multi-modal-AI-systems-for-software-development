"""Isolated read-only SPARQL execution for the HTTP query budget."""

import json
import sys
from itertools import islice

from pyoxigraph import QueryBoolean, QueryTriples, Store


def lexical_value(term):
    if term is None:
        return None
    return term.value if hasattr(term, "value") else str(term)


def rows(result, limit):
    if isinstance(result, QueryBoolean):
        return [{"boolean": bool(result)}]
    if isinstance(result, QueryTriples):
        return [{name: lexical_value(getattr(triple, name)) for name in ("subject", "predicate", "object")}
                for triple in islice(result, limit)]
    names = [item.value for item in result.variables]
    return [{name: lexical_value(term) for name, term in zip(names, item)}
            for item in islice(result, limit)]


if __name__ == "__main__":
    request = json.load(sys.stdin)
    try:
        store = Store() if sys.argv[1] == "--empty" else Store.read_only(sys.argv[1])
        print(json.dumps({"rows": rows(store.query(request["query"]), request["limit"])}))
    except (SyntaxError, ValueError):
        print(json.dumps({"error": "SPARQL query could not be evaluated"}))

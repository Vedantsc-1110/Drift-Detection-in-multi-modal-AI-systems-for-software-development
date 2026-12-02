"""Extract a manifest of DOCX/PDF documents into the semantic contract graph."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import yaml
from rdflib import URIRef
from rdflib.namespace import RDF

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from contextgraph.prob.corroboration import load_evidence  # noqa: E402
from contextgraph.prob.documents import process_corpus  # noqa: E402
from contextgraph.prob.ttl_output import write_outputs  # noqa: E402
from contextgraph.assertions import CTX, evidence as assertion_evidence, observe, utc_now  # noqa: E402
from contextgraph.prob.documents import _slug  # noqa: E402

DEFAULT_MANIFEST = ROOT / "dataset/enterprise-documents/manifest.yaml"


def main(argv=None, *, router=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--evidence-dir", type=Path, help="Optional directory of deterministic Turtle outputs.")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    manifest = yaml.safe_load(args.manifest.read_text(encoding="utf-8"))
    documents = manifest["documents"]
    paths = [args.manifest.parent / doc["path"] for doc in documents]
    ids = [doc["id"] for doc in documents]
    titles = {doc["id"]: doc.get("title") for doc in documents}
    evidence = load_evidence(args.evidence_dir) if args.evidence_dir else None
    result = process_corpus(paths, router=router, doc_ids=ids, titles=titles, deterministic=evidence)
    graph = result["graph"]
    timestamp = utc_now()
    for doc in documents:
        subject = CTX["Document/" + _slug(doc["id"])]
        for index, related in enumerate(doc.get("related", [])):
            target = CTX["Document/" + _slug(related)]
            if subject == target or any((node, RDF.type, CTX.Document) not in graph for node in (subject, target)):
                result["errors"].append(f"{doc['id']}: invalid or unavailable related document {related}")
                continue
            triple = (subject, CTX.relatedTo, target)
            graph.add(triple)
            observe(graph, triple, assertion_evidence(
                CTX.DocumentExtractor, URIRef(args.manifest.resolve().as_uri()), timestamp, 1.0, "deterministic",
                f"manifest documents/{doc['id']}/related/{index}",
            ))
    write_outputs({"document_semantic.ttl": result["graph"]}, args.out)

    path_by_id = dict(zip(ids, paths))
    counts = Counter(claim["supportType"] for doc in result["results"] for claim in doc["scored"])
    report = {
        "documents": [
            {"id": doc["doc_id"], "source": str(path_by_id[doc["doc_id"]].resolve()),
             "batches": doc["chunks"], "entities": doc["entities"], "models": doc["models"],
             "claims": len(doc["scored"]), "errors": doc["errors"]}
            for doc in result["results"]
        ],
        "support_counts": dict(sorted(counts.items())),
        "errors": result["errors"],
    }
    (args.out / "document-extraction-report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"documents: {len(documents)}, claims: {sum(counts.values())}, diagnostics: {len(result['errors'])}")
    return int(bool(result["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())

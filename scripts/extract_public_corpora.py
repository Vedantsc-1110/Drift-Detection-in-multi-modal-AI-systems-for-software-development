"""Extract the original CUAD contracts or SEC 10-K filings to semantic Turtle."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from datetime import date
from pathlib import Path

import httpx
from lxml.etree import ParserError
from rdflib.namespace import RDF

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from contextgraph.prob import cuad, cuad_source, edgar  # noqa: E402
from contextgraph.prob.corroboration import CTX, EvidenceIndex, load_evidence  # noqa: E402
from contextgraph.prob.router import Router  # noqa: E402
from contextgraph.prob.sec_source import EdgarAccessBlocked, EdgarSourceError, SECClient  # noqa: E402
from contextgraph.prob.ttl_output import merge_graphs, validate_prob_graph  # noqa: E402
from contextgraph.contract_validate import validate  # noqa: E402
from contextgraph.serializer import publish_file  # noqa: E402

DEFAULT_CIKS = (
    "320193", "789019", "1018724", "1652044", "1326801", "1318605",
    "1045810", "50863", "354950", "104169", "19617", "37996",
)


def _positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def _publish(graphs, destination, kind, expected, evidence=None):
    graph = merge_graphs(graphs)
    expected_links = {CTX.Contract: CTX.hasClause, CTX.Filing: CTX.hasSection}
    records = set(graph.subjects(RDF.type, kind))
    if len(records) != expected or any((record, expected_links[kind], None) not in graph for record in records):
        raise ValueError(f"expected {expected} distinct {kind.split('/')[-1]} records with extracted content")
    borrowed = merge_graphs(evidence.graphs()) if evidence is not None and not isinstance(evidence, EvidenceIndex) else None
    errors = validate_prob_graph(graph, borrowed)
    if errors:
        raise ValueError("; ".join(errors[:5]))
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as stream:
        staged = Path(stream.name)
        try:
            graph.serialize(destination=stream, format="turtle", encoding="utf-8")
            stream.close()
            staged.chmod(0o644)
            publish_file(staged, destination)
        finally:
            staged.unlink(missing_ok=True)
    with destination.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    print(f"{destination}: {len(records)} records, {len(graph)} triples, SHA-256 {digest}")
    return {"documents": len(records), "triples": len(graph), "sha256": digest}


def _document_report(identifier, result, **metadata):
    graph = result["graph"]
    shacl = validate(graph, ROOT / "ontology/contract-shapes.ttl")
    return {"id": identifier, **metadata, "triples": len(graph),
            "shacl_conforms": shacl["conforms"], "shacl_violations": shacl["violations"],
            "errors": result.get("errors", []), "warnings": result.get("warnings", []),
            "models": result.get("models", []), "claims": len(result.get("scored", [])),
            "projected_claims": sum(item.get("projected", False) for item in result.get("scored", [])),
            "candidate_claims": len(result.get("skipped", []))}


def _manifest(args, documents, failures, output=None):
    args.out.mkdir(parents=True, exist_ok=True)
    payload = {"dataset": args.command, "named_graph": "urn:" + args.command,
               "requested": args.limit if args.command == "cuad" else len(set(args.cik or DEFAULT_CIKS)),
               "documents": documents, "failures": failures, "output": output,
               "semantic_requested": args.semantic,
               "verified": output is not None and bool(documents) and not failures and all(
                   doc["shacl_conforms"] and not doc["errors"] for doc in documents)}
    target = args.out / (args.command + "-manifest.json")
    with tempfile.NamedTemporaryFile(dir=args.out, prefix=target.stem + "-", suffix=".tmp",
                                     mode="w", encoding="utf-8", delete=False) as stream:
        staged = Path(stream.name)
        try:
            json.dump(payload, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
            stream.close()
            publish_file(staged, target)
        finally:
            staged.unlink(missing_ok=True)


def _run_cuad(args, router, evidence):
    archive = args.source_json or cuad_source.download(args.cache_dir / "cuad")
    cuad_source.verify(archive)
    rows = cuad_source.load_original(archive, limit=args.limit)
    if len(rows) != args.limit:
        raise ValueError(f"requested {args.limit} contracts, found {len(rows)}")
    graphs, failures, documents = [], [], []
    for row in rows:
        result = cuad.extract_contract(row, router, evidence, semantic=args.semantic)
        if result["errors"]:
            print(f"{row['contract_id']}: {'; '.join(result['errors'])}", file=sys.stderr)
            failures.extend(result["errors"])
        graphs.append(result["graph"])
        documents.append(_document_report(row["contract_id"], result, source=row["source"],
                         annotated_spans=len(row["clauses"]),
                         text_sha256=hashlib.sha256(row["text"].encode()).hexdigest()))
        _manifest(args, documents, failures)
    output = _publish(graphs, args.out / "cuad.ttl", CTX.Contract, args.limit, evidence)
    _manifest(args, documents, failures, output)
    return bool(failures) or any(not doc["shacl_conforms"] for doc in documents)


def _run_edgar(args, router, evidence, sec_factory):
    ciks = list(dict.fromkeys(cik.lstrip("0") for cik in (args.cik or DEFAULT_CIKS)))
    errors, failures, graphs, documents = [], [], [], []
    with sec_factory(args.cache_dir / "sec") as client:
        for cik in ciks:
            try:
                [record] = client.fetch(cik, as_of=args.as_of)
                result = edgar.extract_sec_filing(record, router, evidence, semantic=args.semantic)
                if diagnostics := result["warnings"] + result["errors"]:
                    print(f"{record.accession}: {'; '.join(diagnostics)}", file=sys.stderr)
                failures.extend(result["errors"])
                graphs.append(result["graph"])
                graph = result["graph"]
                documents.append(_document_report(record.accession, result, cik=record.cik,
                                 company=record.company, filing_date=record.filing_date,
                                 source=record.primary_url, sha256=hashlib.sha256(record.content).hexdigest(),
                                 sections=sorted(set(map(str, graph.objects(None, CTX.sectionItem))))))
                _manifest(args, documents, errors)
            except EdgarAccessBlocked as exc:
                errors.append(f"CIK {cik}: {exc}")
                break
            except (EdgarSourceError, OSError, ValueError, ParserError) as exc:
                errors.append(f"CIK {cik}: {exc}")
    if errors:
        _manifest(args, documents, errors)
        raise ValueError("\n".join(errors))
    output = _publish(graphs, args.out / "edgar.ttl", CTX.Filing, len(ciks), evidence)
    _manifest(args, documents, failures, output)
    return bool(failures) or any(not doc["shacl_conforms"] for doc in documents)


def main(argv=None, *, sec_factory=SECClient):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("cuad", "edgar"):
        command = sub.add_parser(name)
        command.add_argument("--out", type=Path, default=ROOT / "outputs")
        command.add_argument("--cache-dir", type=Path, default=ROOT / ".cache/public-corpora")
        command.add_argument("--semantic", action="store_true", help="Also request optional LLM relationship extraction.")
        command.add_argument("--allow-external", action="store_true", help="Authorize sending sources and grounding to Groq.")
        inputs = command.add_mutually_exclusive_group()
        inputs.add_argument("--evidence-dir", type=Path, help="Directory of deterministic RDF used for entity linking.")
        inputs.add_argument("--evidence-store", type=Path, help="Existing Oxigraph store opened read-only.")
    sub.choices["cuad"].add_argument("--source-json", type=Path, help="Already downloaded official CUAD v1 JSON.")
    sub.choices["cuad"].add_argument("--limit", type=_positive, default=25)
    sub.choices["edgar"].add_argument("--cik", action="append", help="Company CIK. Repeat for multiple companies.")
    sub.choices["edgar"].add_argument("--as-of", type=date.fromisoformat, default=date.today())
    args = parser.parse_args(argv)
    _manifest(args, [], [])
    try:
        evidence = (EvidenceIndex.from_store(args.evidence_store) if args.evidence_store else
                    load_evidence(args.evidence_dir) if args.evidence_dir else None)
        router = Router.from_env(allow_external=args.allow_external) if args.semantic else None
        if args.command == "cuad":
            return int(_run_cuad(args, router, evidence))
        return int(_run_edgar(args, router, evidence, sec_factory))
    except (OSError, httpx.HTTPError, EdgarSourceError, ValueError) as exc:
        manifest_path = args.out / (args.command + "-manifest.json")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        _manifest(args, manifest["documents"], [*manifest["failures"], str(exc)])
        print(f"{args.command}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

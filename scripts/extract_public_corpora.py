"""Extract the original CUAD contracts or SEC 10-K filings to semantic Turtle."""

from __future__ import annotations

import argparse
import hashlib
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
from contextgraph.prob.corroboration import CTX, load_evidence  # noqa: E402
from contextgraph.prob.router import Router  # noqa: E402
from contextgraph.prob.sec_source import EdgarAccessBlocked, EdgarSourceError, SECClient  # noqa: E402
from contextgraph.prob.ttl_output import merge_graphs, validate_prob_graph  # noqa: E402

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
    errors = validate_prob_graph(graph, merge_graphs(evidence.graphs()) if evidence is not None else None)
    if errors:
        raise ValueError("; ".join(errors[:5]))
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as stream:
        staged = Path(stream.name)
        try:
            graph.serialize(destination=stream, format="turtle", encoding="utf-8")
            stream.close()
            staged.chmod(0o644)
            staged.replace(destination)
        finally:
            staged.unlink(missing_ok=True)
    with destination.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    print(f"{destination}: {len(records)} records, {len(graph)} triples, SHA-256 {digest}")


def _run_cuad(args, router, evidence):
    archive = args.source_json or cuad_source.download(args.cache_dir / "cuad")
    cuad_source.verify(archive)
    rows = cuad_source.load_original(archive, limit=args.limit)
    if len(rows) != args.limit:
        raise ValueError(f"requested {args.limit} contracts, found {len(rows)}")
    graphs = []
    for row in rows:
        result = cuad.extract_contract(row, router, evidence, semantic=args.semantic)
        if result["errors"]:
            print(f"{row['contract_id']}: {'; '.join(result['errors'])}", file=sys.stderr)
        graphs.append(result["graph"])
    _publish(graphs, args.out / "cuad.ttl", CTX.Contract, args.limit, evidence)


def _run_edgar(args, router, evidence, sec_factory):
    ciks = list(dict.fromkeys(cik.lstrip("0") for cik in (args.cik or DEFAULT_CIKS)))
    errors, graphs = [], []
    with sec_factory(args.cache_dir / "sec") as client:
        for cik in ciks:
            try:
                [record] = client.fetch(cik, as_of=args.as_of)
                result = edgar.extract_sec_filing(record, router, evidence, semantic=args.semantic)
                if diagnostics := result["warnings"] + result["errors"]:
                    print(f"{record.accession}: {'; '.join(diagnostics)}", file=sys.stderr)
                graphs.append(result["graph"])
            except EdgarAccessBlocked as exc:
                errors.append(f"CIK {cik}: {exc}")
                break
            except (EdgarSourceError, OSError, ValueError, ParserError) as exc:
                errors.append(f"CIK {cik}: {exc}")
    if errors:
        raise ValueError("\n".join(errors))
    _publish(graphs, args.out / "edgar.ttl", CTX.Filing, len(ciks), evidence)


def main(argv=None, *, sec_factory=SECClient):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("cuad", "edgar"):
        command = sub.add_parser(name)
        command.add_argument("--out", type=Path, default=ROOT / "outputs")
        command.add_argument("--cache-dir", type=Path, default=ROOT / ".cache/public-corpora")
        command.add_argument("--semantic", action="store_true", help="Also request optional LLM relationship extraction.")
        command.add_argument("--evidence-dir", type=Path, help="Directory of deterministic RDF used for entity linking.")
    sub.choices["cuad"].add_argument("--source-json", type=Path, help="Already downloaded official CUAD v1 JSON.")
    sub.choices["cuad"].add_argument("--limit", type=_positive, default=25)
    sub.choices["edgar"].add_argument("--cik", action="append", help="Company CIK. Repeat for multiple companies.")
    sub.choices["edgar"].add_argument("--as-of", type=date.fromisoformat, default=date.today())
    args = parser.parse_args(argv)
    try:
        evidence = load_evidence(args.evidence_dir) if args.evidence_dir else None
        router = Router.from_env() if args.semantic else None
        if args.command == "cuad":
            _run_cuad(args, router, evidence)
        else:
            _run_edgar(args, router, evidence, sec_factory)
    except (OSError, httpx.HTTPError, EdgarSourceError, ValueError) as exc:
        print(f"{args.command}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

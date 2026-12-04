"""Probabilistic layer CLI (separate from the deterministic pipeline).

  python prob.py propose --facts outputs/order-facts.jsonl --source applications/order/servicedef/services_reservations.xml --out outputs/prob/reservations-proposals.jsonl [--model NAME|--stub]
  python prob.py review --proposals <file> --facts outputs/order-facts.jsonl [--accept N|--reject N --reason R|--auto-reject]
  python prob.py list --proposals <file>
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from contextgraph.prob import prompts  # noqa: E402
from contextgraph.prob.client import OllamaClient, StubClient  # noqa: E402, F401 (compatibility)
from contextgraph.prob.corroboration import load_evidence, load_legacy_evidence  # noqa: E402
from contextgraph.prob.router import Router  # noqa: E402
from contextgraph.prob.propose import collect_example_services, propose, propose_result  # noqa: E402
from contextgraph.prob.review import (  # noqa: E402
    auto_reject_duplicates,
    deterministic_triples,
    load_proposals,
    review,
    save_proposals,
)


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description="Probabilistic extraction with Groq and a configurable Ollama fallback.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("propose")
    p.add_argument("--facts", required=True)
    p.add_argument("--source", required=True, help="Single controlled source file (repo-relative).")
    p.add_argument("--out", required=True)
    p.add_argument("--model", help="Override OLLAMA_MODEL for this run.")
    p.add_argument("--allow-external", action="store_true", help="Authorize sending source metadata to Groq.")
    p.add_argument("--evidence-dir", help="Directory containing deterministic contract Turtle outputs.")
    p.add_argument("--stub", action="store_true", help="Use labeled stub client (tests/demos).")
    p.add_argument("--stub-response", default="[]")
    p.add_argument("--stub-response-file", default="")

    r = sub.add_parser("review")
    r.add_argument("--proposals", required=True)
    r.add_argument("--facts", default="")
    r.add_argument("--accept", type=int, default=None)
    r.add_argument("--reject", type=int, default=None)
    r.add_argument("--reason", default="")
    r.add_argument("--auto-reject", action="store_true")

    l = sub.add_parser("list")
    l.add_argument("--proposals", required=True)
    modules = sub.add_parser("modules", help="Extract verified semantics from OFBiz module summaries.")
    inputs = modules.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--evidence-dir", help="Directory of deterministic Turtle.")
    inputs.add_argument("--evidence-store", help="Existing Oxigraph store opened read-only.")
    modules.add_argument("--module", action="append", choices=("order", "accounting", "party"))
    modules.add_argument("--summary-limit", type=int, default=32, help="Maximum entries per class per module.")
    modules.add_argument("--allow-external", action="store_true", help="Authorize sending source summaries to Groq.")
    modules.add_argument("--out", required=True)
    args = parser.parse_args(argv)

    if args.cmd == "propose":
        facts = [json.loads(x) for x in Path(args.facts).read_text(encoding="utf-8").splitlines() if x.strip()]
        services = collect_example_services(facts, args.source)
        if not services:
            print("no services found in %s" % args.source)
            return 2
        if args.stub:
            canned = Path(args.stub_response_file).read_text(encoding="utf-8") if args.stub_response_file else args.stub_response
            client = Router(StubClient(canned))
        else:
            client = Router.from_env(ollama_model=args.model, allow_external=args.allow_external)
        evidence = load_evidence(args.evidence_dir) if args.evidence_dir else None
        evidence = load_legacy_evidence(facts, evidence)
        found, response = propose_result(client, services, deterministic=evidence)
        for error in response["errors"]:
            print("diagnostic:", error, file=sys.stderr)
        if not response["model"]:
            return 3
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        save_proposals(args.out, found)
        print("services: %d proposals: %d prompt: %s" % (len(services), len(found), prompts.PROMPT_VERSION))
    elif args.cmd == "review":
        proposals = load_proposals(args.proposals)
        det = deterministic_triples(args.facts) if args.facts else None
        if args.auto_reject:
            n = auto_reject_duplicates(proposals, det or set())
            print("auto-rejected duplicates: %d" % n)
        elif args.accept is not None:
            ok, msg = review(proposals, args.accept, accept=True, deterministic=det, reason=args.reason)
            print(msg)
            if not ok:
                save_proposals(args.proposals, proposals)
                return 4
        elif args.reject is not None:
            ok, msg = review(proposals, args.reject, accept=False, reason=args.reason)
            print(msg)
        else:
            print("specify --accept N, --reject N, or --auto-reject")
            return 2
        save_proposals(args.proposals, proposals)
    elif args.cmd == "list":
        for i, f in enumerate(load_proposals(args.proposals)):
            print("[%d] %s | %s -> %s | conf=%s | %s | %s %s" % (
                i, f["status"], f["subject"], f["object"], f["confidence"],
                f["predicate"], f["model"], f["promptVersion"]))
    elif args.cmd == "modules":
        from contextgraph.prob.code_semantic import extract_module_semantics
        from contextgraph.prob.corroboration import EvidenceIndex
        from contextgraph.prob.ttl_output import merge_graphs, validate_prob_graph, write_outputs

        if args.summary_limit < 1:
            parser.error("--summary-limit must be positive")
        index = (EvidenceIndex.from_store(args.evidence_store) if args.evidence_store
                 else EvidenceIndex(load_evidence(args.evidence_dir)))
        router = Router.from_env(allow_external=args.allow_external)
        results = []
        for name in dict.fromkeys(args.module or ("order", "accounting", "party")):
            result = extract_module_semantics(name, index, router, summary_limit=args.summary_limit)
            results.append(result)
            print(f"{name}: {len(result['scored'])} claims, {len(result['skipped'])} candidates")
            for diagnostic in result["errors"]:
                print(f"{name}: {diagnostic}", file=sys.stderr)
        graph = merge_graphs([result["graph"] for result in results])
        errors = validate_prob_graph(graph)
        if errors:
            print("\n".join(errors), file=sys.stderr)
            return 1
        write_outputs({"ofbiz_semantic.ttl": graph}, args.out)
        return int(any(result["errors"] for result in results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

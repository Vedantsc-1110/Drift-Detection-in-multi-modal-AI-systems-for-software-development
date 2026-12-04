"""Run one local LLM agent on a bounded OFBiz source and persist its checkpoint."""

import argparse
import json
import sys
from pathlib import Path

from rdflib import Graph, Literal
from rdflib.namespace import RDF

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from contextgraph.assertions import CTX
from contextgraph.contract_store import ContractStore
from contextgraph.drift.agent_runtime import AgentRuntime
from contextgraph.drift.incremental import source_module
from contextgraph.drift.registry import ContextRegistry
from contextgraph.prob.client import OllamaClient


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--file", required=True, help="Source-relative file to review")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--host", default="http://localhost:11434")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    store = ContractStore(args.out / "quads")
    try:
        registry = ContextRegistry(store)
        module = source_module(args.file)
        graph = Graph()
        graph.add((module, RDF.type, CTX.CodeModule))
        graph.add((module, CTX.hasVersion, Literal("initial")))
        registry.publish_ground_truth(graph, "initial")
        project = registry.register_project("project", "Source review")
        registry.register_agent("A", "Development agent", "Software development", project=project, task=module)
        runtime = AgentRuntime(registry, None, "A", args.source, args.out / "workspace",
                               OllamaClient(args.model, host=args.host, timeout=300, attempts=1))
        source = runtime.read_artifact(args.file)
        runtime.facts(module)
        checkpoint = runtime.checkpoint()
        result = runtime.execute("Create a short implementation review plan.", {"source": source}, "plan.md")
        print(json.dumps({"agent": "A", "checkpoint": checkpoint["graph"],
                          "artifact": str(args.out / "workspace/plan.md"), "plan": result["plan"]}))
    finally:
        store.close()


if __name__ == "__main__":
    main()

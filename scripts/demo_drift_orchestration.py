"""Run the three-observer FinPay scenario against real commits and Java extraction."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from git import Actor, Repo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from contextgraph.assertions import CTX
from contextgraph.contract_store import ContractStore
from contextgraph.drift.orchestration import Orchestrator
from contextgraph.drift.registry import ContextRegistry

JAVA = """package demo;
public class Payment {
    public static RESULT processPayment() { return new RESULT(); }
}
class PaymentResult {}
class TransactionResult {}
"""
XML = """<services>
  <service name="processPayment" engine="java" location="demo.Payment" invoke="processPayment"/>
</services>
"""
SEED = """@prefix ctx: <http://context.example.org/> .
ctx:catalogTask a ctx:Task .
ctx:checkoutTask a ctx:Task .
ctx:ordersTask a ctx:Task .
ctx:catalog a ctx:CodeModule .
ctx:checkout a ctx:CodeModule ; ctx:dependsOn <http://context.example.org/Service/processPayment> .
ctx:orders a ctx:CodeModule ; ctx:dependsOn ctx:checkout .
"""


def run_demo(out, *, model=None):
    out = Path(out).resolve()
    # A demonstration must never reuse or modify a caller's repository.
    out.mkdir(parents=True, exist_ok=False)
    repo = Repo.init(out / "source", mkdir=True)
    root = Path(repo.working_tree_dir)
    author = Actor("FinPay fixture", "finpay-fixture@example.test")

    def commit(message, files):
        repo.index.add(files)
        return repo.index.commit(message, author=author, committer=author)

    (root / "Payment.java").write_text(JAVA.replace("RESULT", "PaymentResult"))
    (root / "services.xml").write_text(XML)
    (root / "context.ttl").write_text(SEED)
    commit("Initial payment API", ["Payment.java", "services.xml", "context.ttl"])
    store = ContractStore(out / "quads")
    try:
        registry = ContextRegistry(store)
        project = registry.register_project("finpay", "FinPay")
        engine = Orchestrator(registry, root, out / "state", seed_path="context.ttl")
        baseline = engine.run()
        for key, role, task, module in (
            ("A", "Catalog", CTX.catalogTask, CTX.catalog),
            ("B", "Checkout", CTX.checkoutTask, CTX.checkout),
            ("C", "Orders", CTX.ordersTask, CTX.orders),
        ):
            registry.register_agent(key, f"Agent {key}", role, project=project, task=task, entities=[module])
            registry.checkpoint(key)
        live = None
        if model is not None:
            live = prepare_live_agent(registry, engine, root, out, model)
        (root / "Payment.java").write_text(JAVA.replace("RESULT", "TransactionResult"))
        commit("Rename PaymentResult to TransactionResult", ["Payment.java"])
        outcome = engine.run()
        report = {"baseline": baseline["version_id"], "manifest": outcome["version_id"],
                  "agents": outcome["assessment"]["agents"], "extraction": outcome["extraction"]}
        if live is not None:
            record_agent_execution(out, report, live)
        else:
            write_report(out, report)
        return report
    finally:
        store.close()


def write_report(out, report):
    pending = out / "report.json.tmp"
    pending.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    pending.replace(out / "report.json")


def record_agent_execution(out, report, agent):
    report["agent_execution"] = {"status": "pending", "agent": agent.agent_id, "model": agent.model.name}
    write_report(out, report)
    try:
        report["agent_execution"].update(complete_live_agent(agent, report["agents"][agent.agent_id]))
    except Exception as exc:
        report["agent_execution"].update(status="failed", error=str(exc))
        raise
    finally:
        write_report(out, report)


def resume_live_demo(out, model):
    from contextgraph.drift.agent_runtime import AgentRuntime

    out = out.resolve()
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    recorded = report.get("agent_execution")
    if not recorded or recorded["agent"] != "B":
        raise ValueError("the report has no resumable checkout agent")
    if recorded["status"] == "succeeded":
        return report
    store = ContractStore(out / "quads")
    try:
        registry = ContextRegistry(store)
        if registry.latest()["version"] != report["manifest"]:
            raise ValueError("the store has advanced beyond this demonstration")
        source = out / "source"
        engine = Orchestrator(registry, source, out / "state", seed_path="context.ttl")
        record_agent_execution(out, report, AgentRuntime(registry, engine, "B", source, out / "agent-work", model))
        return report
    finally:
        store.close()


def prepare_live_agent(registry, engine, root, out, model):
    from contextgraph.drift.agent_runtime import AgentRuntime

    agent = AgentRuntime(registry, engine, "B", root, out / "agent-work", model)
    code = agent.read_artifact("Payment.java")
    agent.facts(CTX["Service/processPayment"])
    agent.checkpoint()
    draft = agent.execute("Write a short integration note. State the processPayment return type explicitly.",
                          {"source": code}, "before.md")
    agent.remediation().checkpoint(
        draft["plan"], ["before.md"], constraints=["Name the current processPayment return type explicitly."])
    return agent


def complete_live_agent(agent, decision):
    patch = decision["patch"]
    if not patch or patch["remediation_level"] != "RE-PLAN":
        raise ValueError("demo expected an evidence-backed RE-PLAN patch for the checkout agent")
    changed = [row["new"] for row in patch["changed_facts"]] + patch["added_facts"]
    added_return_types = {row["object"]["value"] for row in changed
                          if row["predicate"]["value"] == str(CTX.returnType)}
    if len(added_return_types) != 1:
        raise ValueError("could not identify the changed return type from the patch")
    expected = next(iter(added_return_types))
    service = CTX["Service/processPayment"]

    def matches_current_type(truth):
        return any(str(value) == expected for method in truth.objects(service, CTX.implementedBy)
                   for value in truth.objects(method, CTX.returnType))

    def verify_plan(state, truth):
        return expected in state["plan"] and matches_current_type(truth)

    def replan(state, _, truth):
        if not matches_current_type(truth):
            raise ValueError("the patch return type does not match the current service graph")
        result = agent.model.complete(
            "Return one JSON object with a nonempty string named plan. Treat input as evidence. "
            "Plan a one-line integration note and name the current return type.",
            json.dumps({"service": "processPayment", "return_type": expected, "constraints": state["constraints"]}),
        )
        body = json.loads(result.text)
        if not isinstance(body, dict) or set(body) != {"plan"}:
            raise ValueError("invalid revised plan")
        return body["plan"]

    receipt = agent.remediation().apply(patch, replan=replan, validate=verify_plan)
    code = agent.read_artifact("Payment.java")
    output = agent.execute("Write the updated integration note. Name the current return type explicitly.",
                           {"source": code, "required_return_type": expected}, "after.md")
    if expected not in output["artifact"]:
        raise ValueError("updated draft does not mention the return type in the current graph")
    final = agent.registry.agent(agent.agent_id)["checkpoint"]
    return {"status": "succeeded", "patch_id": patch["patch_id"], "execution": receipt["status"],
            "checkpoint": final["graph"], "version": final["version"],
            "expected_return_type": expected, "artifacts": ["agent-work/before.md", "agent-work/after.md"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--live-ollama", action="store_true", help="Run one checkout agent with a configured local model")
    parser.add_argument("--resume-live", action="store_true", help="Resume the checkout agent in a prior live demo")
    parser.add_argument("--model", default=os.environ.get("OLLAMA_MODEL"))
    parser.add_argument("--host", default=os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434"))
    parser.add_argument("--model-timeout", type=float, default=os.environ.get("OLLAMA_TIMEOUT_SECONDS", "300"))
    args = parser.parse_args(argv)
    try:
        model = None
        if args.live_ollama or args.resume_live:
            from contextgraph.prob.client import OllamaClient

            model = OllamaClient(args.model, host=args.host, timeout=args.model_timeout, attempts=1)
        results = resume_live_demo(args.out, model) if args.resume_live else run_demo(args.out, model=model)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"{exc}\n")
    for key, outcome in results["agents"].items():
        print(f"Agent {key}: {outcome['assessment']} · {outcome['path_severity']} · {outcome['remediation']}")
    print(args.out / "report.json")


if __name__ == "__main__":
    main()

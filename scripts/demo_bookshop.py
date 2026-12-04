"""Build an offline Bookshop workspace for exercising the Command Center."""

import argparse
import json
from pathlib import Path
import shutil
import sys

from docx import Document
from git import Actor, Repo
from reportlab.pdfgen.canvas import Canvas

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from contextgraph.assertions import CTX
from contextgraph.contract_store import ContractStore
from contextgraph.drift.agent_runtime import AgentRuntime
from contextgraph.drift.orchestration import Orchestrator
from contextgraph.drift.registry import ContextRegistry

from scripts.demo_drift_orchestration import JAVA, SEED, XML, write_report

SAMPLE = ROOT / "examples" / "bookshop"
SERVICE = CTX["Service/processPayment"]


def _documents(root):
    pdf = Canvas(str(root / "docs" / "receipt-policy.pdf"))
    pdf.setTitle("Bookshop receipt policy")
    pdf.drawString(72, 750, "The checkout service shall retain a receipt for every completed order.")
    pdf.save()

    document = Document()
    document.core_properties.title = "Bookshop order checklist"
    document.add_heading("Bookshop order checklist", 1)
    document.add_paragraph("The order workflow shall check notebook stock before dispatch.")
    document.save(root / "docs" / "order-checklist.docx")


def _engine(registry, out, *, semantic=False):
    return Orchestrator(registry, out / "source", out / "state", seed_path="context.ttl",
                        documents_dir="docs", semantic_documents=semantic, include_file_inventory=True)


def _payment_type(graph):
    values = {str(value) for method in graph.objects(SERVICE, CTX.implementedBy)
              for value in graph.objects(method, CTX.returnType)}
    if len(values) != 1:
        raise ValueError("expected exactly one payment return type in the current graph")
    return values.pop()


def run_lab(out, *, semantic=False):
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    source = out / "source"
    shutil.copytree(SAMPLE, source, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    files = {"Payment.java": JAVA.replace("RESULT", "PaymentResult"),
             "services.xml": XML, "context.ttl": SEED}
    for name, content in files.items():
        (source / name).write_text(content, encoding="utf-8")
    _documents(source)
    author = Actor("Bookshop demo", "bookshop@example.test")
    with Repo.init(source) as repo:
        repo.index.add(sorted(path.relative_to(source).as_posix() for path in source.rglob("*")
                              if path.is_file() and ".git" not in path.relative_to(source).parts))
        repo.index.commit("Create the Bookshop baseline", author=author, committer=author)
        store = ContractStore(out / "quads")
        try:
            registry = ContextRegistry(store)
            project = registry.register_project("bookshop", "Bookshop")
            engine = _engine(registry, out, semantic=semantic)
            baseline = engine.run()
            for key, role, task, scope in (
                ("A", "Catalog", CTX.catalogTask, CTX.catalog),
                ("B", "Checkout", CTX.checkoutTask, CTX.checkout),
                ("C", "Orders", CTX.ordersTask, CTX.orders),
            ):
                registry.register_agent(key, f"Agent {key}", role, project=project,
                                        task=task, entities=[scope])
                registry.checkpoint(key)
            agent = AgentRuntime(registry, engine, "B", source, out / "agent-work", model=None)
            old_type = _payment_type(registry.graph(registry.latest()["version_graph"]))
            (agent.workspace / "before.md").write_text(f"Checkout expects `{old_type}`.\n", encoding="utf-8")
            agent.remediation().checkpoint(f"Document the `{old_type}` API.", ["before.md"])

            (source / "Payment.java").write_text(JAVA.replace("RESULT", "TransactionResult"), encoding="utf-8")
            repo.index.add(["Payment.java"])
            repo.index.commit("Change the payment return type", author=author, committer=author)
            current = engine.run()
            report = {"baseline": baseline["version_id"], "manifest": current["version_id"],
                      "agents": current["assessment"]["agents"], "semantic_documents": semantic}
            write_report(out, report)
            return report
        finally:
            store.close()


def apply_checkout_patch(out):
    out = Path(out).resolve()
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    store = ContractStore(out / "quads")
    try:
        registry = ContextRegistry(store)
        agent = AgentRuntime(registry, _engine(registry, out, semantic=report["semantic_documents"]),
                             "B", out / "source", out / "agent-work", model=None)
        patch = report["agents"]["B"]["patch"]
        executor = agent.remediation()
        receipt = executor.apply(
            patch,
            replan=lambda _, __, truth: f"Document the `{_payment_type(truth)}` API.",
            validate=lambda state, truth: f"`{_payment_type(truth)}`" in state["plan"],
        )
        (agent.workspace / "after.md").write_text(receipt["state"]["plan"] + "\n", encoding="utf-8")
        report["checkout_execution"] = {"status": receipt["status"], "method": "offline-rule",
                                        "patch_id": patch["patch_id"]}
        write_report(out, report)
        return report["checkout_execution"]
    finally:
        store.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply-checkout-patch", action="store_true", help="Execute and acknowledge Agent B's saved patch")
    mode.add_argument("--semantic-documents", action="store_true", help="Use a configured local model during initial extraction")
    args = parser.parse_args()
    result = (apply_checkout_patch(args.out) if args.apply_checkout_patch else
              run_lab(args.out, semantic=args.semantic_documents))
    if "agents" in result:
        for key, outcome in result["agents"].items():
            print(key, outcome["assessment"], outcome["remediation"])
    else:
        print(result)
    print(args.out / "report.json")


if __name__ == "__main__":
    main()

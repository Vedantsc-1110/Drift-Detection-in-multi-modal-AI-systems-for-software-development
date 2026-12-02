"""Run the three-observer FinPay scenario against real commits and Java extraction."""

from __future__ import annotations

import argparse
import json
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


def run_demo(out):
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
        (root / "Payment.java").write_text(JAVA.replace("RESULT", "TransactionResult"))
        commit("Rename PaymentResult to TransactionResult", ["Payment.java"])
        outcome = engine.run()
        report = {"baseline": baseline["version_id"], "manifest": outcome["version_id"],
                  "agents": outcome["assessment"]["agents"], "extraction": outcome["extraction"]}
        (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        return report
    finally:
        store.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        results = run_demo(args.out)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    for key, outcome in results["agents"].items():
        print(f"Agent {key}: {outcome['assessment']} · {outcome['path_severity']} · {outcome['remediation']}")
    print(args.out / "report.json")


if __name__ == "__main__":
    main()

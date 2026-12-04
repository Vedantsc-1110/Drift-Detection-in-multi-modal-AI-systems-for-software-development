"""Register scoped credit-scoring observers in an existing context store."""

import argparse
import sys
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from contextgraph.contract_store import ContractStore
from contextgraph.drift.incremental import source_module
from contextgraph.drift.registry import ContextRegistry


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    args = parser.parse_args()
    store = ContractStore(args.store)
    try:
        registry = ContextRegistry(store)
        project = registry.register_project("credit-scoring", "AI Credit Scoring")
        agents = (
            ("credit-data", "Data pipeline", ("src/data_pipeline.py", "src/feature_engineering.py")),
            ("credit-model", "Model training", ("src/models/train.py", "src/feature_engineering.py")),
            ("credit-audit", "Explainability and fairness", ("src/explainability.py", "src/fairness_audit.py")),
            ("credit-api", "API integration", ("src/api/app.py",)),
        )
        for agent, role, paths in agents:
            registry.register_agent(agent, role, role, project=project, task=source_module(PurePosixPath(paths[0])),
                                    entities=[source_module(PurePosixPath(path)) for path in paths])
            registry.checkpoint(agent)
            print(f"{agent}: {', '.join(paths)}")
    finally:
        store.close()


if __name__ == "__main__":
    main()

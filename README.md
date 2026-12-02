# Context Atlas

Context Atlas is a local research prototype for detecting stale context in
software-development agents. It extracts source evidence into RDF, publishes
immutable context versions, compares each agent's checkpoint, and recommends
remediation with a versioned JSON patch.

## Run the offline prototype

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python scripts/demo_drift_orchestration.py --out /tmp/context-atlas-demo
python serve_contract_api.py --context-store /tmp/context-atlas-demo/quads
```

Open **http://127.0.0.1:8000/dashboard**. The demo builds a disposable Git
repository, registers three sample agents, extracts Java and XML from real
commits, validates the graph, and records agent-specific decisions. The
dashboard shows the graph, assertion witnesses, context versions, checkpoints,
remediation patches, and live SQLite events. The local notifier records
recommendations and delivery receipts in dry-run mode.

The [run guide](HowToRun.md) covers the complete workflow. See the
[final implementation report](FINAL_IMPLEMENTATION_REPORT.md) for verified
results and remaining research limits.

## Architecture and data

| Area | Guide |
| --- | --- |
| Configuration and external services | [Setup and configuration](docs/configuration.md) |
| Git changes, RDF publishing, and patches | [Orchestration](docs/drift-orchestration.md) |
| Canonical partitions, assertion provenance, and validation | [Graph architecture](docs/contract-graph.md) |
| Agent and specification registries | [Agent context](docs/agent-context-drift.md) |
| FastAPI, graph explorer, and monitoring | [Dashboard and API](docs/drift-dashboard.md) |
| OFBiz, enterprise documents, CUAD, and SEC EDGAR | [Datasets](dataset/README.md) |
| Held-out cases, baselines, ablations, and latency | [Evaluation protocol](evaluation/system/README.md) |

The canonical pipeline uses `http://context.example.org/` and RDF named
graphs. The historical Order baseline remains available through
`extract.py`, `build_graph.py`, and `evaluate.py`. It uses the older
`http://example.org/ofbiz/0.1/` vocabulary and can be migrated using the
[compatibility procedure](docs/contract-graph.md).

The [Revision 2 proposal](Context_Drift_Detection_Complete_Proposal.docx) is
the research specification. The earlier PART plans describe historical
implementation phases. The original enterprise graph baseline came from
[enterprise-context-graph](https://github.com/ShubhamBadadale/enterprise-context-graph).

# Implementation status and proposal reconciliation

The October 2026 review compared the supplied Word proposal, the four PART plans,
the shared contract, implementation modules, test fixtures, and reports.

## Two different specifications

`Context_Drift_Detection_Complete_Proposal.docx` is titled *Context Drift Detection
and Remediation for Parallel AI Coding Agents*, Revision 2. It has eleven sections,
a twelve-type project/spec/agent ontology, five drift types, and six remediation
levels. Its section 7 is the technical stack.

The PART plans and CONTRACT instead cite an earlier extraction brief with
sections 7.2/7.3 and 11.1/11.2, an OFBiz/workflow/document ontology, weighted
severity scores, and five remediation levels. Those citations cannot be checked
against the supplied Word document. They are retained as historical task IDs,
not presented as valid citations into Revision 2.

The active implementation combines the earlier extractors with the Revision 2
agent runtime. The [integration report](../FINAL_IMPLEMENTATION_REPORT.md) records
the verified scope. The [research limitations](research-limitations.md) describe
the remaining external and empirical work.

## Where the four parts actually live

Paths are relative to the repository root.

| Part | Actual modules | Useful verification | Limits |
|---|---|---|---|
| 1: structural extraction | `src/contextgraph/file_scanner.py`, `contract_pipeline.py`, `triple_builder.py`, `serializer.py`, `parsers/` | `test_contract_pipeline.py`, `test_part1_integration.py`, `test_contract_compliance.py` and parser tests | Full rebuild; Java and Groovy use separate grammars. See the [OFBiz checkout instructions](../HowToRun.md#5-extract-ofbiz-2409) for real-source extraction and static analysis limits. |
| 2: semantic extraction | `src/contextgraph/prob/` | Integration, graph contract, and extractor tests. Native CUAD run verified for 25 contracts. | Live SEC run requires a configured contact identity. Corpus quality targets remain unevaluated. [Public corpus run guide](public-corpora.md) |
| 3: graph and explorer | `contract_store.py`, `bridges.py`, `contract_validate.py`, `contract_api.py`, `dashboard/`, `ontology/contract-*.ttl` | Graph validation and API regressions. [Canonical graph guide](contract-graph.md) | Live-corpus bridge accuracy remains unmeasured |
| 4: agent context drift | `src/contextgraph/drift/` | `test_agent_drift_revision2.py` and the historical drift fixtures. [Agent context guide](agent-context-drift.md) | Manual, hook, and first-parent Git polling triggers. Operators or adapters acknowledge delivery |

Use [the run guide](../HowToRun.md) for commands. `scripts/run_offline_tests.py`
selects the self-contained suites; `python -m pytest tests -q` also includes
real-source integration tests and the live Ollama probe.

## Revision 2 requirements compared with the code

| Word proposal requirement | Current implementation | Status |
|---|---|---|
| Versioned EARS spec registry and supersedes edges | EARS structural checks, source references and immutable version history | Verified offline |
| Twelve node types including Agent, Assumption, Checkpoint and Environment | Declared in the shared ontology with registry shapes | Verified offline |
| Code drift | Named-graph comparison, committed Git paths and optional stale-symbol scans | Verified offline |
| Spec drift | Per-agent spec lineage and additive versus breaking requirements | Verified offline |
| Environment drift | Scoped environment comparison with required and optional dependencies | Verified offline |
| Coordination drift | Checkpoint assumption conflicts with project-level canonical values | Verified offline |
| Intent drift | PySHACL evaluates proposed code linked to recorded design decisions | Verified offline |
| Persistent Oxigraph truth and per-agent checkpoints | Named graphs, active pointers and retrieval of prior snapshots | Verified offline |
| Dependency-aware agent selection | Registry scope, old and current closures, evidence paths and explicit uncertainty | Verified offline |
| Six actions through RESTART | Revision 2 remediation selection and context patches | Actions are recommendations |
| Agent notification, patch delivery, acknowledgment and resume | CLI and local API return patches. Acknowledgment advances the checkpoint | External delivery and process supervision are caller-managed |
| Live events and agent-state dashboard | Dashboard streams persisted SQLite events and shows context versions, agent checkpoints, and remediation | Git assessments can run manually or by server-side polling |
| FinPay, VTOP, MediTrack scenarios | Runnable FinPay seed and independent regression cases for all drift types | Full study across the three scenarios remains pending |
| More than 90% fewer actual restarts | Test checks 19/21 fixture agents are undisturbed | Proxy only; no executed restarts measured |
| Less than 500 ms event-to-classification | System evaluator reports assessment and Git-to-patch latency separately | Local benchmark, no production guarantee |

## The two RDF paths

The earlier baseline uses `extract.py`, `build_graph.py`, `store_graph.py`,
`ContextStore`, and `ontology/context-ontology.ttl`. It uses the namespace
`http://example.org/ofbiz/0.1/`, direct/inferred classifications, and a default
graph. Reports in `outputs-deps/` describe this baseline.

The contract path uses `contextgraph.contract_pipeline`, `ContractStore`,
`ontology/contract-ontology.ttl`, and named `urn:*` graphs. It uses
`http://context.example.org/` plus confidence and deterministic/probabilistic
metadata. The dashboard consumes this path. The earlier graph cannot simply be
loaded under a new filename and expected to satisfy these queries.

## UI repair acceptance

- Explicit on-page problem, proposed solution, workflow, evidence guide, and scope.
- Distinct IDs for the graph container and source filter; local CSS/JS assets.
- One visual node per URI, retained graph memberships/classes, wider relationship vocabulary.
- Graph-scoped arrows and provenance; missing optional bindings become JSON null.
- Canvas selection, node dragging, pan, zoom, fit, layout toggle, and node directory.
- Source navigator with actual triple counts, Graph/List views, selected-neighborhood
  focus/clear, keyboard shortcuts, and export of the displayed graph and applied filters.
- Filter URLs, browser history, no-match state, retries, retained data on refresh failure.
- Demo labeling based on server input; no invented drift events or agent metrics.
- Desktop/mobile screenshots inspected; real-browser interaction tests pass.

For remaining risks and the evidence behind these judgments, see the
[brutal review](../BRUTAL_REVIEW.md). For documentation changes, see the
[Markdown audit](markdown-audit.md).

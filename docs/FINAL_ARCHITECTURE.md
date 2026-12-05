# Final architecture

```mermaid
flowchart LR
    A[Enterprise artifacts] --> B[Deterministic parsers]
    A --> C[Document and public corpus readers]
    B --> D[Evidence index]
    C --> E[Structured model extraction]
    D --> E
    B --> F[RDF normalization and assertion evidence]
    E --> F
    F --> G[Named Graphs and verified bridges]
    G --> H[OWL and SHACL checks]
    H --> I[Immutable ContextVersion]
    J[Git commit or local trigger] --> B
    I --> K[Checkpoint comparison and typed impact]
    K --> L[Severity and remediation decision]
    L --> M[Patch outbox and execution]
    M --> N[Agent acknowledgment]
    I --> O[SQLite event and version journals]
    N --> O
    G --> P[SPARQL and graph explorer]
    O --> P
```

## Execution boundaries

| Layer | Implementation and data flow |
| --- | --- |
| Structural extraction | `contract_pipeline.py` dispatches sorted OFBiz, Airflow and CI/CD input paths. Parser results are keyed by content and extractor fingerprints in `extraction_checkpoint.py`. `triple_builder.py` and `serializer.py` project stable resources, locators and reified observations into staged Turtle. |
| Semantic extraction | `prob/router.py` routes validated JSON requests. `document_source.py` and `chunker.py` retain offsets, page and section metadata. `prob/inference.py` grounds evidence against source spans and `prob/corroboration.py` verifies directed typed links against an indexed graph. Claims and verified materialized relations have distinct representations. |
| Integration | `contract_store.py` owns named RDF partitions, including structural OFBiz, semantic OFBiz, enterprise documents, Airflow, CI/CD, CUAD and EDGAR. `bridges.py` maintains verified edges and unasserted candidates. `contract_validate.py` checks statement witnesses and schema constraints, with canonical SHACL when requested. |
| Publication | `drift/incremental.py` reads committed Git blobs, detects content-equivalent edits, and rebinds dependencies against the current candidate. `drift/orchestration.py` prepares candidate graph artifacts and validation before publication. `drift/versioning.py` records the publication and assessment phases. `drift/registry.py` atomically publishes the immutable version, current pointer and current partitions in Oxigraph. |
| Assessment | `drift/sparql_diff.py` computes exact RDF additions, removals and unambiguous modifications. `context_scope.py` traverses named predicates by direction with cycle protection. `context_evidence.py` can recover bounded comparison evidence from a partial checkpoint’s pinned version. `severity.py` retains the proposal weights and exposes bounds when evidence is incomplete. |
| Execution | `drift/patch.py` derives a stable patch identity from versioned evidence. `notifications.py` persists local delivery. `agent_runtime.py` tracks reads and observed facts. `remediation_execution.py` verifies the checkpoint and saved work, prepares local recovery, and records success only after acknowledgment. Rollback and restart require approval. |
| Read models | `contract_api.py`, `monitoring.py`, and `drift/api.py` expose the current graph, version comparison, statements, snapshots and evidence. Request budgets keep arbitrary SPARQL read-only and time-limited. `dashboard/dashboard.js` and `monitoring.js` render returned records, including deferred decisions and actual execution state. |

Historical context and agent snapshots are named graphs with stable identifiers. Current source partitions can be replaced when publishing a new version. The version journal and append-only event log retain publication, assessment, delivery, execution and acknowledgment as separate records. The trusted-local server can open historical graphs explicitly and supports SSE replay by event cursor.

The optional VS Code bridge uses an expiring token scoped to a versioned workspace. It returns bounded facts from the current immutable graph for an agent's declared source paths. The extension compares those facts during execution and before applying a draft. Extension telemetry is stored as distinct audit events and displayed in **Extension Analytics** through the existing SSE stream.

The historical Order path remains a separately invoked research baseline. Root scripts, older graph artifacts and compatibility tests are its consumers. Retaining that path preserves reproducibility. [Graph and compatibility details](contract-graph.md)

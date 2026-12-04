# Command Center feature inventory

| Section | Existing implementation and data | Command Center scope |
| --- | --- | --- |
| Overview | `contract_api.py` graph summary and `monitoring.py` overview, version history, assessments and event log | Show current version, scoped counts, last recorded extraction, current affected agents and recent activity. Label fixture mode and disconnected states. |
| Import project | `project_import.py` validates public GitHub URLs and queues the existing Git orchestrator | Fetch the default branch, index files and supported structural facts, open the isolated graph, and list saved imports. |
| Source Explorer | `contract_pipeline.py::extract_source` parses OFBiz XML, Java/Groovy, Airflow and CI/CD. Document and public corpus readers retain source URI and locators. | List indexed source artifacts and recorded evidence. An explicitly configured source root enables bounded, contained source previews for registered files. PDF/DOCX and public records use stored excerpts where available. |
| Extraction Studio | Structural and model-assisted RDF projections in `serializer.py` and `prob/ttl_output.py`, witnesses in `assertions.py`, schema in `ontology/contract-ontology.ttl` | Display stored structural and semantic facts, named partitions, confidence and evidence. Extraction runs remain entry points in the existing CLI and orchestrator. |
| Knowledge Graph | `/graph/nodes`, `/node`, `/assertions`, bounded graph queries and bundled vis-network | Render a clickable graph with searchable entities, filters, zoom/pan, focused neighbors, and separate node/relationship evidence. Retain the existing dashboard and its deep links. |
| Agent Monitoring | `drift/registry.py`, `drift/api.py`, `monitoring.py` | Show profiles, tasks, pinned context, dependencies, assumptions and checkpoint contents where registered. |
| Drift Detection | `drift/drift_detector.py`, `drift/sparql_diff.py`, `/context/drift`, `/context/compare` | Browse recorded assessments, five drift categories when present, and version or per-agent RDF changes. |
| Impact Analysis | Typed dependency paths in `drift/context_scope.py` and recorded assessment findings | Draw clickable recorded paths and affected agents. Filter by assessment and agent. Absent path evidence stays explicit. |
| Remediation Center | `drift/severity.py`, `drift/patch.py`, `drift/remediation_execution.py`, remediation and severity APIs | Explain recorded actions, show versioned patches, severity bounds, delivery, execution and actual acknowledgment. |
| Event Timeline | SQLite journal in `drift/event_log.py`, paged event API and SSE replay | Display event history with inspectable details, pagination and change-driven refresh for a connected registry. |
| Evaluation | `evaluation/final-research/results.json`, `acceptance.json` and final research reports | Read offline results from the published artifacts and describe experimental scope and unmet targets. |

The application uses local FastAPI, native browser modules and the existing bundled graph renderer. Artifact- and event-derived data remain separate from recorded experimental results. The project has no hosted multi-tenant runtime. A store opened with only RDF inputs has no agent history until a registry is connected.

## Run and verify

```powershell
$env:PYTHONPATH = 'src'
python scripts/demo_drift_orchestration.py --out .tools/command-center-demo
python serve_contract_api.py --context-store .tools/command-center-demo/quads --source-root .tools/command-center-demo/source --demo-context
```

The server opens the Command Center at `/command-center`. The graph and event inspectors link records across views. Use **Classic explorer** for the previous dashboard. Working-copy previews and PDF/DOCX downloads are limited to indexed files in the configured directory. Historical document evidence comes from stored statements, locators, and excerpts.

```powershell
$env:RUN_BROWSER_TESTS = '1'
$env:PLAYWRIGHT_CHANNEL = 'msedge'
python -m pytest -q tests/test_command_center.py --basetemp (Join-Path $env:TEMP ('atlas-ui-' + [guid]::NewGuid().ToString('N')))
```

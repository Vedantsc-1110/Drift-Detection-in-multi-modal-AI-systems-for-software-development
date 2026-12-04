# Context drift dashboard

Open the dashboard from the local FastAPI server. The graph explorer, monitoring
panels, and static assets share the same origin.

## Open a completed run

Use the three-agent Git demonstration or point the server at an existing context
store. The demonstration creates a new directory, runs the real Git-to-RDF
pipeline against its fixture repository, and persists the results.

```bash
python scripts/demo_drift_orchestration.py --out /tmp/finpay-dashboard
python serve_contract_api.py --context-store /tmp/finpay-dashboard/quads --port 8000
```

Open http://127.0.0.1:8000/dashboard. The overview shows the published context,
entity and relationship counts, registered agents, current affected agents, and
the last extraction or publication status. Active drift counts an affected agent
only while the assessed world version and agent checkpoint still match. The
Drift panel retains earlier assessments and shows uncertain results as
indeterminate. Graph-only `--demo` and `--data` sessions show the graphs and
validation with empty monitoring panels.

## Monitor subsequent Git commits

Run the API and orchestrator in one process so both share the same writable
Oxigraph store. Stop any separate writer before starting this mode. The seed
option is needed only if the existing pipeline uses a tracked Turtle seed.

```bash
python serve_contract_api.py --context-store /tmp/finpay-dashboard/quads \
  --orchestrate-repo /tmp/finpay-dashboard/source \
  --orchestrate-state /tmp/finpay-dashboard/state \
  --orchestrate-seed context.ttl --monitor-interval 2 --port 8000
```

The monitor processes newly observed commits through the existing extraction and
validation pipeline. For an explicit trigger, omit `--monitor-interval` and
invoke `POST /context/orchestrate?revision=HEAD` through the local API docs.
Keep this service on loopback. It is a local research interface.

The browser follows `GET /context/stream`. SQLite event IDs are used as SSE
IDs, and reconnecting clients resume with `Last-Event-ID`. The timeline opens
the corresponding saved event and pages older records. Live graph refreshes
follow publication when viewing the current context. Historical versions and
agent checkpoint selections retain their selected graph. Remediation shows
persisted patch, delivery, and acknowledgement records. Actions shown in the
dashboard are recommendations and recorded adapter receipts.

## Inspect a context

- Filter the graph by entity, named graph, source path, confidence or fact type.
  The graph and keyboard-accessible list share the same results. Select a node
  or arrow to see its source and assertion evidence.
- Select an agent to inspect its role, task, active checkpoint, completeness,
  coverage, and recent assessments. Select a checkpoint to inspect its stored
  facts or load its graph.
- Select an assessment to see its drift categories, evidence and severity
  factors. Open the remediation panel's JSON patch to see the changed
  context and the RDF versions it links to.
- Compare two published versions to see added, removed and modified RDF facts.
  From this panel, open the selected version in the same graph explorer.
- Load SHACL validation to inspect the most recent candidate report or
  validate the available graphs when no orchestration report exists. A rejected
  candidate report can coexist with an earlier, still-published context.

## API

The OpenAPI page is at `/docs`.

| Area | Endpoints |
| --- | --- |
| Overview and versions | `/context/overview`, `/context/version`, `/context/versions`, `/context/compare` |
| Agents and specifications | `/context/agents`, `/context/agents/{id}`, `/context/agents/{id}/snapshots`, `/context/agents/{id}/snapshots/{checkpoint}`, `/context/specifications`, `/context/specifications/{id}` |
| Drift and remediation | `/context/drift`, `/context/drift/{event}`, `/context/drift/{event}/affected-agents`, `/context/drift/{event}/agents/{id}/{severity,remediation,patch}` |
| Audit | `/context/events`, `/context/events/{id}`, `/context/stream` |
| Graph, provenance and validation | `/graph/summary`, `/graph/nodes`, `/graph/statistics`, `/node`, `/assertions`, `/context/validation`, `/facts/incomplete-provenance` |
| Predefined graph questions | `/services/order`, `/services/dependencies?service=...`, `/dags/for-service?service=...`, `/documents/for-service?service=...`, `/contracts/for-entity?entity=...` |

`POST /sparql` accepts `{"query":"...", "limit":200}` and returns rows with
a `truncated` flag. SELECT, ASK, CONSTRUCT and DESCRIBE run against an
isolated, read-only copy of the local store. Updates, federation and explicit
dataset-loading clauses are rejected. The default limit is 200, the maximum is
1,000 and the request deadline is five seconds.

## Verify in a browser

Install the requirements and use an installed Edge or Chrome browser. The
monitoring tests exercise real Chromium interactions against a loopback FastAPI
server, including persisted events and reconnection. The existing explorer
tests also exercise browser interactions through the FastAPI test client.

```bash
RUN_BROWSER_TESTS=1 PLAYWRIGHT_CHANNEL=chrome python -m pytest -q \
  tests/test_dashboard_browser.py tests/test_monitoring_browser.py
```

## Trigger a source-backed assessment

Start the server with the optional orchestration flags in the
[orchestration guide](drift-orchestration.md#committed-enterprise-documents-and-canonical-partitions).
Then call `POST /context/orchestrate?revision=HEAD` for an explicit commit.
The response identifies the commit, immutable version, processed and reused
files, and assessment. A rejected candidate returns HTTP 409 and remains
visible through the recorded failure events. The prior valid version
remains current. Polling mode runs the same endpoint logic in the server
process on an observed Git commit.

For a dashboard client, read `/context/overview` and connect
`/context/stream?after={latest_event_id}`. Each event points to
`/context/events/{id}`. Use `/context/drift/{id}/affected-agents` and the
agent remediation endpoint to inspect the assessment and JSON patch.
Current canonical source graphs are individually selectable alongside the
combined current context. Historical combined versions and agent checkpoint
graphs are immutable selections.

# Run Context Atlas locally

Commands below run from the repository root. Use Python 3.11 or later.
The interface runs without external datasets, model keys, or a spaCy model.

## Complete workflow

1. Create a Python 3.11 virtual environment and install `requirements.txt`.
   Run `python -m pip check`. See [configuration](docs/configuration.md) for
   the environment file, browser setup, and optional Groq, Ollama, and SEC
   settings.
2. Prepare data. The offline FinPay demonstration generates its own inputs.
   For source-backed work, obtain the pinned [datasets](dataset/README.md)
   and choose separate working and output directories.
3. Run extraction, RDF construction, SHACL validation, agent registration
   and a drift scenario together using the following offline command. Choose
   a new output directory each time.

   ```bash
   python scripts/demo_drift_orchestration.py --out /tmp/context-atlas-demo
   python serve_contract_api.py --context-store /tmp/context-atlas-demo/quads
   ```

4. Open **http://127.0.0.1:8000/dashboard**. Select Agent B or C, then inspect
   the assessment, severity factors, patch, and persisted event timeline.
   The demo also writes `/tmp/context-atlas-demo/report.json`.
5. For a live project, initialize the orchestrator on a Git repository,
   register agents and capture their baseline checkpoints, then start the
   API and its Git monitor against the same store. See [orchestration](docs/drift-orchestration.md)
   for monitored documents and canonical RDF inputs. The initial
   agents can be registered from the FinPay profile examples in the
   [agent guide](docs/agent-context-drift.md).
6. Run the evaluation from the repository root.

   ```bash
   python evaluate.py system --out outputs/evaluation/offline-system
   ```

## 1. Start the dashboard

```powershell
python -m pip install -r requirements.txt
python serve_contract_api.py --demo --port 8000
```

Open **http://127.0.0.1:8000/dashboard**. `/` also redirects there. The badge
identifies curated demo fixtures; the counts reflect the loaded and filtered data.
All fonts, CSS, application JavaScript, and the graph renderer work without an
external CDN. Press Ctrl+C in the server terminal to stop.

To inspect extracted contract graphs:

```powershell
python serve_contract_api.py --data outputs/demo-part1 --port 8000
```

Accepted files: `ofbiz_structural.ttl`, `airflow.ttl`, `cicd.ttl`,
`ofbiz_semantic.ttl`, `document_semantic.ttl`, `cuad.ttl`, `edgar.ttl`, and
`bridges.ttl`. Only files that exist are loaded. An empty/unrecognized directory
is an error. The original API fixture aliases `structural.ttl` and `semantic.ttl`
are supported. The server does not run extraction or bridge discovery itself.
Its temporary store is rebuilt at startup from read-only graph files.
For a persisted agent registry, drift, and live event timeline, open a
`--context-store` as described in the [monitoring guide](docs/drift-dashboard.md).

## 2. Use the explorer

1. Start in the graph workspace. A connected service is selected automatically
   so the evidence inspector immediately shows a useful example.
2. Browse the source navigator or search for a service, task, or policy. On a
   phone, open **Refine results** for confidence, method, and source filters.
3. Select a node for its source, location, extraction method, and confidence.
   Select an arrow for its recorded relationship and endpoint links.
4. Use **Focus** to bring the selected neighborhood into view, or **Clear** to
   restore the full graph's emphasis. Drag, zoom, fit, and auto-layout controls
   are available on the canvas.
5. Switch between **Graph** and **List**. The same filtered nodes are available
   through the list with keyboard navigation, including when rendering fails.
6. Press `/` outside an input to search, or Escape outside an input to clear
   selection. Search applies on Enter/Apply filters; dropdown filters apply
   when changed. Reset clears filters; browser Back/Forward restores them.
7. Use **Export graph** to download the displayed nodes, relationships, and
   successfully applied filters as JSON. An unsuccessful refresh retains the
   previous data and its actual applied filters.

Only arrows with two visible endpoints are drawn. Selecting one source graph also
restricts arrows to that graph; cross-source arrows live in `urn:bridges`.
Searching one service can therefore hide its neighbors. A blank evidence field is
shown as unavailable, never guessed. A node's provenance does not prove an arrow.

## 3. Dependency setup

```powershell
python -m pip install -r requirements.txt
```

`requirements.txt` is the only dependency file. It includes the dashboard,
extraction libraries, pytest, Playwright, and `edgartools`. The spaCy English
model uses its official release wheel URL because the model is not distributed
as a regular PyPI package. Installation needs network access, including access
to GitHub releases. The dashboard runs locally without model keys.

## 4. Run self-contained checks

```powershell
python scripts/run_offline_tests.py
```

The runner selects fixture and pure-function tests, excludes the twelve modules
requiring an external OFBiz checkout, and deselects the live Ollama test. Browser
and store-dependent checks report their missing prerequisites as skips. Test
totals depend on installed optional packages; skips are not passes.

For browser verification, install Playwright and use an installed Edge browser:

```powershell
python -m pip install -r requirements.txt
$env:RUN_BROWSER_TESTS='1'
python -m pytest tests/test_dashboard_browser.py tests/test_monitoring_browser.py -q
Remove-Item Env:RUN_BROWSER_TESTS
```

The explorer tests intercept requests into the actual FastAPI app and write
desktop/mobile screenshots under `.tools/ui/`. The monitoring tests start a
local FastAPI server to verify real event delivery and reconnection. Set `PLAYWRIGHT_CHANNEL=chrome` for an installed Chrome browser,
or install Chromium with `python -m playwright install chromium` and set
`PLAYWRIGHT_CHANNEL=chromium`. Browser binaries are not installed by pip.

## 5. Extract OFBiz 24.09

Install the pinned dependencies with Python 3.11 or later. Download or clone a
24.09 source release into a directory outside this repository. The official
Git tag and an example command are below. See the
[Apache OFBiz source repository guide](https://ofbiz.apache.org/source-repositories.html).

```bash
git clone --depth 1 --branch release24.09.07 https://github.com/apache/ofbiz-framework.git /path/to/apache-ofbiz
export OFBIZ_ROOT=/path/to/apache-ofbiz
PYTHONPATH=src python -m contextgraph.contract_pipeline --out outputs/ofbiz-24.09
python serve_contract_api.py --data outputs/ofbiz-24.09
```

In PowerShell, set `$env:OFBIZ_ROOT = 'C:/path/to/apache-ofbiz'` and
`$env:PYTHONPATH = 'src'` before running the same Python commands. An explicit
`--root <directory>` overrides `OFBIZ_ROOT`. The path must be the checkout root
with `applications/order`, `applications/accounting` and `applications/party`.
Output for a real checkout belongs outside that checkout.

The extractor reads the selected modules, their matching core entity files in
`applications/datamodel/entitydef`, and root `build.gradle` and
`dependencies.gradle` when present. Entity ECAs can appear in `testdef` or
`entitydef`. It also reads controllers, servlet mappings, widget template
references, Java, Groovy and FreeMarker. No Gradle build, JVM, OFBiz service,
database, or model endpoint is needed for extraction.

The pipeline writes `ofbiz_structural.ttl`, `airflow.ttl`, `cicd.ttl`, and a
`contract-manifest.json` with per-file roles, hashes, counts, skips, errors, and syntax-recovery warnings.
Airflow and CI/CD graphs can be empty for an OFBiz checkout. Unsupported XML
roots such as test suites are reported as skips. Malformed XML is reported as an
error and produces a nonzero exit while valid files still generate results.
The extractor verifies each source SHA-256 and reuses matching parser results
from `.extraction-checkpoint.sqlite`. Changed and deleted inputs trigger global
reference resolution and fresh Turtle exports. Running again with an unchanged
source set and the same explicit `--generated-at` can reuse verified Turtle
exports. A restart after interruption reuses the last committed parser results.
Tune `--batch-size`, `--bulk-chunk-size`, `--io-workers`, and
`--checkpoint-every` to control RDF write buffers, native ingestion chunks,
parallel reads, and checkpoint frequency. Native ingestion defaults to
500,000 statements per load. Select `--bulk-chunk-size 0` to use a single
load per partition when more memory is available. Use
`python scripts/validate_context_graph.py --shacl-file <turtle> --report <report.json>`
for disk-backed SHACL validation of one large partition.

The Java and Groovy grammars report static call sites and literal service
arguments. Gradle project references and external coordinates must be statically
identifiable. FreeMarker extraction covers literal includes and imports,
explicit service directives, widget template references, and simple interpolated
field paths. Dynamic arguments, evaluated build logic, inherited controller
mappings, and runtime dispatch are outside this extraction scope.

See the [OFBiz performance report](docs/OFBIZ_PERFORMANCE_REPORT.md) for the
three-module release benchmark, stage timings, and graph-equivalence checks.

For the bundled offline fixture run, use the existing fixture root.

```bash
PYTHONPATH=src python -m contextgraph.contract_pipeline --root tests/fixtures --out outputs/demo-part1 --generated-at 2026-01-01T00:00:00+00:00
python serve_contract_api.py --data outputs/demo-part1
```

Part 2 processors under `src/contextgraph/prob/` use Groq and a configurable
local Ollama fallback. Provider configuration, local-only execution, Stage 1
evidence loading, and the sidecar CLI are documented in the
[probabilistic extraction guide](docs/probabilistic-layer.md). The offline
suite uses mocked providers and recorded responses.

### Extract Airflow and GitHub Actions workflows

Pass a source directory containing your DAG files and `.github/workflows`
directory. Airflow and GitHub Actions need no runtime installation for extraction.

```bash
PYTHONPATH=src python -m contextgraph.contract_pipeline --root tests/workflow_fixtures --out outputs/workflow-demo
```

The existing `airflow.ttl` and `cicd.ttl` files load as `urn:airflow` and
`urn:cicd`. Extracted nodes and relationship observations record the source
file, line, column, extraction method, and file hash. The manifest records
syntax errors while retaining results from valid files. Empty files emit no
workflow facts.

- **Airflow.** The parser supports explicit `DAG(...)` constructors, DAG context
  managers, invoked `@dag` factories, and simple `@task` calls. It recognizes
  operator and sensor constructors by their class names, including import aliases.
  Operator variables, task IDs, and DAG IDs are distinct. It follows `>>`, `<<`,
  list fan-out and fan-in, dependency setters, `chain`, `cross_downstream`, and
  direct TaskFlow output arguments. It records literal schedules, literal
  `timedelta` schedules, explicit `None`, module or factory docstrings,
  literal `doc_md`, docstrings of referenced callables, and tokenized comments.
  Runtime loops, conditional workflow construction, dynamic mapping, TaskGroup
  expansion, arbitrary factories, and computed schedules are outside the static
  scope. [Apache Airflow DAG syntax](https://airflow.apache.org/docs/apache-airflow/stable/core-concepts/dags.html)
- **GitHub Actions.** The YAML parser supports scalar, list, and mapping `on`
  declarations, event filters and cron schedules, job `needs`, steps, and action
  or reusable-workflow references. It retains selected configuration such as
  permissions, runner labels, timeouts, default shells, concurrency cancellation,
  matrix dimension names, and reusable-workflow input and secret names.
  Environment declarations retain variable names. GitHub expression references
  and common shell variable forms retain referenced names. Run commands are
  summarized using common command names, local script paths, shell operators,
  known flags, and variable references. Free-form arguments and assignment
  values are redacted, and values under `env`, `secrets`, and `with` are omitted.
  The parser leaves matrices, expressions, actions, shell code, and reusable
  workflows unevaluated. YAML merges are outside its scope.
  [GitHub Actions workflow syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax)

### Extract the enterprise DOCX/PDF corpus

Configure Groq or local Ollama using the
[probabilistic extraction guide](docs/probabilistic-layer.md).
The default manifest selects 34 unique synthetic documents. To ground
canonical entities and dependencies against Stage 1, pass its output directory.

```bash
python scripts/extract_enterprise_documents.py --out outputs/document-corpus
python scripts/extract_enterprise_documents.py --evidence-dir outputs/demo-part1 --out outputs/document-corpus
```

The script writes `document_semantic.ttl` for the existing
`urn:document_semantic` graph and `document-extraction-report.json` with
per-document model, batch, claim and error counts. Unreadable files and pages
produce diagnostics. Healthy pages and other files continue to extract.
The script returns a nonzero status when diagnostics occur. Use
`--manifest <path>` to run another corpus with unique IDs and document paths
relative to that manifest.

Evidence records preserve the verified quotation, page when available,
section, paragraph and table location. DOCX pagination depends on rendering
and is left unset. The PDF reader covers selectable text, including mapped
Unicode characters. Image-only pages require an OCR step outside this
pipeline. See the [corpus and support policy](dataset/enterprise-documents/README.md)
for details.

### Extract CUAD contracts and SEC 10-K filings

```bash
python scripts/extract_public_corpora.py cuad
python scripts/extract_public_corpora.py cuad --source-json /path/to/CUAD_v1.json
```

The default CUAD run extracts the first 25 contracts from The Atticus
Project's original, pinned CUAD v1 release. Both commands verify the
publisher's checksum and write `outputs/cuad.ttl` after successful extraction
and graph validation.

Set `SEC_USER_AGENT` in your shell to your project or organization name
followed by a monitored contact email. This value is used as the HTTP User-Agent.
Public filing access needs no API key. Set `EDGAR_LOCAL_DATA_DIR` to a writable
directory if the default EdgarTools directory under your home is unavailable.

```bash
python scripts/extract_public_corpora.py edgar
python scripts/extract_public_corpora.py edgar --as-of 2025-12-31 --cik 320193 --cik 789019
```

The default EDGAR run selects one original 10-K from each of 12 companies.
Repeat `--cik` to choose a cohort and supply `--as-of` to fix the cutoff.
The command publishes `outputs/edgar.ttl` after every requested filing yields
source-backed content. See the [public corpus extraction guide](docs/public-corpora.md)
for cache behavior, source schemas and opt-in live tests.

### Validate the source graphs and generate bridges

```bash
python scripts/validate_context_graph.py --data outputs --bridges --pyshacl \
  --report validation.json --normalized-dir outputs/normalized
```

The report identifies missing assertion evidence and invalid relationships
by partition. The [canonical graph guide](docs/contract-graph.md) covers
legacy OFBiz migration, reviewed bridges, and assertion queries.

## 6. Run the drift example

For the persistent Revision 2 workflow, follow the
[agent context guide](docs/agent-context-drift.md). It includes the
FinPay fixture, per-agent checkpoints, the assessment CLI and the
local event dashboard. The [monitoring guide](docs/drift-dashboard.md) covers
agent checkpoints, version comparison, remediation, live updates and API queries.

```powershell
python -m pytest tests/test_drift_scenario.py tests/test_drift_integration.py -q
```

The canonical fixture produces A 0.725 → RE-PLAN, B 0 → CONTINUE, C 0.82 →
RE-PLAN. These are recommendations computed from supplied graphs and labels.
No real agent is notified, replanned, rolled back, or restarted.

### Run Git-to-remediation orchestration

The executable FinPay demo creates its own Git repository in a new
directory, publishes a baseline, creates three agent checkpoints, and
runs the native Java and XML extractors after a committed API change.
The output includes the decisions, evidence and patches.

```bash
python scripts/demo_drift_orchestration.py --out /tmp/finpay-orchestration
```

For an existing repository, choose an Oxigraph store and a journal directory
outside the Git working tree. The optional seed is a path to authored Turtle
tracked in Git. Use it for project-specific task and dependency relationships.

```bash
python scripts/orchestrate_drift.py --repo /path/to/repo \
  --store /path/to/quads --state /path/to/journal --seed context.ttl run
```

Create the project, agent profiles and initial checkpoints with
`scripts/agent_context.py` after publishing the baseline. Then run again
after a commit. To automate the trigger, use `install-hook` to create a
new post-commit hook or `monitor` to poll the first-parent Git history.
`monitor --watch-files` also records working-tree status changes. Only
committed sources are extracted. See the
[orchestration guide](docs/drift-orchestration.md) for recovery, version
manifests, patch delivery and acknowledgment.

## 7. Real-data validation and the full suite

The Apache OFBiz tree is deliberately unbundled. Most baseline integration tests
expect `dataset/apache-ofbiz-24.09.07`; some parser tests accept `OFBIZ_ROOT`.
Install the pinned source at the default path for the complete suite. Rebuild the
baseline graph/store using the commands in [the evaluation guide](docs/part1-evaluation.md).

```powershell
python -m pytest tests -q
python scripts/validate_dataset.py --stats-out .tools/dataset-statistics.json
```

For tests with a fixed legacy path, expose the external checkout at
`dataset/apache-ofbiz-24.09.07` with a symlink or directory junction. Generate the
legacy evaluation store from the archived Order graph before the test run.

```bash
ln -s "$OFBIZ_ROOT" dataset/apache-ofbiz-24.09.07
python store_graph.py load --graph outputs-deps/order-graph.ttl --store stores/order-deps
RUN_BROWSER_TESTS=1 PLAYWRIGHT_CHANNEL=chromium python -m pytest -q -rs tests
```

Use a disposable store directory when rebuilding. Public CUAD, SEC, and
live Ollama tests use the settings in the [configuration guide](docs/configuration.md).

## API and troubleshooting

`/docs` describes the API. `/graph/summary`, `/graph/nodes`, and `/node` serve the
explorer. The [monitoring guide](docs/drift-dashboard.md) lists predefined graph
questions and monitoring endpoints. The invoice I/O endpoint returns service
parameter names. `POST /sparql` accepts read-only local queries with a five-second
deadline and a maximum response of 1,000 rows.

- No page: keep the server terminal open and use its printed port.
- No canvas: use the served `/dashboard` URL, not a `file://` HTML tab. The node
  directory remains usable if the vendor script fails.
- No matches: reset filters. Older baseline Turtle uses another vocabulary.
- No bridges: load a `bridges.ttl` artifact produced by bridge discovery.
- Starlette/httpx integrations can emit deprecation warnings in this
  environment. The documented offline checks still run.

## Reproduce the system evaluation

```bash
python evaluate.py system --out outputs/evaluation/offline-system
```

The benchmark writes JSON and CSV results, a Markdown report, and vector
precision–recall and latency figures. The [evaluation protocol](evaluation/system/README.md)
documents the held-out drift labels, metrics, ablations, optional actual OFBiz,
CUAD and SEC data, and live provider timing.

## External datasets

Run `python scripts/extract_public_corpora.py cuad --source-json <original-CUAD_v1.json> --limit 25 --out <output>` for the pinned original contracts. Run `python scripts/extract_public_corpora.py edgar --out <output>` after configuring `SEC_USER_AGENT` with a project name and monitored contact email. Each run writes a dataset manifest and per-document SHACL results. Add `--semantic` with a configured local model for grounded LLM requests.

Run `python scripts/validate_external_datasets.py --data <output> --store <new-store> --report <validation.json>` to load the exports into canonical named graphs and execute the four dataset queries. See [EXTERNAL_DATASET_REPORT.md](docs/EXTERNAL_DATASET_REPORT.md) for measured results and remaining SEC verification.

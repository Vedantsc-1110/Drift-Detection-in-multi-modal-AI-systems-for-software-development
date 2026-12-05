# Context Atlas

Context Atlas is a local research prototype for extracting enterprise context into RDF and detecting when an agent's working context becomes stale. It keeps assertion evidence, immutable context versions, agent checkpoints, and remediation events queryable through Oxigraph and a dashboard.

The primary specification is [Context_Project_Proposal_Final.pdf](Context_Project_Proposal_Final.pdf). The companion [Revision 2 design](Context_Drift_Detection_Complete_Proposal.docx) specifies a different remediation decision table. Both policies are documented. The running orchestrator uses Revision 2.

## VS Code extension

Context Atlas Agents runs Gemini-backed agents in VS Code, shows drift and corrective actions, and lets you review proposed edits before applying them. It builds and runs independently of the Python server. [Install, build, and test the VS Code extension](context-atlas-vscode/README.md).

To use the project knowledge graph in VS Code, open **Extension Analytics** in the matching website workspace and copy its connection code into the extension. The website shows agent activity, severity and recovery actions as they arrive. [Pair the website and extension](context-atlas-vscode/README.md#connect-the-website-and-extension).

## Install

Use Python 3.14 and Git to reproduce the Windows acceptance environment. The research inventory additionally uses a JDK supporting Java source-file execution. Install on a machine that can fetch the pinned packages and spaCy model, or use an approved offline package mirror.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:PYTHONPATH = (Resolve-Path src).Path
```

On POSIX, activate with `source .venv/bin/activate` and set `export PYTHONPATH="$PWD/src"`. In either shell, run the remaining commands from the repository root. The API binds to loopback and is designed for a trusted local operator.

## Run the deterministic Git demo

```powershell
python scripts/demo_drift_orchestration.py --out .tools/demo
python serve_contract_api.py --context-store .tools/demo/quads --source-root .tools/demo/source --demo-context
```

Open **http://127.0.0.1:8000/** for the Command Center. The demo creates a disposable source repository, extracts Java and XML from Git commits, publishes context versions, and records three observer verdicts. Open **Drift Detection** to compare versions and follow each assessment into **Impact Analysis** and **Remediation Center**. **Source Explorer** can preview indexed files under the explicitly configured source root. The earlier evidence workspace remains available at `/dashboard`.

Each demo run needs a fresh output directory. Use `python serve_contract_api.py --demo` for a labeled RDF fixture workspace with no recorded agent activity. **Evaluation** reads the published tests and benchmarks separately from the running workspace. [Command Center feature inventory](docs/COMMAND_CENTER_INVENTORY.md)

## Import a GitHub project from the website

```powershell
python serve_contract_api.py --empty --port 8017
```

Open **http://127.0.0.1:8017/**, select **Import project**, paste a public `https://github.com/OWNER/REPOSITORY` URL, and select **Generate knowledge graph**. The importer fetches the latest commit on the default branch, runs structural extraction, validates and publishes the graph, then opens it in a separate workspace. The server must have Git and network access to GitHub. **Recent imports** reopens saved workspaces from `.tools/project-imports`.

The import excludes private repositories, branch URLs, and repository execution. It indexes regular tracked files and extracts deeper facts where the source format is supported. It creates no agent profiles and makes no LLM calls. For a new project, push an initial commit with tracked files before importing it, or monitor a local Git checkout using the orchestration guide. [Import walkthrough and limits](docs/COMMAND_CENTER_USER_GUIDE.md#import-a-github-project) · [Local Git orchestration](docs/drift-orchestration.md)

## Prepare datasets and build context

Use an unmodified Apache OFBiz 24.09.07 distribution and the original Atticus Project CUAD v1 JSON. The CUAD loader checks the pinned source digest. The repository includes enterprise document manifests and workflow fixtures. Keep them separate from real public corpus results.

```powershell
$env:OFBIZ_ROOT = 'C:\data\apache-ofbiz-24.09.07'
python -m contextgraph.contract_pipeline --root $env:OFBIZ_ROOT --out .tools/context --io-workers 1
python -m contextgraph.contract_pipeline --root evaluation/system/workflows --out .tools/workflows
Copy-Item .tools/workflows/airflow.ttl,.tools/workflows/cicd.ttl .tools/context
python scripts/extract_enterprise_documents.py --evidence-dir .tools/context --out .tools/context
python scripts/extract_public_corpora.py cuad --source-json C:\data\CUAD_v1.json --limit 25 --out .tools/context
python scripts/validate_context_graph.py --data .tools/context --bridges --pyshacl --report .tools/validation.json --normalized-dir .tools/normalized
python serve_contract_api.py --data .tools/normalized
```

Full-corpus SHACL and multi-family bridge discovery can require significant RAM and time. Run the subsets in the [demo guide](docs/DEMO_GUIDE.md) first on limited-memory machines.

For live local semantics, start Ollama with an installed model, set `OLLAMA_HOST` and `OLLAMA_MODEL`, then run `python prob.py modules --evidence-dir .tools/context --out .tools/context`. To demonstrate a model producing and revising a draft during a Git-driven signature change:

```powershell
$env:OLLAMA_HOST = 'http://127.0.0.1:11434'
$env:OLLAMA_MODEL = 'qwen2.5-coder:7b'
python scripts/demo_drift_orchestration.py --out .tools/live-demo --live-ollama
```

Configure Groq credentials in `GROQ_API_KEY` and use external processing only for authorized inputs. For SEC, set `SEC_USER_AGENT` to your organization or project and monitored email address, then run `python scripts/extract_public_corpora.py edgar --as-of 2025-12-31 --cache-dir .tools/sec-cache --out .tools/context`. [Provider settings](docs/configuration.md) · [Dataset provenance](docs/EXTERNAL_DATASET_REPORT.md)

## Test and reproduce evaluations

Several historical source tests expect the real OFBiz tree at `dataset/apache-ofbiz-24.09.07`. Unpack the release there or create a local link before running the full suite. The suite reads that source tree.

```powershell
New-Item -ItemType Junction -Path dataset/apache-ofbiz-24.09.07 -Target $env:OFBIZ_ROOT
if (-not (Test-Path stores/order-deps)) {
    python store_graph.py load --graph outputs-deps/order-graph.ttl --store stores/order-deps --no-clear
}
python -m pytest -q --basetemp (Join-Path $env:TEMP ('context-atlas-' + [guid]::NewGuid().ToString('N')))
python -m playwright install msedge
$env:RUN_BROWSER_TESTS = '1'
$env:PLAYWRIGHT_CHANNEL = 'msedge'
$env:RUN_PUBLIC_SOURCE_TESTS = '1'
$env:CUAD_SOURCE_JSON = 'C:\data\CUAD_v1.json'
python -m pytest -q --basetemp (Join-Path $env:TEMP ('context-atlas-' + [guid]::NewGuid().ToString('N'))) --junitxml .tools/acceptance-junit.xml
python scripts/evaluate_incomplete_context.py --seed 1024 --output .tools/incomplete.json
python scripts/evaluate_final_research.py --out .tools/research --ofbiz-root $env:OFBIZ_ROOT --cuad C:\data\CUAD_v1.json --cuad-count 20 --cuad-shacl-count 1 --incomplete-results .tools/incomplete.json
```

Skip the junction command if the source is already at the expected path. On Windows, place pytest scratch files outside OneDrive or other synchronized folders to avoid transient file locks. Run `python -m playwright install chromium` with `PLAYWRIGHT_CHANNEL=chromium` if you use Chromium. To run the live Ollama transport smoke test, set `CONTEXTGRAPH_TEST_LIVE_OLLAMA=1` with the model and host configured, then run `python -m pytest -q tests/test_live_probabilistic_providers.py`. See the [research protocol](docs/FINAL_RESEARCH_EVALUATION.md) for other provider gates, seeds and blinded human review inputs.

## Acceptance references

- [Final implementation report](docs/FINAL_IMPLEMENTATION_REPORT.md)
- [Architecture](docs/FINAL_ARCHITECTURE.md)
- [Proposal compliance matrix](docs/PROPOSAL_COMPLIANCE_MATRIX.md)
- [Demo guide](docs/DEMO_GUIDE.md)
- [Known limitations](docs/KNOWN_LIMITATIONS.md)
- [Research results and discussion](docs/RESEARCH_RESULTS_AND_DISCUSSION.md)

The historical Order benchmark still has supported callers in `extract.py`, `build_graph.py`, and `evaluate.py`. Its older RDF vocabulary and migration path are documented separately. [Migration and compatibility](docs/contract-graph.md)

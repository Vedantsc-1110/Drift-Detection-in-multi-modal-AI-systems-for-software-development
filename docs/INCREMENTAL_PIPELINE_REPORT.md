# Incremental pipeline

The existing `Orchestrator.run` reads committed Git trees, compares blob and SHA-256 values, routes supported artifacts, rebuilds current partitions, checks SHACL and stages immutable RDF and cache files. `VersionJournal` records prepared, published and completed states. `ContextRegistry.publish_prepared` publishes the named version and current pointer together in Oxigraph. Recovery verifies artifact hashes before resuming. Agent comparisons, impact, patches and local notification receipts follow publication.

`--documents-dir` already parses committed PDF, DOCX, Markdown and text for explicit requirements. `--semantic-documents` now also calls the existing grounded document extractor for each changed document. The local model must be configured with `OLLAMA_MODEL`. A failed or absent provider rejects the candidate before version publication. Unchanged document results are reused when their source and deterministic grounding inputs agree. When deterministic source hashes change, all tracked semantic documents are re-extracted and bridge discovery runs again. This is conservative and may issue more model calls than necessary.

The source URI and extracted timestamp come from the committed document record, rather than its temporary staging path. The source hash, model, witness and location remain attached to assertions. Source deletions disappear from the next build and earlier version artifacts remain available. A different semantic-document mode requires a separate orchestration state and store.

## Reproduction

Run from the repository root with dependencies installed and a reachable local Ollama model. Use a Git repository containing tracked documents in `docs`. Choose new store and state directories.

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
$env:OLLAMA_MODEL = '<installed-model>'
python scripts/orchestrate_drift.py --repo <git-repository> --store <new-store> --state <new-state> --documents-dir docs --semantic-documents run
python scripts/orchestrate_drift.py --repo <git-repository> --store <new-store> --state <new-state> --documents-dir docs --semantic-documents monitor --interval 5
python scripts/orchestrate_drift.py --repo <git-repository> --store <new-store> --state <new-state> --documents-dir docs --semantic-documents manifest
```

Register agents and capture checkpoints before expecting agent-specific assessments. For the server use `--orchestrate-documents docs --orchestrate-semantic-documents` with the same repository, store and state. The monitor reads committed changes. Existing canonical CUAD and EDGAR RDF can still be supplied through `--partitions-dir`.

Reproduce the controlled document demonstration and regression checks with:

```powershell
python -m pytest -q tests/test_incremental_semantic_documents.py tests/test_python_import_context.py tests/test_drift_incremental.py
python -m pytest -q tests/test_drift_orchestration.py tests/test_drift_diff.py
```

## Measured checks

The first command passed **8 tests in 26.41 seconds**. The second passed **15 tests in 89.56 seconds**. The document tests commit genuine generated PDF and DOCX files, use an injected model transport, verify fresh requests and publication of changed claims, compare the projected constraint with a clean rebuild, and verify provider failure leaves the previous version current. These are mocked model responses and a selected semantic comparison. They do not measure model variability or complete graph equivalence.

The extraction summary records `extraction_seconds`, `semantic_seconds` and `validation_seconds` where applicable. The event log records `publication_timing`, `assessment_timing` and `notification_timing` separately. These are elapsed durations per execution and can include overlapping stage overhead. Recovery may reuse recorded assessments or already-delivered notifications. No production latency distribution has been measured.

## Remaining work

Semantic extraction is opt-in to preserve existing offline callers. Automatic ingestion of changed CUAD datasets and SEC filings from Git is not implemented. The path accepts ordinary contract or filing documents as document text, and existing reviewed canonical RDF partitions separately. The clean-rebuild test covers one selected semantic property, not the entire deterministic graph or model variability. Formatting-only Git blob changes still cause extraction and may create a new version. Full arbitrary-history replay, fine-grained semantic dependency invalidation and comprehensive multivalue diff scenarios remain unverified. Existing first-parent backlog processing and version artifact recovery do not establish a complete replay API.

The offline demonstration `python scripts/demo_drift_orchestration.py --out <new-directory>` is available for the established deterministic flow. A fresh demonstration launch in this session was not executed because automatic approval review reached its usage limit.

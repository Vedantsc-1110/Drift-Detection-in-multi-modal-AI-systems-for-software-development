# Final implementation report

## Scope and verdict

Context Atlas is an integrated local research prototype. The audit exercised
committed code and document changes, immutable RDF publication, per-agent
drift analysis, recommendations, JSON patches, event persistence, and the
live dashboard. External provider performance and generalization to
real-world agent activity remain separate research questions.

## Implemented and verified

| Area | Evidence |
| --- | --- |
| Deterministic extraction | OFBiz XML, controller mappings, Gradle, Java/Groovy, templates, and static Airflow/GitHub Actions extraction. Tests use the pinned OFBiz release and controlled workflow inputs. |
| Semantic and corpus tools | Groq-first routing and configurable Ollama fallback, DOCX/PDF parsing and located evidence, support classification, exact-relation confidence adjustment, original CUAD adapter, and SEC document and transport fixtures. |
| Graph architecture | Canonical named source partitions, assertion-level provenance, explicit versus candidate bridges, combined SHACL and consistency checks, and legacy compatibility. |
| Drift | Persistent EARS specifications and scoped agent checkpoints, all five Revision 2 drift categories, uncertain outcomes for incomplete checkpoints, dependency traversal, and explainable severity. |
| Remediation | Six action levels, version-linked patches, append-only audit events, acknowledgment, and recorded dry-run delivery. |
| Monitoring | Loopback FastAPI, bounded read-only SPARQL, graph/source filters, checkpoint comparison, provenance and timeline panels, and resumable SSE. |
| Research evaluation | Held-out scenarios, independent labels, matched baselines, ablations, uncertainty intervals, and measured local latency. |

## End-to-end integration evidence

1. The offline FinPay demonstration commits a Java return type change. The
   orchestrator detects it, reuses unchanged XML, normalizes canonical facts,
   passes SHACL, publishes a new version, compares three independently saved
   agent checkpoints, and records a patch for each affected agent.
2. The document integration test commits an updated DOCX EARS requirement.
   The Git path reads the committed bytes, ignoring an uncommitted edit.
   It reuses a committed canonical semantic partition, validates the
   combined data, records an immutable version and assessment, and produces
   a provenance-backed Spec Drift patch. A scoped reviewer receives
   RE-PLAN and a separate agent remains unaffected.
3. A malformed DOCX rejects its candidate and the previous truth remains
   current. Removing the document and imported partition removes their
   current facts and preserves the historical graph.
4. A Chrome test opens the dashboard, commits a new document requirement,
   triggers the underlying local API, receives actual persisted SSE events,
   and opens the new version, patch and SHACL result.

This audit connected the document reader and committed canonical inputs to
the existing Git pipeline. It also fixed legacy RDF serialization for
XPath-derived controller IDs containing brackets. The legacy test now
checks the archived 4,699 non-controller facts separately from the 2,894
controller facts. The report test separately accounts for the seven added
controller files.

## Test results

The combined run used a fresh Python 3.11.17 environment, the pinned OFBiz
checkout, the rebuilt legacy test store, the original CUAD archive, and
installed Chrome. It finished with **393 passed, 2 skipped, 0 failures,
and 0 errors**. This total includes 21 real-browser tests and the
committed DOCX-to-dashboard integration scenario. The skips were the
live SEC fetch and the live Ollama probe, whose required settings were absent.

The opening OFBiz run had 25 setup errors from invalid controller IRIs and
a legacy scope-count failure. Once RDF loaded, a second legacy test revealed
an outdated source-file count. Serializing the IRIs safely and verifying
legacy and added controller counts resolved these issues. The eight focused
document and API tests passed again after the final provenance and
dashboard-relationship changes.

Installing `requirements.txt` in an empty environment succeeded, including
the pinned spaCy English model. `python -m pip check` reported no broken
requirements. The audit added the direct `pyparsing` pin used by SPARQL
validation. The live clients, parser runtimes, and reporting dependencies
remain in use.

## Dataset statistics and evaluation

Results are from the [source-backed integration benchmark](outputs/evaluation/final-integration/report.md).
The [JSON results](outputs/evaluation/final-integration/results.json) record source hashes,
per-agent predictions, confidence intervals, baseline comparisons and ablations.

| Dataset or metric | Measured scope |
| --- | --- |
| Real Apache OFBiz 24.09.07 | 8 of 8 sampled XML declarations across Order, Accounting and Party. The sampled graph passed SHACL. |
| Original CUAD v1 | 25 of 25 contract texts and 723 of 723 original annotated spans preserved. The graph passed SHACL. |
| Synthetic enterprise corpus | 34 of 34 readable documents, with 24 DOCX and 10 PDF. Live semantic precision was unavailable. |
| Workflow fixtures | 14 of 14 Airflow facts and 10 of 10 GitHub Actions facts. Both graphs passed SHACL. |
| Synthetic bridge experiment | 9 of 9 independent link decisions correct. |
| Synthetic probabilistic replay | 2 of 4 judged predictions correct before thresholding. The output separates original and adjusted confidence. |
| SEC | 3 of 3 expected Items in the synthetic filing. Actual filings were unavailable. |

The historical corpus validator passed against the pinned checkout. It checked
20 original documents, 72 ground-truth facts, 18 negative cases and 78
cross-document references.

An archived full OFBiz extraction lists 694 source files and 139,759 facts.
All 694 file hashes matched the pinned checkout at commit
`42819e5ae1d5339d3a204ac06b43e69d46a9c0ae`. The fresh full-release rebuild
was stopped after 17 minutes under memory pressure. It had produced no new
Turtle, so full-release SHACL conformance is unverified in this audit.

| Held-out synthetic drift | Precision | Recall | F1 | Decision coverage | Remediation accuracy |
| --- | ---: | ---: | ---: | ---: | ---: |
| Complete | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 |
| Incomplete | 1.000 | 0.850 | 0.919 | 0.436 | 0.308 |

The same 13 cases and three agents were used in both conditions. Incomplete
snapshots produced three positive and 19 negative abstentions. These metrics
describe the held-out synthetic workload.

## Performance

| Stage | Observations | Median ms | p95 ms |
| --- | ---: | ---: | ---: |
| FinPay commit to patch | 3 | 353.972 | 382.656 |
| Prepared-context drift assessment | 39 | 9.586 | 22.747 |
| Impact traversal | 354 | 0.029 | 0.050 |
| Severity calculation | 60 | 0.007 | 0.011 |
| Snapshot comparison | 117 | 0.181 | 0.266 |
| Full extraction of matched workflow commit | 3 | 5.334 | 6.928 |
| Incremental extraction of matched workflow commit | 3 | 2.067 | 10.598 |
| RDF partition loading | 6 | 13.407 | 48.375 |
| Fixed SPARQL query | 3 | 0.127 | 48.137 |

These are wall-clock samples from the audit host. The provider latency
metric is unavailable because the run used no live provider. The
[latency chart](outputs/evaluation/final-integration/latency.svg) and
[precision–recall figure](outputs/evaluation/final-integration/precision-recall.svg)
are available alongside the raw measurements. The benchmark predates
the final dashboard relationship-list addition. It does not exercise that
HTTP graph query, which was checked in the focused API tests.

## Reproduce

Follow the [run guide](HowToRun.md) and [configuration guide](docs/configuration.md)
to install the pinned requirements, prepare data and start the dashboard.

```bash
python scripts/demo_drift_orchestration.py --out /tmp/context-atlas-demo
python serve_contract_api.py --context-store /tmp/context-atlas-demo/quads
python evaluate.py system --out outputs/evaluation/offline-system
```

The demo directory must be new. The API serves the dashboard at
`http://127.0.0.1:8000/dashboard`. See the [orchestration guide](docs/drift-orchestration.md)
for live code or document work, [dataset guide](dataset/README.md) for the
pinned corpora, and [evaluation protocol](evaluation/system/README.md) for
labels, metrics and reproduction options.

## Remaining verification and research limits

- Actual SEC retrieval requires a configured monitored contact and accessible
  SEC endpoints or a pinned source-backed filing artifact. The configured
  environment supplied neither. The SEC fixture and mocked transport were
  exercised.
- The live model probe requires a configured local Ollama model. No vendor
  API or local model was enabled. Recorded and mocked responses exercise the
  router, validation and confidence rules. They do not establish live model
  accuracy or provider latency.
- The offline committed document path extracts explicit EARS clauses from
  readable text. OCR and arbitrary prose interpretation remain outside that
  path. Semantic corpus extraction and public-source retrieval can supply
  committed canonical RDF after independent verification.
- The complete proposal-wide VTOP and MediTrack trials, live bridge accuracy,
  real restart reduction and production-scale throughput remain unverified.
  The held-out drift corpus is synthetic and single-author. Heuristic
  severity and corroboration confidence have no calibration claim.
- Recommendations and acknowledgments are local receipts. External agents
  require an adapter and an explicit operator policy. See
  [research limitations](docs/research-limitations.md).

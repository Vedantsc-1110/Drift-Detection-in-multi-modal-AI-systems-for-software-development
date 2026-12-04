# Final implementation and acceptance audit

The repository implements the core context extraction, versioning and local agent remediation pipeline. It remains a research prototype with bounded experimental validation. Acceptance is scoped to the behavior and data identified below. The primary specification is the [19-page proposal](../Context_Project_Proposal_Final.pdf). The companion DOCX provides the separate Revision 2 decision policy.

## Integration findings and fixes

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P1 | The invoice I/O and policy routes queried static graphs. Contract queries missed some cross-partition links and treated Order as their only module. | `src/contextgraph/contract_api.py` now uses the current context consistently. Contract joins can follow an asserted clause link in the bridge partition while preserving ownership in the contract partition. The module route handles datamodel filenames and validates the module token. `tests/test_final_acceptance.py` checks versioned answers and explicit historical browsing. |
| P1 | Node and assertion views could select a stale archived graph when no scope was specified. Provenance exposed only a subset of probabilistic metadata. | Default browsing follows the active truth or input partitions. Request an explicit named graph for archived evidence. Assertion rows now include model ID, support type, source hash and original confidence. The same regression exercises stale and current records. |
| P1 | Delivery and acknowledgment did not show whether an agent actually executed a patch, and deferred decisions still appeared as recommendations. | `monitoring.py` queries the latest matching execution event through `drift/event_log.py`. The dashboard renders execution separately from delivery and shows deferred decisions and severity bounds. The empty registry dashboard now renders an explicit no-version state. |
| P1 | Publishing an empty version could leave the current pointer without a corresponding named graph after Oxigraph copied the empty source. | `drift/registry.py` now ensures the current named graph exists after copying. The acceptance test publishes empty truth and checks both historical and current named graphs through the same-origin assessment path. |
| P1 | The API's initial Turtle loader built an RDFLib copy before insertion, even for a fresh store. | `contract_store.py::load_initial_file` uses Oxigraph's native bulk loader for new partitions in the disposable startup store. Existing store import retains idempotent witness behavior. Tests verify graph isolation and rejection of replacements. |
| P1 | Dataset-free SPARQL could exhaust its request deadline while copying an unrelated working store. The server entry point read an unregistered deadline argument before startup. | `query_budget.py` selects an empty isolated worker when no dataset is read. Graph-dependent queries retain their read-only snapshot and deadline. `serve_contract_api.py` registers the bounded option for both storage modes. `tests/test_serve_dashboard.py` exercises both CLI modes. |
| P1 | A transient Windows file lock could interrupt publication of the public-corpus manifest after successful extraction. | `scripts/extract_public_corpora.py::_manifest/_publish` uses the existing bounded atomic replacement helper and separate staging files. `tests/test_public_corpora.py` covers an interrupted manifest refresh and checks final state and temporary-file cleanup. |
| P1 | An invalid legacy OFBiz root or component could produce misleading empty extraction output. | `pipeline.py` validates component availability before publication. `tests/test_final_acceptance.py` covers missing root and component without writing graph artifacts. |
| P2 | The legacy comparison scanned the snapshot repeatedly and invoked SPARQL even when the scoped RDF was identical. | `drift/sparql_diff.py` builds scope once and returns an empty diff for exact equality. Differences still use the documented SPARQL comparison and the old return format. |
| P1 | Demonstrations exercised either Git-to-patch or a single standalone provider call. | `scripts/demo_drift_orchestration.py --live-ollama` now joins an initial draft, a registered work checkpoint, an actual Git change, an evidence-backed RE-PLAN, graph validation, acknowledgment and an updated draft. The acceptance test uses a controlled provider and checks the recorded state against the committed graph. |
| P2 | Primary README instructions described the older recommendation-only path and used the companion DOCX as the main specification. | The README now links the PDF and gives separate installation, offline demo, live agent, corpus ingestion, validation and evaluation commands. |

The older Order-vocabulary pipeline has active command-line entry points and dedicated baseline tests. Its paired legacy and canonical implementations remain in the repository to preserve that evaluation and migration surface. No datasets, user work, or Git history were removed.

## End-to-end evidence

- **Source to graph.** Structural parsers, source hashes, RDF serialization, assertion witnesses and validation compose through the canonical named partitions. The actual OFBiz, CUAD and authored document/workflow datasets were evaluated separately. The all-six-family release path still lacks verified SEC input and independently reviewed bridge edges.
- **Graph to version and impact.** Version publication retains the pinned graph and a journal parent. The existing regression suite exercises immutable historical graphs, rename and deletion handling, incremental output equivalence, retries after publication, deduplicated delivery, concurrent triggers and idempotent acknowledgment. The API acceptance test checks history alongside the current version and queries the matching evidence.
- **Impact to action.** The runtime distinguishes recommendation, delivery, executed remediation and acknowledgment. The agent adapter verifies checkpoint integrity and uses an isolated work directory. The FinPay fixture validates the new Java return type in the graph and checks the corrected draft for that type. After a provider timeout, the demo can resume against its recorded version and patch. This is a narrow output check. The three live-agent OFBiz scenario remains outstanding.
- **Security and operational boundary.** The server binds to loopback. SPARQL update forms, federation and external dataset clauses are blocked by the query budget. Provider requests use bounded validation, retries and configured credentials; local Ollama accepts loopback endpoints only. The hosted or multi-tenant security boundary is out of scope.
- **Local browser mutations.** Assessment and orchestration reject a browser Origin different from the server origin. The loopback CLI also accepts only localhost Host headers, including on read requests. Same-origin dashboard actions and direct trusted CLI requests remain available. Authentication and tenant authorization remain deployment limits.
- **API and dashboard.** `tests/test_final_acceptance.py` enumerates registered application routes against a disposable persisted run. Existing tests verify expected query content, error handling, real browser rendering, SSE cursor handling, and remediation evidence. Monitoring statistics query stored named graphs and live records. See the test execution record for any blocked browser or deployment scope.

## Proposal comparison

| Target | Outcome |
| --- | --- |
| Above 95% deterministic coverage | 4,065/4,065 scored declarations. Groovy methods, constructors, a reference-parser error and full independent human inventory are outside the score. |
| Above 80% probabilistic accuracy and above 60% corroboration | The expert CUAD excerpt task scored 48/50 with 44/50 deterministic agreement. Open-ended business claims still require independent assessment. |
| At least 9/10 predefined SPARQL answers | Strict projection scored 5/10. The older fixture materialized candidates and scored 9/10. Both historical cross-artifact fixture projections had zero assertion coverage and failed SHACL. The separate source subsets and the fresh workflow run have their own validation results. |
| Three-module extraction below five minutes | The pinned measured run took 1,762.92 s and yielded 8,503,614 structural triples. |
| Drift report below 500 ms at demo scale | Local median 560.32 ms at about 500 triples. Separate Git-to-patch median 6,229.37 ms. |
| Above 90% restart reduction and correct remediation | Simulated tasks avoided all restarts with 79.6% work preserved. Complete snapshots scored 51/51 against the authored held-out actions and produced zero false positives on that set. The proposal's numeric thresholds scored 32/51 and remain a separate baseline. |
| Stable hashes across 30 runs | All 30 deterministic graph hashes and all 30 verdict hashes matched on the fixed fixtures. |

Prior benchmark outputs remain available as recorded results. They are neither replaced by source-fixture numbers nor presented as fresh acceptance measurements. [Raw research results](../evaluation/final-research/results.json) · [Research discussion](RESEARCH_RESULTS_AND_DISCUSSION.md) · [Full requirement trace](PROPOSAL_COMPLIANCE_MATRIX.md)

## Fresh execution evidence

- The context identification demo processed two workflow sources and wrote 908 Airflow triples and 1,035 CI/CD triples. Validation checked 78 assertions with zero invalid assertions, zero missing provenance and zero violations.
- Local Ollama `qwen2.5-coder:7b` generated the initial FinPay draft. Two subsequent provider calls timed out, during replanning and generation respectively. The second attempt persisted a successful replan and acknowledgment. The following resume reused the same patch and completed the final draft against `TransactionResult`, with checkpoint `urn:agent:B:checkpoint_3`. Agent A continued and observer C received RE-BRIEF.
- The separate Edge run passed 18 browser tests. Source-backed OFBiz regressions passed 25 after linking the real source tree at the expected path. The opt-in CUAD source smoke passed and the SEC smoke skipped for missing request identity.
- The SPARQL retest passed both the bounded isolation test and the existing graph-reading contract example. Two new regressions passed for the dataset-free worker and recovery after a failed provider replan.
- A new Windows virtual environment completed installation from `requirements.txt` after network access was granted. Package integrity checks passed. The installed NER model loaded, and the offline Git demo produced its three expected verdicts from the newly installed environment.
- A focused run in the clean environment passed 37 tests. These cover provenance writers, route integration, named graph versioning, drift comparisons and remediation recovery. The semantic provenance fixture now quotes its own synthetic source. The validation and witness requirements were retained, and an exact source quotation assertion was added.
- The first complete run reported 383 passed, 13 failed, 20 errors and 35 skipped. Most errors arose from an absent OFBiz source path. A clean-environment run with that source available and Edge and CUAD enabled reported 442 passed, 3 failed and 13 skipped. It still had the two old semantic fixtures in memory and exposed the interrupted EDGAR manifest publication.
- The final clean-environment full run reported **449 passed, 13 skipped, zero failures or errors in 658.42 seconds**. It enabled the Edge browser suite and original CUAD smoke test and used disposable scratch storage outside OneDrive. The full run skipped SEC, gated provider calls and the fixed-path legacy evaluation tests. The server CLI startup cases were added after full-suite collection and passed separately.
- The corrected merged-graph fixture and store/report checks passed all seven targeted tests. A separate run passed six legacy-path tests. The gated local Ollama provider smoke passed and the Groq smoke skipped.
- All 11 public-corpus tests passed after reusing the bounded replacement helper. The retry regression uses the offline SEC transport fixture and checks that an interrupted replacement preserves the previous manifest before the successful retry.
- Five server and Origin tests passed. Real loopback HTTP requests to the running server confirmed that the extracted workflow mode served its dashboard and counted 12 entities and 17 relationships. The persisted-agent mode served the dashboard, two immutable versions and three agent profiles.
- Loading the archived Order benchmark Turtle into a new local store produced 117,788 triples. All nine previously skipped legacy evaluation tests then passed, including the structural gold set and negative controls.
- The legacy live Ollama smoke test ran separately and passed in 178.22 seconds. It exercises schema and status checks on returned proposals. The FinPay run provides the separate evidence of actual agent execution and output changes. SEC and Groq remained gated.

[Machine-readable acceptance evidence](../evaluation/final-research/acceptance.json)

## Deliverables and code changes

- Created `FINAL_IMPLEMENTATION_REPORT.md`, `FINAL_ARCHITECTURE.md`, `PROPOSAL_COMPLIANCE_MATRIX.md`, `DEMO_GUIDE.md` and `KNOWN_LIMITATIONS.md`. Updated the root README.
- Added `scripts/summarize_acceptance.py`, the generated `evaluation/final-research/acceptance.json`, `tests/test_final_acceptance.py` and two recorded semantic fixtures with valid source evidence.
- Updated the serving and RDF layers in `serve_contract_api.py`, `contract_api.py`, `contract_store.py`, `query_budget.py`, `query_worker.py` and `monitoring.py`. Updated both dashboard JavaScript entry points.
- Updated `src/contextgraph/drift/api.py`, `registry.py`, `event_log.py`, `sparql_diff.py` and `agent_runtime.py`. Updated `src/contextgraph/__main__.py`, `pipeline.py`, `scripts/extract_public_corpora.py` and `scripts/demo_drift_orchestration.py`.
- Updated `tests/test_assertion_pipeline.py`, `tests/test_merged_end_to_end.py`, `tests/test_public_corpora.py`, `tests/test_serve_dashboard.py` and the synthetic Order service fixture under `tests/fixtures/ofbiz/`.

## Reproduce

Install the pinned requirements in a new virtual environment and set `PYTHONPATH` as shown in the README. The full Windows test command uses a unique scratch directory outside OneDrive. Use `scripts/summarize_acceptance.py --help` to combine JUnit, the live demo report and the workflow validation report as JSON. [Installation and test commands](../README.md) · [Demo guide](DEMO_GUIDE.md) · [Final research evaluation](FINAL_RESEARCH_EVALUATION.md)

```powershell
python scripts/summarize_acceptance.py --out .tools/acceptance.json --junit clean_final .tools/acceptance-junit.xml --demo .tools/demo-live --validation .tools/demo-identification-validation.json
```

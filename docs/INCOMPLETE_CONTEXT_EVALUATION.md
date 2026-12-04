# Drift detection under incomplete agent context

The legacy transit experiment reproduced the reported drop before the detector was edited. Its 13 held-out events produce 39 agent decisions per condition. Coverage went from 39/39 (100%) with complete snapshots to 17/39 (43.6%) with task-only snapshots. Exact remediation accuracy went from 39/39 to 12/39 (30.8%). The partial snapshots produced 17 true alerts and 22 abstentions, including three missed positives. Precision was 100%, recall 85.0%, and F1 91.9%. The supplied `--reproduce-original-only` command reproduced these counts again using the original comparison path. [Legacy benchmark design](../evaluation/system/README.md)

## Findings and implementation

| Finding | Evidence and change |
| --- | --- |
| An omitted old signature or obligation could look additive, losing breakage evidence and sometimes selecting the wrong action. | `src/contextgraph/drift/drift_detector.py::detect_agent` now uses facts recovered from relevant subjects in the checkpoint's pinned `urn:truth-version:*` graph. It attributes retrieved evidence to that graph and retains multivalued RDF deltas. `tests/test_incomplete_context.py::test_recovers_multivalued_breakage_through_a_missing_edge_and_cycle` exercises this against two later versions without mutating either the checkpoint or the pinned graph. |
| A path assembled from candidate or unproven cross-artifact edges could trigger a patch. | `drift/context_scope.py::scope_paths` retains the typed direction, optional edge semantics and cycle protection, and accepts root and edge filters. `drift/context_evidence.py::PartialContext` starts with observed work and checks provenance when following cross-artifact links. A qualified but unverified probabilistic edge can be reported as inferred. It cannot authorize a delta on its own. Reported confidences come from witness metadata. Confirmed paths can carry assertion evidence in a patch. |
| Dependencies and assumptions could be unobserved, unresolved, or ambiguous. | `drift/agent_runtime.py::AgentRuntime` records file reads and graph lookups, including empty lookups. It pins checkpoints to the observed version and rejects observation batches spanning versions. The detector separates observed, inferred and unknown scope, requires explicit keys and values for partial coordination evidence, and defers when there is no confirmed decision. |
| A point score could hide missing evidence, and the legacy RE-BRIEF placeholder could look like an executable recommendation. | `drift/severity.py::evidence_bounds` reports ranges using the proposal's six weights and identifies unbounded factors. These are evidence bounds, with no statistical confidence interpretation. `drift/drift_pipeline.py::run_agents` reports `decision_status` and `drift/orchestration.py::_decision` exposes a null recommended action for deferred decisions. The compatibility remediation field remains available, and deferred assessments carry no patch. |
| Valid witness literals could be rejected after an Oxigraph round trip. Windows source paths could also fail to map to changed artifacts. | `src/contextgraph/bridges.py::_qualified_witness` interprets validated RDF string values consistently. `drift/change_detector.py::map_changed_modules` converts file URIs to native paths, and `drift/drift_detector.py::_stale_references` returns portable path separators in findings. |

The proposal's typed impact traversal and weighted severity policy informed the implementation. The original numeric threshold policy and the existing Revision 2 action table remain available. The evaluation compares Revision 2 with and without the incomplete-context recovery path. [Proposal, §7.3](../Context_Project_Proposal_Final.pdf)

## Held-out evaluation

Thirteen authored cold-chain and fulfillment scenarios were specified separately from the development regressions before implementation. They cover direct service changes, Java dependencies and cycles, a runtime constraint, an optional dependency, verified document and contract constraints, a speculative bridge, an unwitnessed bridge, a reversed invocation, an unrelated filing, and a no-change control. The evaluator gives both engines identical checkpoint content and keeps scenario labels outside the calls to the detector. The fixtures are RDF research scenarios. No enterprise dataset, model provider, or upstream extractor is exercised by this benchmark.

Each case has three omission mechanisms at each level. Random omission uses a fixed per-case seed. Critical omission removes the pre-change value and dependency links first. Artifact omission groups rows by artifact type, starting with the changed artifact type and filling any remaining budget from other groups. A boundary group can be partially removed. Provenance for removed assertions is removed alongside them, and the denominator is payload facts. Rounding produced actual ranges of 8.0–11.5%, 23.1–26.1%, 48.0–52.2%, and 73.9–76.9%. The three 0% masks are repeated measurements of the same cases. The 390 observations are paired runs over 13 cases and are correlated within cases. [Cases](../evaluation/system/incomplete_context_cases.json) · [Per-run results](../evaluation/system/incomplete_context_results.json)

Precision counts confirmed alerts. Recall and the false-negative rate count abstained positives as missed alerts. The false-positive denominator includes all negatives. Coverage counts non-deferred decisions. Accuracy among decisions requires both the correct drift categories and the exact remediation. Overall remediation accuracy uses exact actions across all cases, with deferred or failed decisions scored incorrect. Latency measures `run_agents` with the temporary Oxigraph store and checkpoint already populated. Publication, extraction and notification are outside the timer. The submitted run used Python 3.14.8 on Windows 11 with 12 logical processors visible, while regression tests shared the host. Percentages are rounded.

| Missing | Method | Precision | Recall | F1 | False positives | False negatives | Coverage | Accuracy among decisions | Overall remediation accuracy | Unnecessary restarts | Median / p95 ms |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0% | Original | 88.9% | 100.0% | 94.1% | 20.0% | 0.0% | 100.0% | 92.3% | 92.3% | 0.0% | 54.5 / 77.1 |
| 0% | Improved | 88.9% | 100.0% | 94.1% | 20.0% | 0.0% | 100.0% | 92.3% | 92.3% | 0.0% | 54.3 / 89.3 |
| 10% | Original | 88.9% | 100.0% | 94.1% | 20.0% | 0.0% | 69.2% | 66.7% | 46.2% | 0.0% | 53.4 / 112.1 |
| 10% | Improved | 100.0% | 100.0% | 100.0% | 0.0% | 0.0% | 61.5% | 100.0% | 61.5% | 0.0% | 59.4 / 107.8 |
| 25% | Original | 88.9% | 100.0% | 94.1% | 20.0% | 0.0% | 69.2% | 59.3% | 41.0% | 0.0% | 61.1 / 106.7 |
| 25% | Improved | 100.0% | 100.0% | 100.0% | 0.0% | 0.0% | 61.5% | 100.0% | 61.5% | 0.0% | 60.3 / 117.2 |
| 50% | Original | 88.9% | 100.0% | 94.1% | 20.0% | 0.0% | 69.2% | 59.3% | 41.0% | 0.0% | 60.8 / 122.7 |
| 50% | Improved | 100.0% | 100.0% | 100.0% | 0.0% | 0.0% | 61.5% | 100.0% | 61.5% | 0.0% | 70.4 / 116.9 |
| 75% | Original | 88.9% | 100.0% | 94.1% | 20.0% | 0.0% | 69.2% | 55.6% | 38.5% | 0.0% | 66.6 / 130.1 |
| 75% | Improved | 100.0% | 100.0% | 100.0% | 0.0% | 0.0% | 61.5% | 100.0% | 61.5% | 0.0% | 73.8 / 124.5 |

At each nonzero level there were 24 positive decisions and 15 negative cases. Recovery corrected document and contract cases previously classified as additive. The unwitnessed policy case accounted for all three legacy false positives per level. The new partial-context policy deferred that case under all three masks and deferred all other negatives with open scope. The full-snapshot comparison retained the existing false alert on the unwitnessed policy. All 390 detector calls completed. There were no cases requiring RESTART, so the observed restart rate does not establish performance on restart-eligible changes.

## Reproduce

Run from the repository root in PowerShell.

```powershell
python scripts/evaluate_incomplete_context.py --reproduce-original-only
python scripts/evaluate_incomplete_context.py --seed 1024
$env:PYTHONPATH = 'src'
python -m pytest -q tests/test_incomplete_context.py tests/test_agent_drift_revision2.py tests/test_agent_runtime.py tests/test_remediation_execution.py tests/test_drift_orchestration.py tests/test_contract_store.py tests/test_bridges.py
```

The regression command completed with 47 passed and 43 dependency deprecation warnings. The replay commands completed successfully.

Recovery is limited to 256 reachable subjects in the pinned RDF version. It does not fetch external documents or invent evidence for an entirely absent dependency. The registry still loads RDF graph views for traversal. The tested masks left enough typed scope to resolve all positive cases in this dataset. Real missing roots, unavailable authoritative versions, missing source artifacts and larger stores can reduce coverage or raise latency. The separate regression cases exercise unresolved roots and an explicitly wrong direction.

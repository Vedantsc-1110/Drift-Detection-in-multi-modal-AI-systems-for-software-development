# Context drift benchmark

Split **held-out**, seed **20261201**.
Drift cases are synthetic. Latencies are measured wall-clock times on the recorded machine. Severity scores are heuristic.

## Extraction, linking and validation

| Workload | Origin | Metric | Result |
| --- | --- | --- | --- |
| airflow | synthetic-held-out | deterministic_extraction_recall | 1.000 |
| airflow | synthetic-held-out | SHACL conformance | True (0 violations) |
| airflow | synthetic-held-out | Valid assertion fraction | 1.000 |
| github_actions | synthetic-held-out | deterministic_extraction_recall | 1.000 |
| github_actions | synthetic-held-out | SHACL conformance | True (0 violations) |
| github_actions | synthetic-held-out | Valid assertion fraction | 1.000 |
| bridges | synthetic-held-out | cross_artifact_linking_accuracy | 1.000 |
| recorded_fixture | synthetic-replay | judgment_coverage | 1.000 |
| recorded_fixture | synthetic-replay | probabilistic_extraction_precision | 0.500 |
| live_llm | Unavailable | Opt in with --live-llm and configure Groq or Ollama. | Unavailable |
| ofbiz | real | deterministic_extraction_recall | 1.000 |
| ofbiz | real | SHACL conformance | True (0 violations) |
| ofbiz | real | Valid assertion fraction | 1.000 |
| enterprise_documents | synthetic | document_readability | 1.000 |
| enterprise_documents | synthetic | probabilistic_extraction_precision | Unavailable (No independent semantic claim judgments accompany the enterprise corpus.) |
| enterprise_documents | synthetic | SHACL conformance | True (0 violations) |
| enterprise_documents | synthetic | Valid assertion fraction | 1.000 |
| cuad | real | document_text_accuracy | 1.000 |
| cuad | real | annotation_projection_recall | 1.000 |
| cuad | real | annotation_projection_precision | 1.000 |
| cuad | real | SHACL conformance | True (0 violations) |
| cuad | real | Valid assertion fraction | 1.000 |
| edgar_fixture | synthetic | section_recall | 1.000 |
| edgar_fixture | synthetic | SHACL conformance | True (0 violations) |
| edgar_fixture | synthetic | Valid assertion fraction | 1.000 |
| edgar | Unavailable | No actual SEC extraction supplied. Use --edgar-ttl with pinned source-backed output. | Unavailable |

## Drift, baselines and ablations

| Method | Snapshot condition | Precision | Recall | F1 | FPR | FNR | Coverage | Exact classes | Severity | Remediation | Traceability |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| full_pipeline | complete | 1.000 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 |
| full_refresh | complete | 0.513 | 1.000 | 0.678 | 1.000 | 0.000 | 1.000 | 0.000 | 0.000 | 0.000 | Unavailable |
| file_change | complete | 0.875 | 0.350 | 0.500 | 0.053 | 0.650 | 1.000 | 0.462 | 0.000 | 0.462 | Unavailable |
| snapshot_only | complete | 1.000 | 0.350 | 0.519 | 0.000 | 0.650 | 1.000 | 0.641 | 0.350 | 0.667 | 1.000 |
| without_semantic_extraction | complete | 1.000 | 0.600 | 0.750 | 0.000 | 0.400 | 0.949 | 0.718 | 0.600 | 0.769 | 1.000 |
| without_deterministic | complete | 1.000 | 0.300 | 0.462 | 0.000 | 0.700 | 0.154 | 0.128 | 0.300 | 0.282 | 1.000 |
| without_probabilistic | complete | 1.000 | 0.600 | 0.750 | 0.000 | 0.400 | 0.949 | 0.718 | 0.600 | 0.769 | 1.000 |
| without_bridges | complete | 1.000 | 0.700 | 0.824 | 0.000 | 0.300 | 1.000 | 0.795 | 0.700 | 0.821 | 1.000 |
| without_agent_snapshots | complete | 1.000 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 |
| without_impact_traversal | complete | 1.000 | 0.350 | 0.519 | 0.000 | 0.650 | 1.000 | 0.641 | 0.350 | 0.667 | 1.000 |
| without_severity | complete | 1.000 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 | 1.000 | 0.450 | 0.872 | 1.000 |
| without_graduation | complete | 1.000 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 | 1.000 | 1.000 | 0.487 | 1.000 |
| full_pipeline | incomplete | 1.000 | 0.850 | 0.919 | 0.000 | 0.150 | 0.436 | 0.436 | 0.850 | 0.308 | 1.000 |
| full_refresh | incomplete | 0.513 | 1.000 | 0.678 | 1.000 | 0.000 | 1.000 | 0.000 | 0.000 | 0.000 | Unavailable |
| file_change | incomplete | 0.875 | 0.350 | 0.500 | 0.053 | 0.650 | 1.000 | 0.462 | 0.000 | 0.462 | Unavailable |
| snapshot_only | incomplete | 1.000 | 0.250 | 0.400 | 0.000 | 0.750 | 0.128 | 0.103 | 0.250 | 0.282 | 1.000 |
| without_semantic_extraction | incomplete | 1.000 | 0.500 | 0.667 | 0.000 | 0.500 | 0.256 | 0.205 | 0.500 | 0.282 | 1.000 |
| without_deterministic | incomplete | 1.000 | 0.250 | 0.400 | 0.000 | 0.750 | 0.128 | 0.103 | 0.250 | 0.179 | 1.000 |
| without_probabilistic | incomplete | 1.000 | 0.500 | 0.667 | 0.000 | 0.500 | 0.256 | 0.205 | 0.500 | 0.282 | 1.000 |
| without_bridges | incomplete | 1.000 | 0.550 | 0.710 | 0.000 | 0.450 | 0.282 | 0.231 | 0.550 | 0.308 | 1.000 |
| without_agent_snapshots | incomplete | 1.000 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 |
| without_impact_traversal | incomplete | 1.000 | 0.250 | 0.400 | 0.000 | 0.750 | 0.128 | 0.103 | 0.250 | 0.282 | 1.000 |
| without_severity | incomplete | 1.000 | 0.850 | 0.919 | 0.000 | 0.150 | 0.436 | 0.436 | 0.400 | 0.179 | 1.000 |
| without_graduation | incomplete | 1.000 | 0.850 | 0.919 | 0.000 | 0.150 | 0.436 | 0.436 | 0.850 | 0.000 | 1.000 |

## Severity, confidence and abstentions

| Method | Snapshot | Repeat consistency | Abstained positives | Abstained negatives |
| --- | --- | --- | --- | --- |
| full_pipeline | complete | 1.000 | 0 | 0 |
| full_pipeline | incomplete | 1.000 | 3 | 19 |

| Same recorded claims | Precision at configured threshold | Recall at configured threshold |
| --- | --- | --- |
| original_confidence | 0.500 | 0.500 |
| adjusted_confidence | 0.667 | 1.000 |

## Performance

| Workload | Stage | Observations | Median ms | p95 ms |
| --- | --- | --- | --- | --- |
| enterprise_documents | document_local | 1 | 86120.435 | 86120.435 |
| enterprise_documents | document_pipeline_wall | 1 | 86120.435 | 86120.435 |
| file_change/complete | baseline_decision | 13 | 0.004 | 0.005 |
| file_change/incomplete | baseline_decision | 13 | 0.004 | 0.006 |
| finpay_git_demo | git_baseline_publication | 3 | 289.859 | 329.411 |
| finpay_git_demo | git_to_patch | 3 | 353.972 | 382.656 |
| full_pipeline/complete | drift_end_to_end | 39 | 9.586 | 22.747 |
| full_pipeline/complete | impact_traversal | 354 | 0.029 | 0.050 |
| full_pipeline/complete | severity_calculation | 60 | 0.007 | 0.011 |
| full_pipeline/complete | snapshot_comparison | 117 | 0.181 | 0.266 |
| full_pipeline/incomplete | drift_end_to_end | 39 | 8.084 | 14.129 |
| full_pipeline/incomplete | impact_traversal | 354 | 0.021 | 0.048 |
| full_pipeline/incomplete | severity_calculation | 51 | 0.007 | 0.010 |
| full_pipeline/incomplete | snapshot_comparison | 117 | 0.185 | 0.278 |
| full_refresh/complete | full_context_refresh | 39 | 36.460 | 85.426 |
| full_refresh/incomplete | full_context_refresh | 39 | 38.548 | 121.088 |
| ofbiz_xml_sample | extraction_full | 3 | 8343.658 | 10384.179 |
| real_cuad | extraction_full | 1 | 100058.426 | 100058.426 |
| same_commit | git_extraction_full | 3 | 5.334 | 6.928 |
| same_commit | incremental_extraction | 3 | 2.067 | 10.598 |
| semantic_recorded_fixture | semantic_local | 1 | 4.617 | 4.617 |
| snapshot_only/complete | drift_end_to_end | 39 | 8.318 | 12.171 |
| snapshot_only/complete | impact_traversal | 354 | 0.011 | 0.017 |
| snapshot_only/complete | severity_calculation | 21 | 0.009 | 0.015 |
| snapshot_only/complete | snapshot_comparison | 117 | 0.145 | 0.228 |
| snapshot_only/incomplete | drift_end_to_end | 39 | 7.551 | 11.571 |
| snapshot_only/incomplete | impact_traversal | 354 | 0.011 | 0.017 |
| snapshot_only/incomplete | severity_calculation | 15 | 0.008 | 0.014 |
| snapshot_only/incomplete | snapshot_comparison | 117 | 0.145 | 0.247 |
| synthetic_sec_fixture | extraction_full | 1 | 4935.737 | 4935.737 |
| synthetic_workflows | extraction_full | 3 | 69.059 | 365.769 |
| synthetic_workflows | rdf_graph_loading | 6 | 13.407 | 48.375 |
| synthetic_workflows | sparql_latency | 3 | 0.127 | 48.137 |
| without_agent_snapshots/complete | drift_end_to_end | 39 | 9.386 | 17.201 |
| without_agent_snapshots/complete | impact_traversal | 354 | 0.028 | 0.052 |
| without_agent_snapshots/complete | severity_calculation | 60 | 0.007 | 0.010 |
| without_agent_snapshots/complete | snapshot_comparison | 117 | 0.174 | 0.276 |
| without_agent_snapshots/incomplete | drift_end_to_end | 39 | 10.106 | 18.748 |
| without_agent_snapshots/incomplete | impact_traversal | 354 | 0.028 | 0.051 |
| without_agent_snapshots/incomplete | severity_calculation | 60 | 0.007 | 0.011 |
| without_agent_snapshots/incomplete | snapshot_comparison | 117 | 0.177 | 0.285 |
| without_bridges/complete | drift_end_to_end | 39 | 7.716 | 14.304 |
| without_bridges/complete | impact_traversal | 354 | 0.024 | 0.045 |
| without_bridges/complete | severity_calculation | 42 | 0.007 | 0.011 |
| without_bridges/complete | snapshot_comparison | 117 | 0.161 | 0.268 |
| without_bridges/incomplete | drift_end_to_end | 39 | 7.650 | 10.738 |
| without_bridges/incomplete | impact_traversal | 354 | 0.020 | 0.041 |
| without_bridges/incomplete | severity_calculation | 33 | 0.007 | 0.015 |
| without_bridges/incomplete | snapshot_comparison | 117 | 0.175 | 0.266 |
| without_deterministic/complete | drift_end_to_end | 39 | 6.609 | 14.703 |
| without_deterministic/complete | impact_traversal | 354 | 0.017 | 0.044 |
| without_deterministic/complete | severity_calculation | 18 | 0.008 | 0.015 |
| without_deterministic/complete | snapshot_comparison | 117 | 0.122 | 0.282 |
| without_deterministic/incomplete | drift_end_to_end | 39 | 6.256 | 12.016 |
| without_deterministic/incomplete | impact_traversal | 354 | 0.016 | 0.035 |
| without_deterministic/incomplete | severity_calculation | 15 | 0.008 | 0.009 |
| without_deterministic/incomplete | snapshot_comparison | 117 | 0.117 | 0.224 |
| without_graduation/complete | drift_end_to_end | 39 | 8.994 | 12.440 |
| without_graduation/complete | impact_traversal | 354 | 0.029 | 0.050 |
| without_graduation/complete | severity_calculation | 60 | 0.007 | 0.013 |
| without_graduation/complete | snapshot_comparison | 117 | 0.172 | 0.270 |
| without_graduation/incomplete | drift_end_to_end | 39 | 7.900 | 17.037 |
| without_graduation/incomplete | impact_traversal | 354 | 0.020 | 0.047 |
| without_graduation/incomplete | severity_calculation | 51 | 0.007 | 0.016 |
| without_graduation/incomplete | snapshot_comparison | 117 | 0.185 | 0.271 |
| without_semantic_extraction/complete | drift_end_to_end | 39 | 7.442 | 9.837 |
| without_semantic_extraction/complete | impact_traversal | 354 | 0.023 | 0.044 |
| without_semantic_extraction/complete | severity_calculation | 36 | 0.007 | 0.015 |
| without_semantic_extraction/complete | snapshot_comparison | 117 | 0.146 | 0.219 |
| without_semantic_extraction/incomplete | drift_end_to_end | 39 | 6.991 | 8.847 |
| without_semantic_extraction/incomplete | impact_traversal | 354 | 0.020 | 0.039 |
| without_semantic_extraction/incomplete | severity_calculation | 30 | 0.007 | 0.010 |
| without_semantic_extraction/incomplete | snapshot_comparison | 117 | 0.159 | 0.215 |
| without_severity/complete | drift_end_to_end | 39 | 9.071 | 12.845 |
| without_severity/complete | impact_traversal | 354 | 0.028 | 0.052 |
| without_severity/complete | snapshot_comparison | 117 | 0.174 | 0.266 |
| without_severity/incomplete | drift_end_to_end | 39 | 8.169 | 12.449 |
| without_severity/incomplete | impact_traversal | 354 | 0.021 | 0.049 |
| without_severity/incomplete | snapshot_comparison | 117 | 0.183 | 0.273 |

Each CSV and the detailed JSON accompany this report. The JSON includes per-agent results, input fingerprints, confidence intervals and diagnostics.

The [precision–recall figure](precision-recall.svg) uses a fixed replay fixture. The [latency figure](latency.svg) shows local and provider stages separately when present.

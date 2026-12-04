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
| enterprise_documents | document_local | 1 | 4611.059 | 4611.059 |
| enterprise_documents | document_pipeline_wall | 1 | 4611.059 | 4611.059 |
| file_change/complete | baseline_decision | 13 | 0.003 | 0.005 |
| file_change/incomplete | baseline_decision | 13 | 0.003 | 0.003 |
| finpay_git_demo | git_baseline_publication | 3 | 226.698 | 226.939 |
| finpay_git_demo | git_to_patch | 3 | 255.219 | 262.039 |
| full_pipeline/complete | drift_end_to_end | 39 | 8.295 | 11.092 |
| full_pipeline/complete | impact_traversal | 354 | 0.026 | 0.044 |
| full_pipeline/complete | severity_calculation | 60 | 0.006 | 0.010 |
| full_pipeline/complete | snapshot_comparison | 117 | 0.158 | 0.236 |
| full_pipeline/incomplete | drift_end_to_end | 39 | 7.359 | 10.158 |
| full_pipeline/incomplete | impact_traversal | 354 | 0.019 | 0.040 |
| full_pipeline/incomplete | severity_calculation | 51 | 0.006 | 0.009 |
| full_pipeline/incomplete | snapshot_comparison | 117 | 0.171 | 0.252 |
| full_refresh/complete | full_context_refresh | 39 | 30.738 | 40.301 |
| full_refresh/incomplete | full_context_refresh | 39 | 30.988 | 40.096 |
| ofbiz_xml_sample | extraction_full | 3 | 5741.816 | 7061.583 |
| real_cuad | extraction_full | 1 | 56579.820 | 56579.820 |
| same_commit | git_extraction_full | 3 | 3.826 | 5.226 |
| same_commit | incremental_extraction | 3 | 1.776 | 2.126 |
| semantic_recorded_fixture | semantic_local | 1 | 2.023 | 2.023 |
| snapshot_only/complete | drift_end_to_end | 39 | 7.441 | 10.960 |
| snapshot_only/complete | impact_traversal | 354 | 0.010 | 0.015 |
| snapshot_only/complete | severity_calculation | 21 | 0.007 | 0.009 |
| snapshot_only/complete | snapshot_comparison | 117 | 0.133 | 0.207 |
| snapshot_only/incomplete | drift_end_to_end | 39 | 7.012 | 9.745 |
| snapshot_only/incomplete | impact_traversal | 354 | 0.010 | 0.015 |
| snapshot_only/incomplete | severity_calculation | 15 | 0.008 | 0.011 |
| snapshot_only/incomplete | snapshot_comparison | 117 | 0.138 | 0.214 |
| synthetic_sec_fixture | extraction_full | 1 | 9.462 | 9.462 |
| synthetic_workflows | extraction_full | 3 | 58.554 | 61.479 |
| synthetic_workflows | rdf_graph_loading | 6 | 12.989 | 17.846 |
| synthetic_workflows | sparql_latency | 3 | 0.154 | 5.099 |
| without_agent_snapshots/complete | drift_end_to_end | 39 | 8.891 | 13.764 |
| without_agent_snapshots/complete | impact_traversal | 354 | 0.026 | 0.044 |
| without_agent_snapshots/complete | severity_calculation | 60 | 0.006 | 0.009 |
| without_agent_snapshots/complete | snapshot_comparison | 117 | 0.160 | 0.235 |
| without_agent_snapshots/incomplete | drift_end_to_end | 39 | 8.910 | 13.803 |
| without_agent_snapshots/incomplete | impact_traversal | 354 | 0.027 | 0.048 |
| without_agent_snapshots/incomplete | severity_calculation | 60 | 0.006 | 0.009 |
| without_agent_snapshots/incomplete | snapshot_comparison | 117 | 0.165 | 0.239 |
| without_bridges/complete | drift_end_to_end | 39 | 7.208 | 11.151 |
| without_bridges/complete | impact_traversal | 354 | 0.020 | 0.041 |
| without_bridges/complete | severity_calculation | 42 | 0.006 | 0.009 |
| without_bridges/complete | snapshot_comparison | 117 | 0.144 | 0.211 |
| without_bridges/incomplete | drift_end_to_end | 39 | 7.016 | 10.043 |
| without_bridges/incomplete | impact_traversal | 354 | 0.018 | 0.037 |
| without_bridges/incomplete | severity_calculation | 33 | 0.006 | 0.010 |
| without_bridges/incomplete | snapshot_comparison | 117 | 0.162 | 0.221 |
| without_deterministic/complete | drift_end_to_end | 39 | 5.822 | 10.738 |
| without_deterministic/complete | impact_traversal | 354 | 0.015 | 0.033 |
| without_deterministic/complete | severity_calculation | 18 | 0.006 | 0.012 |
| without_deterministic/complete | snapshot_comparison | 117 | 0.105 | 0.213 |
| without_deterministic/incomplete | drift_end_to_end | 39 | 6.122 | 8.962 |
| without_deterministic/incomplete | impact_traversal | 354 | 0.015 | 0.031 |
| without_deterministic/incomplete | severity_calculation | 15 | 0.008 | 0.011 |
| without_deterministic/incomplete | snapshot_comparison | 117 | 0.111 | 0.207 |
| without_graduation/complete | drift_end_to_end | 39 | 8.357 | 11.286 |
| without_graduation/complete | impact_traversal | 354 | 0.026 | 0.044 |
| without_graduation/complete | severity_calculation | 60 | 0.006 | 0.009 |
| without_graduation/complete | snapshot_comparison | 117 | 0.160 | 0.233 |
| without_graduation/incomplete | drift_end_to_end | 39 | 7.357 | 10.090 |
| without_graduation/incomplete | impact_traversal | 354 | 0.019 | 0.042 |
| without_graduation/incomplete | severity_calculation | 51 | 0.006 | 0.009 |
| without_graduation/incomplete | snapshot_comparison | 117 | 0.169 | 0.247 |
| without_semantic_extraction/complete | drift_end_to_end | 39 | 6.715 | 9.208 |
| without_semantic_extraction/complete | impact_traversal | 354 | 0.020 | 0.037 |
| without_semantic_extraction/complete | severity_calculation | 36 | 0.006 | 0.009 |
| without_semantic_extraction/complete | snapshot_comparison | 117 | 0.131 | 0.193 |
| without_semantic_extraction/incomplete | drift_end_to_end | 39 | 6.539 | 7.618 |
| without_semantic_extraction/incomplete | impact_traversal | 354 | 0.018 | 0.033 |
| without_semantic_extraction/incomplete | severity_calculation | 30 | 0.006 | 0.009 |
| without_semantic_extraction/incomplete | snapshot_comparison | 117 | 0.144 | 0.193 |
| without_severity/complete | drift_end_to_end | 39 | 8.245 | 11.166 |
| without_severity/complete | impact_traversal | 354 | 0.026 | 0.044 |
| without_severity/complete | snapshot_comparison | 117 | 0.159 | 0.229 |
| without_severity/incomplete | drift_end_to_end | 39 | 7.314 | 9.537 |
| without_severity/incomplete | impact_traversal | 354 | 0.018 | 0.039 |
| without_severity/incomplete | snapshot_comparison | 117 | 0.167 | 0.251 |

Each CSV and the detailed JSON accompany this report. The JSON includes per-agent results, input fingerprints, confidence intervals and diagnostics.

The [precision–recall figure](precision-recall.svg) uses a fixed replay fixture. The [latency figure](latency.svg) shows local and provider stages separately when present.

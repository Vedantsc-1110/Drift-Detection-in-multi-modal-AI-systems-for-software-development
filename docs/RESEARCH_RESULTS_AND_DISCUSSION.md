# Results and Discussion

We evaluated the system on three Apache OFBiz 24.09.07 modules, an expert-annotated CUAD task,
and held-out synthetic graph and drift scenarios. The provider replay is reported as mocked.
Results refer to the evaluated scope and experimental configuration. Separate scenario-level
records retain all mismatches, abstentions, extraction failures, and unavailable experiments.

## Deterministic extraction

| Module | Declaration type | Gold | Predicted | Precision | Recall | F1 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| order | service | 467 | 467 | 100.0% | 100.0% | 100.0% |
| order | entity | 112 | 112 | 100.0% | 100.0% | 100.0% |
| order | view-entity | 55 | 55 | 100.0% | 100.0% | 100.0% |
| order | method | 1328 | 1328 | 100.0% | 100.0% | 100.0% |
| accounting | service | 808 | 808 | 100.0% | 100.0% | 100.0% |
| accounting | entity | 160 | 160 | 100.0% | 100.0% | 100.0% |
| accounting | view-entity | 40 | 40 | 100.0% | 100.0% | 100.0% |
| accounting | method | 590 | 590 | 100.0% | 100.0% | 100.0% |
| party | service | 257 | 257 | 100.0% | 100.0% | 100.0% |
| party | entity | 82 | 82 | 100.0% | 100.0% | 100.0% |
| party | view-entity | 41 | 41 | 100.0% | 100.0% | 100.0% |
| party | method | 125 | 125 | 100.0% | 100.0% | 100.0% |

The independent reference counted **4,065** declarations. Aggregate coverage was **100.0%** with 100.0% precision. Fresh OFBiz extraction selected 732 source files, reported 0 parse failures and 38 skipped files, and wrote **8,503,614 structural triples**. Cold wall time was **1762.92 s** and peak process RSS was **654.1 MiB**.

The extractor exposed 433 Groovy method declarations outside the independently scored Java method scope. Missing Groovy gold and unresolved reference diagnostics limit the coverage claim. The independent reference is parser-diverse and still requires manual confirmation to meet the proposal's definition.

## Probabilistic extraction and ablation

With **10 successful provider batches**, the sampled CUAD evaluation recorded **50/50 requested cases processed**. The observed provider was ollama:qwen2.5-coder:7b.

| Method | Correct out of all sampled cases | Emitted predictions | Agreement | Unsupported | Brier |
| --- | ---: | ---: | ---: | ---: | ---: |
| deterministic | 88.0% | 50 | Unavailable | 0.0% | Unavailable |
| probabilistic | 96.0% | 50 | 88.0% | 0.0% | 0.0400 |
| hybrid without corroboration | 96.0% | 50 | 88.0% | 0.0% | 0.0400 |
| hybrid | 96.0% | 50 | 88.0% | 0.0% | 0.0400 |

The seeded live selection pass took 1692.36 s, including local validation and scoring. The deterministic baseline took 0.0255 s. The two hybrid policies reuse the live requests, so they do not constitute separate provider runs.

The confidence bin beginning at 0.8 contained 50 claims, with mean confidence 100.0% and observed accuracy 96.0%.

The CUAD result measures selection from gold-centered public excerpts. Confidence reliability applies to model outputs with an observed decision. It does not establish enterprise semantic accuracy.

The Section 11 open-ended business-purpose accuracy and corroboration targets remain unverified. No qualifying review of 50 sampled business claims was available.

| Synthetic replay method | Judged correctness | Gold coverage | Unsupported | Local ms |
| --- | ---: | ---: | ---: | ---: |
| deterministic | 100.0% | 100.0% | 0 | 179.67 |
| probabilistic_replay | 50.0% | 100.0% | 2 | 25526.17 |
| hybrid_without_corroboration | 50.0% | 100.0% | 2 | 25705.83 |
| complete_hybrid | 100.0% | 100.0% | 0 | 25705.83 |

Ablation replays share the measured full scoring cost. Provider and causal performance are not inferred from the four-claim fixture.

## Cross-artifact graph

- **strict_verified** answered 5/10 predefined questions and materialized 0/20 reviewed synthetic positives. SHACL conformance was False. Assertion coverage was 0.0%. All tested partitions round-tripped and the default graph stayed empty (True).
- **legacy_candidate_projection** answered 9/10 predefined questions and materialized 20/20 reviewed synthetic positives. SHACL conformance was False. Assertion coverage was 0.0%. All tested partitions round-tripped and the default graph stayed empty (True).
- **ofbiz_xml_sample** real. SHACL True, assertion coverage 100.0%.
- **enterprise_documents** synthetic. SHACL True, assertion coverage 100.0%.
- **airflow** deterministic fixture recall 100.0%, SHACL True.
- **github_actions** deterministic fixture recall 100.0%, SHACL True.
- **cuad** real. Count 20. SHACL True on 1 sampled contract(s), assertion coverage 100.0%.
  Projected 532/532 reviewed CUAD spans with 100.0% exact-span precision.
- **edgar** unavailable. No verified SEC Turtle export supplied.

These outcomes separate query expressibility and test fixture assertions from review of real business relationships. Candidate projection may improve query recall by asserting relationships without validated evidence. The strict projection is the deployable comparison.

## Drift and remedies

| Treatment | Precision | Recall | F1 | FP | FN including positive deferrals | Exact action |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| restart_all | 49.0% | 100.0% | 65.8% | 26 | 0 | 0.0% |
| file_change | 81.8% | 36.0% | 50.0% | 2 | 16 | 47.1% |
| untyped | 49.0% | 100.0% | 65.8% | 26 | 0 | 47.1% |
| typed_ungraded | 100.0% | 100.0% | 100.0% | 0 | 0 | 51.0% |
| complete | 100.0% | 100.0% | 100.0% | 0 | 0 | 100.0% |

| Treatment | Restart reduction | Work preserved | Recomputed units | Wasted units | Completed | Correct output |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| restart_all | 0.0% | 0.0% | 255 | 203 | 100.0% | 100.0% |
| file_change | 100.0% | 100.0% | 0 | 0 | 100.0% | 51.0% |
| untyped | 100.0% | 77.3% | 58 | 6 | 100.0% | 100.0% |
| typed_ungraded | 100.0% | 100.0% | 0 | 0 | 100.0% | 51.0% |
| complete | 100.0% | 79.6% | 52 | 0 | 100.0% | 100.0% |

The original numeric thresholds against the same held-out action labels: 62.7%. The work-preservation and correctness measurements are outcomes of an executable toy task. They do not measure real LLM task completion or economic savings.

## Scalability, determinism, and incomplete context

| Latency stage | Workload | n | Median ms | p95 ms | Max ms |
| --- | --- | ---: | ---: | ---: | ---: |
| extraction_cold | 16 | 3 | 35575.60 | 42565.31 | 42565.31 |
| extraction_cold | 4 | 3 | 59077.87 | 151300.46 | 151300.46 |
| extraction_cold | 48 | 3 | 37695.21 | 40877.38 | 40877.38 |
| extraction_full | ofbiz_xml_sample | 1 | 68549.96 | 68549.96 | 68549.96 |
| extraction_full | real_cuad | 1 | 5473175.41 | 5473175.41 | 5473175.41 |
| extraction_full | synthetic_workflows | 1 | 4150.03 | 4150.03 | 4150.03 |
| extraction_incremental | 16 | 3 | 29307.09 | 35093.03 | 35093.03 |
| extraction_incremental | 4 | 3 | 60081.19 | 80293.82 | 80293.82 |
| extraction_incremental | 48 | 3 | 38068.28 | 5258884.96 | 5258884.96 |
| extraction_warm | 16 | 3 | 772.93 | 803.63 | 803.63 |
| extraction_warm | 4 | 3 | 1094.41 | 6620.02 | 6620.02 |
| extraction_warm | 48 | 3 | 858.36 | 903.14 | 903.14 |
| git_baseline_publication | finpay_git_demo | 3 | 3676.60 | 7900.32 | 7900.32 |
| git_to_patch | finpay_git_demo | 3 | 6229.37 | 10387.09 | 10387.09 |
| live_cuad_single_prompt | ollama_uncached | 3 | 151865.42 | 176825.50 | 176825.50 |
| local_drift | 10000 | 6 | 12238.30 | 23966.70 | 23966.70 |
| local_drift | 2500 | 6 | 1715.40 | 5603.68 | 5603.68 |
| local_drift | 500 | 60 | 560.32 | 1802.02 | 2578.19 |

| Per-module file cap | Phase | RDF triples | Median input MiB/s | Peak RSS MiB |
| ---: | --- | ---: | ---: | ---: |
| 4 | cold | 269,251 | 0.005 | 327.0 |
| 4 | incremental | 269,251 | 0.005 | 349.7 |
| 4 | warm | 269,251 | 0.290 | 78.8 |
| 16 | cold | 510,958 | 0.019 | 574.2 |
| 16 | incremental | 510,958 | 0.023 | 583.0 |
| 16 | warm | 510,958 | 0.871 | 86.0 |
| 48 | cold | 717,054 | 0.024 | 583.4 |
| 48 | incremental | 717,054 | 0.024 | 589.5 |
| 48 | warm | 717,054 | 1.061 | 91.3 |

Canonical RDF equality was True over 30 clean fixture extractions. Verdict hash equality was True over 30 decisions. The separately repeated live-provider probe had 3 successful replies and an identical-decision verdict of True.

The uncached single-prompt runs took a median 151.87 s and reached a maximum of 176.83 s. These include provider inference and local scorer overhead.

| Missing context | Detector | Coverage | F1 | Exact remediation |
| ---: | --- | ---: | ---: | ---: |
| 0% | original | 100.0% | 94.1% | 92.3% |
| 0% | improved | 100.0% | 94.1% | 92.3% |
| 10% | original | 69.2% | 94.1% | 46.2% |
| 10% | improved | 61.5% | 100.0% | 61.5% |
| 25% | original | 69.2% | 94.1% | 41.0% |
| 25% | improved | 61.5% | 100.0% | 61.5% |
| 50% | original | 69.2% | 94.1% | 41.0% |
| 50% | improved | 61.5% | 100.0% | 61.5% |
| 75% | original | 69.2% | 94.1% | 38.5% |
| 75% | improved | 61.5% | 100.0% | 61.5% |

## Research targets

| Target | Observed scope and decision |
| --- | --- |
| Deterministic coverage above 95% | 100.0% on scored declarations. Full manual coverage remains unverified. |
| Full three-module extraction below five minutes | Unmet at 1762.92 s. |
| Probabilistic accuracy above 80% and corroboration above 60% | Unverified for open-ended business facts. |
| At least 9/10 SPARQL questions | Unmet on strict synthetic projection, 5/10. |
| Drift report below 500 ms | Local median 560.32 ms at the 500-triple target. Separate Git-to-patch median 6,229.37 ms on the Git fixture. |
| Restart reduction above 90% | 100.0% on the authored workload. |
| Zero false positives and correct remediation | 0 false positives. Exact action agreement 100.0%. |
| Identical hashes over 30 repeated verdicts | Met on the fixed fixture. |

The next validation step is independent review of real business facts and bridge edges, plus reproduction on SEC source exports and real agent tasks. Reported rates are descriptive for the evaluated units. Repeated masks and inputs share scenario-level dependence.

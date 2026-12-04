# Final research evaluation

This report distinguishes real source extraction, live model use on publicly released expert annotations, authored synthetic evaluations, and mocked provider replay. Each result is scoped to the artifact and labels actually tested. The proposal's thresholds are experimental targets. [Context Project Proposal, §11](../Context_Project_Proposal_Final.pdf)

## Evaluation audit

| Area | Gap in the prior evaluator | Method in this evaluation |
| --- | --- | --- |
| OFBiz | An eight-declaration XML sample did not establish coverage across three modules. The earlier method inventory reused the extraction grammar. | Enumerate XML declarations independently with ElementTree and Java declarations with the JDK's parse-only compiler API. Match source path, type and name, plus declaration line for Java. Record files the reference parser cannot judge. |
| Semantic quality | Four authored relations in the system replay could only validate the scoring path. The prior live CUAD procedure selected by contract identifier. | Seed a random sample from eligible expert-labeled CUAD contracts. Record all provider outcomes, confirm source support and compare agreement with the deterministic selector. Provide a separate blinded sample and review protocol for open-ended business claims. |
| Extraction ablation | Prior drift ablations removed RDF layers downstream of extraction. | Compare four outputs on one task surface and keep the synthetic replay separate from the four live CUAD policies. |
| Graph | Historical Part 3 query scores used a mode that projected legacy candidates. | Run the predefined SPARQL questions on strict and legacy projection. Score exact rows, test named partition round-tripping, and report SHACL and assertion provenance separately. |
| Drift | Existing held-out cases lacked explicit service deletion, optional parameter, workflow dependency and comment cases. | Add four held-out cases alongside the original transit cases. Retain the old incomplete-context experiment as its own paired comparison. |
| Remediation | File notification and graph ablations previously measured action agreement, with no comparable work-preservation measure. | Compare all five treatments with the same authored event workload and an instrumented deterministic task fixture. Score work units, redo, restart, completed tasks and output checks. |
| Latency and determinism | Existing timing grouped operations with different execution costs, and repeated severity scores did not establish identical verdict or RDF hashes. | Separate local drift, Git-to-patch and provider measurements. Use isolated worker process RSS for extraction. Hash canonicalized RDF and normalized verdicts across fresh repeated measurements. |

## Experimental method and limitations

### Deterministic coverage

The primary inventory contains direct service declarations, physical and view entity declarations, and ordinary Java method declarations. Associated datamodel definitions are attributed by module filename. Java constructors and Groovy methods sit outside the independent method denominator. Native extraction still processes those files when the Groovy grammar is available, and the report records observed Groovy method declarations separately. This parser-diverse inventory does not satisfy the proposal's human manual-review requirement. Reference compiler diagnostics and unmatched declarations remain machine readable. A file with Java reference errors contributes neither gold nor predictions to the method score.

### Probabilistic quality and extraction policies

The live CUAD task selects a governing-law excerpt from a source window extending 150 characters on either side of the expert annotation. This gold-centered sampling tests selection and evidence attribution in a bounded window. It cannot estimate discovery from entire contracts, accuracy on business purpose, or open-ended generation reliability. The sampled contracts are distinct. A claim is correct if it is source supported and its normalized token F1 against the expert span is at least 0.70. Corroboration is exact agreement with the deterministic lexical selector. Brier score and confidence bins apply to emitted predictions. Missing decisions remain in the coverage and semantic accuracy denominator.

Four policies receive the same task candidates. The deterministic selector uses lexical cues. The probabilistic selector uses the configured provider. The ungated hybrid uses a model pick when available and otherwise uses the deterministic pick. The full tested hybrid requires source-evidence verification before using a model pick. The fully grounded enterprise semantic pipeline is evaluated separately by replay using its production corroboration stage. Replay latency measures local processing rather than network or model inference.

For independent open-ended claims, pass a JSON object with a `claims` array to `--claim-pool`. Each row needs `subject`, `predicate`, `object`, `source_sha256`, `confidence`, and source and evidence fields sufficient for review. The runner samples 50 unique claim/source identities and writes `claims_for_review.json` without confidence. Pass `--claim-review` with the sample SHA-256, reviewer attribution, `split: "held-out"`, and exactly 50 `judgments` keyed by ID with boolean `correct`, `source_supported` and `corroborated` fields. A review can be scored only against the exact blinded sample.

### Graph and drift protocol

The existing ten questions reuse the six API queries and four additions from Part 3. The twenty-edge review table is fixture-level evidence, with no independent review of real operational relationships. A new review can be supplied with `--bridge-ttl` and `--bridge-review`, using the Turtle SHA-256, reviewer attribution, held-out split, and at least 20 unique IRI triples with boolean labels. Public filing and contract concepts do not establish operational OFBiz dependencies.

The held-out RDF scenarios represent source-level changes. The Git-to-patch workload separately executes the incremental path against a committed synthetic project. Correct remediation requires exact action agreement. Deferred positives count as missed alerts. The task fixture uses five prior work units and verifies which outputs and context records were brought to the new revision. It measures controlled recomputation and preserved work, without making claims about real agent productivity. Restart reduction counts observed simulated restarts against restart-all and must be interpreted alongside correctness.

The partial-context experiment maintains canonical history while removing agent observations in random, targeted, and artifact-level patterns. Reuse the prior raw artifact explicitly or rerun it. The deterministic repeat test runs the workflow fixture from clean extraction directories and repeats the drift verdict at about 500 RDF triples. The scale sweep uses three real XML subset sizes and separate cold, warm, and comment-change incremental extraction runs. These workloads do not estimate cold JVM-level startup or real enterprise LLM end-to-end time.

## Reproduction

Run from the repository root with the pinned requirements and a JDK on PATH. The test run used local read-only public datasets and private outputs in scratch directories.

```powershell
$env:PYTHONPATH = 'src'
$env:OFBIZ_ROOT = 'C:\path\to\apache-ofbiz-24.09.07'
$env:OLLAMA_HOST = 'http://127.0.0.1:11435'
$env:OLLAMA_MODEL = 'qwen2.5-coder:7b'
$env:OLLAMA_TIMEOUT_SECONDS = '300'
$env:OLLAMA_MAX_OUTPUT_TOKENS = '420'
$env:LLM_MAX_ATTEMPTS = '1'
python scripts/evaluate_probabilistic_extraction.py --cuad C:\data\CUAD_v1.json --seed 20261204 --limit 50 --batch-size 5 --out .tools/cuad-live.json
python scripts/evaluate_live_reproducibility.py --cuad C:\data\CUAD_v1.json --repeats 3 --out .tools/live-repeats.json
python scripts/evaluate_incomplete_context.py --seed 1024 --output .tools/incomplete.json
python scripts/evaluate_final_research.py --out evaluation/final-research --ofbiz-root $env:OFBIZ_ROOT --cuad C:\data\CUAD_v1.json --cuad-count 20 --cuad-shacl-count 1 --cuad-live-results .tools/cuad-live.json --live-repro-results .tools/live-repeats.json --incomplete-results .tools/incomplete.json
python scripts/render_research_results.py evaluation/final-research/results.json docs/RESEARCH_RESULTS_AND_DISCUSSION.md
python -m pytest -q tests/test_final_research.py tests/test_system_evaluation.py tests/test_incomplete_context.py tests/test_part3_integration.py
```

For a smaller run, select experiments with `--only`. Use `--append-from` to join result bundles and retain metadata for each run. Use `--fresh-ofbiz-output` to score a separately measured fresh run after verifying the exact Turtle checksum and source root. The runner records actual dependency versions, source and fixture hashes, Git HEAD and dirty status, model identifier, seed, configurations, and hardware. Provider credentials are read by the existing adapter from the environment and are excluded from the report.

## Measurement notes

- The first fresh OFBiz run lacked the pinned Groovy parser. It wrote 7,561,728 structural triples, reported 204 parser failures, took 494.08 seconds, and reached a sampled Windows peak working set of 903,532,544 bytes. The pinned rerun wrote 8,503,614 structural triples with zero reported extraction errors and is the primary OFBiz result. The two runs had different runtimes and overlapping host workloads, so their wall times do not isolate the effect of the parser.
- CUAD projection and span agreement were scored on 20 contracts. Canonical SHACL ran on one of those contracts in the reported run. An independent review of real bridge edges and verified SEC filings were unavailable.
- The timing runs shared the host with other workloads. One 48-file-cap incremental measurement exceeded 5,200 seconds of wall time. It remains in the raw data and percentile calculation. The observed scale sweep cannot establish isolated-service tail latency or a monotonic scaling curve.
- The independent Java inventory used JDK 26.0.2.1. The pinned evaluation suite passed 22 tests, the native integration suite passed 29, and the final focused export and evaluator suite passed 12. These suites overlap. Initial runs exposed missing local dependencies and SQLite handle cleanup failures, both of which were addressed before the successful runs.

## Results and Discussion

See the [research-paper Results and Discussion](RESEARCH_RESULTS_AND_DISCUSSION.md) for measured outcomes and target assessment. Machine-readable artifacts are under [evaluation/final-research](../evaluation/final-research).

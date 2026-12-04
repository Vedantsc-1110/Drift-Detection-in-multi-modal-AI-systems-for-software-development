# System evaluation protocol

The Section 11 research runner extends this protocol with real-source inventory
scoring, separate live and replay semantic evaluations, the full baseline
comparison, thirty-run hash checks, and exportable tables and figures.
[Final research evaluation](../../docs/FINAL_RESEARCH_EVALUATION.md)

This protocol extends the historical Order benchmark. It uses the production
extractors, graph validator, Revision 2 drift detector, path traversal, severity
scorer, and remediation policy. The default run requires no network or model
credentials.

## Reproduce a run

Install the pinned dependencies in `requirements.txt`, including the spaCy
English model if you want NER coverage. Run all commands from the repository
root. Use a fresh output directory for each run.

```bash
python evaluate.py system --out outputs/evaluation/offline-system
```

To include the real OFBiz XML sample and the original CUAD contracts:

```bash
python evaluate.py system --out outputs/evaluation/source-backed-system \
  --ofbiz-root /path/to/apache-ofbiz-24.09.07 \
  --cuad-json /path/to/CUAD_v1.json \
  --cuad-count 25 --seed 20261201
```

The run fingerprints the source files, benchmark fixtures, labels, and
implementation. `--repeats` controls repetitions of the local workflow and
drift workloads. `--corpus-repeats` controls repetitions of the enterprise and
CUAD passes. `--bootstrap` controls the count of case-cluster resamples.
Changing the seed changes the CUAD sample and the confidence intervals.

To include real SEC records, ingest a fixed list of CIKs with a fixed cutoff date
through the existing SEC CLI. It requires a configured `SEC_USER_AGENT` and
successful access to SEC submissions and filing documents.

```bash
python scripts/extract_public_corpora.py edgar --as-of 2025-12-31 \
  --cache-dir /path/to/sec-cache --out /path/to/sec-results
python evaluate.py system --out outputs/evaluation/with-sec \
  --edgar-ttl /path/to/sec-results/edgar.ttl --edgar-gold /path/to/sec-gold.json
```

An optional SEC gold file contains `{"items":[["accession-number","1A"],...]}`.
Review accession and item boundaries against the actual primary filings before
running the evaluator. Record SEC URLs, release or access dates, and labeling
decisions with the curated gold file. The evaluator verifies that supplied RDF
contains filings with SEC archive URLs. It evaluates previously extracted RDF
and does not measure ingestion time for that artifact.

`--live-llm` permits the configured Groq or Ollama clients to run. The only
prompts in this command use the synthetic dependency fixture or supplied
enterprise documents. By default those documents are synthetic. Provider API
attempts and retries are timed independently of local semantic processing.
Repeat live runs may vary by provider, model version, and service conditions.

## Extraction metrics

| Metric | Formula and procedure | Ground truth and interpretation |
| --- | --- | --- |
| Deterministic extraction recall | Count gold facts found in canonical RDF and divide by distinct gold facts. Require typed identities, direction, values, and the specified OFBiz source file. | The workflow expectations were transcribed from the held-out DAG and YAML. The OFBiz sample specifies eight real XML declarations and verifies their existence independently of the production parser. These are selected-scope checks. |
| Probabilistic extraction precision | Divide correct unique judged predictions by all unique judged predictions. Report the fraction of predictions judged. Precision–recall curves vary the score threshold over the same claims for original and adjusted confidence. At any cutoff, recall divides selected correct predictions by all gold positives. | The closed direct-dependency inventory in `semantic_gold.json` is independent of the model response. The replay is a hand-authored deterministic test input. A live run uses the same labels and reports unmatched predictions as unjudged. The enterprise corpus lacks independent semantic judgments. |
| Cross-artifact linking accuracy | Divide correct binary pair decisions by reviewed pairs. The decision is positive only when the exact directed, typed triple is materialized. | `bridge_gold.json` covers the five proposal bridge predicates and explicit lexical distractors. The bridge source is a synthetic fixture with recorded witnesses. The result is accuracy on the reviewed pairs. |
| SHACL conformance | Run canonical PySHACL and report its boolean and violation count. Separately divide valid source assertions by total classified source assertions using the graph consistency validator. | `ontology/contract-shapes.ttl`, the ontology, and the assertion metadata contract. A conforming graph can still contain extraction omissions or incorrect claims. |
| Enterprise document readability | Divide documents with the expected canonical document label by the manifest document count. Also report NER counts, claims, model identities, and diagnostics. | The corpus manifest supplies IDs and titles, not semantic gold. This measures ingestion only. |
| CUAD annotation projection | Check original document text and distinct contract, QA ID, start, end, and text tuples. Report precision and recall for the annotated subset. | The original pinned Atticus Project CUAD v1 SQuAD data supplies spans. The extractor consumes these annotations, so the result tests conversion and attribution. It does not evaluate discovery of unseen clauses or score heuristic provisions. |
| SEC section recall | Count independently labeled accession and section pairs present in the filing graph, then divide by gold pairs. | The synthetic filing fixture and optional actual SEC RDF are reported separately. The fixture labels cover Items 1, 1A and 7. |

An empty denominator produces an unavailable metric. Wilson 95% intervals are
descriptive summaries for the selected item sets. They do not establish
representativeness. CUAD span observations within a contract are dependent and
carry no item-level confidence interval.

## Drift and policy outcomes

`drift_scenarios.json` supplies RDF changes, filenames, and optional intent
shapes. `drift_gold.json` contains independent judgments of which agents should
be affected, their exact Revision 2 categories, their path severity and required
action. The benchmark builds inputs without reading expected outcomes. The
history includes API signatures, service renames, added and removed
dependencies, requirement and compliance changes, invalidated assumptions,
conflicting requirements, simultaneous changes, irrelevant changes,
formatting-only changes, runtime changes, and a design violation.
The development example remains excluded by default. The held-out cases were
authored after the production detector and are reserved for evaluation. They
are synthetic scenarios, with single-author labels and no inter-rater study.

Every event is run with full agent checkpoints and with task-only partial
checkpoints. The gold outcome is held fixed across both conditions. Estimates
are computed on the same case, agent and snapshot condition for every method.

- Drift alert precision is TP / (TP + FP). Recall is TP / (TP + FN +
  abstained positives). F1 is the harmonic mean of those alert metrics.
- Operational FPR is FP / all gold negatives. Operational FNR counts missed
  alerts among all gold positives, including positive abstentions. Abstention
  counts and decision coverage are reported so negative abstentions cannot be
  read as confirmed true negatives.
- Classification accuracy is exact set match over the five drift categories,
  with indeterminate decisions scored as misses. Results include each agent
  separately.
- Severity category accuracy compares HIGH, MEDIUM or LOW with the independent
  labels on gold-affected agents. Score consistency checks identical numeric
  results across repeats for cases with a score. The six-factor score is a
  heuristic. No calibration experiment is performed.
- Remediation accuracy is exact action agreement for all agents, including
  unaffected agents.
- Evidence traceability divides findings with resolvable references by
  findings emitted on gold-affected agents. A claim about a triple needs a
  matching reified assertion in the cited immutable graph. Coordination
  findings must resolve the cited contradictory values. Intent findings must
  link to the target and design decision. Recall is reported separately so
  a detector cannot improve evidence coverage by omitting cases.

Confidence intervals for aggregated drift metrics use percentile bootstrap
resampling of whole cases, retaining their agents together. Confidence
intervals describe variability over these authored cases. The complete and
incomplete conditions use the same resampling seed and case order.

## Baselines and ablations

| Variant | Change from the shared experiment |
| --- | --- |
| Full context refresh | Flag and refresh every agent for each recorded file change. |
| Basic file-change detection | Flag only agents with a matching declared source path. |
| Snapshot only | Run the production comparator on declared roots with no dependency expansion. |
| Without semantic extraction | Remove semantic facts and their dependent bridge witnesses before checkpointing. |
| Without deterministic extraction | Remove deterministic topology and event facts before checkpointing. |
| Without confidence boosting | Threshold the original scores of the same claims instead of the adjusted scores. This is evaluated at the extraction stage. |
| Without bridge relationships | Keep semantic facts but remove the supplied cross-artifact edges. |
| Without agent snapshots | Substitute the shared prior graph for each agent's independently captured context. |
| Without impact traversal | Restrict comparisons to declared roots. This is the same intervention as the snapshot-only baseline. |
| Without severity scoring | Remove numeric scoring and pass a uniform MEDIUM path category to remediation for affected agents. |
| Without graduated remediation | Use uniform REFRESH for affected or indeterminate agents and CONTINUE for unaffected agents. |

The drift-stage extraction ablations remove authored layers at the RDF boundary.
They isolate the effect of missing context on drift rather than the accuracy of
a particular provider. The augmentation study uses thresholded semantic claims
only. Equal interventions share the same predictions. The shared prior graph
in the snapshot ablation supplies an optimistic substitute for a partial
checkpoint. An improvement in that condition measures the effect of giving the
method more prior facts.

## Timing and artifacts

The evaluator uses a monotonic clock and records raw observations, medians,
nearest-rank p95 values and sample counts. A matched Git workload extracts the
same committed change once cold and once with the previous file cache, checking
output equivalence. Quad-store loading and the fixed local SPARQL query are
timed separately. For drift, recorded stage timings include named graph
comparison, impact traversal, severity evaluation, and the entire assessment
call on a prepared version and agent checkpoints. A separate local FinPay Git
workload times publication, drift analysis and patch generation after a committed
Java API change. These stage timings are
nested in the assessment time. Setup, Git commit creation and remote calls
are tracked separately or excluded as described in the CSV.

The output includes `results.json`, `report.md`, extraction and drift metrics
CSV files, per-agent predictions, an ablation CSV with deltas from the full
pipeline, precision–recall points and a vector figure, and raw and summarized
latency CSV files with a log-scale vector chart. Results are marked measured
or unavailable. Scores that are heuristic estimates are identified in the
reported protocol.

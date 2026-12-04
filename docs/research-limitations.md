# Research limitations

- The implementation is a local prototype. It uses one writable Oxigraph
  store owner at a time. Local notifications and resume requests are recorded
  receipts. External agent control, authentication, and distributed delivery
  are outside the verified runtime.
- Static Java, Groovy, Airflow, FreeMarker, and workflow extraction covers
  constructs that appear explicitly in sources. Dynamic dispatch, reflection,
  runtime DAG construction, template computation, and remote reusable
  workflows can leave unresolved dependencies.
- The Git path reads committed files. Its offline document pass handles
  explicit EARS clauses and extractable text. OCR, arbitrary prose
  interpretation, and automatic recurring CUAD or EDGAR acquisition remain
  outside that pass. Source files and subject names can change identity when
  renamed.
- The enterprise corpus and held-out drift cases are synthetic. The case
  labels were authored independently of predictions and have no inter-rater
  agreement study. Exact extraction checks on a selected OFBiz sample and
  conversion of original CUAD annotations cannot establish corpus-wide
  recall or discovery of unseen legal clauses.
- Live semantic precision, real cross-artifact linking accuracy, calibrated
  confidence, and the effect on actual agent restarts require separate
  source-backed studies. Provider replay results describe the fixed
  experimental claims. Severity and adjusted confidence are heuristic scores.
- Incomplete checkpoints can lead to indeterminate outcomes. The benchmark
  reports abstentions and decision coverage together with alert metrics.
  The sample is too small to establish production accuracy.
- Latencies describe the recorded machine and workloads. Source ingestion,
  provider round trips, assessment, and end-to-end Git runs have different
  boundaries. No production throughput, latency, or restart-reduction
  guarantee is established.

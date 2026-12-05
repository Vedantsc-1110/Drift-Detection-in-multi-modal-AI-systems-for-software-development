# Probabilistic extraction and evidence scoring

## Configure providers

The shared router uses Groq first when `GROQ_API_KEY` is set and falls back to
Ollama when `OLLAMA_MODEL` is configured. Set the Ollama tag to the exact Qwen
model installed on the host, as listed by `ollama list`. The project provides
no default Ollama tag. Use an environment or secret manager to supply
`GROQ_API_KEY`.

```bash
export GROQ_MODEL=llama-3.3-70b-versatile
export OLLAMA_MODEL='<installed Qwen tag>'
export OLLAMA_HOST=http://localhost:11434
export GROQ_TIMEOUT_SECONDS=30
export OLLAMA_TIMEOUT_SECONDS=120
export LLM_MAX_ATTEMPTS=2
```

For local-only extraction, remove `GROQ_API_KEY` from the process environment
and start Ollama with the selected model available. Hosted extraction sends
the supplied prompt and source excerpts to Groq. The defaults above include
two attempts per provider, including the first request. Connection errors,
timeouts, HTTP 408 and 429, and HTTP 5xx use bounded backoff. Other HTTP errors
move directly to the fallback. API details are documented by
[Groq](https://console.groq.com/docs/api-reference) and
[Ollama](https://docs.ollama.com/api/chat).

Extractors use the validated router. Invalid envelopes, malformed JSON and
batches with only invalid claims can trigger fallback. A valid empty result
is authoritative. For a partly valid batch, valid claims and validation
diagnostics are retained. All providers unavailable yields an empty claim
list and diagnostics, while document, contract and filing processors can
still emit their deterministic annotations. Each assertion records the
provider and model reported by the responding API, or the requested model
when the response omits its model identifier.

## Run extraction

The existing semantic, document, CUAD and EDGAR interfaces accept a shared
router and deterministic RDF input. A directory can supply Stage 1 Turtle
for OFBiz, Java/Groovy, Airflow and GitHub Actions. OFBiz XML and JVM evidence
both reside in `ofbiz_structural.ttl`.

```python
from contextgraph.prob.code_semantic import extract_module_semantics
from contextgraph.prob.corroboration import load_evidence
from contextgraph.prob.router import Router

evidence = load_evidence("outputs/demo-part1")
result = extract_module_semantics("Order", evidence, Router.from_env())
print(result["errors"])
result["graph"].serialize("outputs/ofbiz_semantic.ttl", format="turtle")
```

Set `PYTHONPATH=src` when running Python from the repository root. The root
CLI continues to write a reviewable JSONL sidecar. It uses the same router,
validator and scoring policy. `--model` overrides the Ollama tag for one
invocation. `--evidence-dir` loads additional Stage 1 Turtle alongside the
legacy JSONL evidence. Explicit baseline and contract IRIs keep their
respective identities. Use supported source identifiers when referring to
known resources.

```bash
python prob.py propose --facts outputs/order-facts.jsonl \
  --source applications/order/servicedef/services_reservations.xml \
  --out outputs/prob/reservations-proposals.jsonl
python prob.py list --proposals outputs/prob/reservations-proposals.jsonl
python prob.py review --proposals outputs/prob/reservations-proposals.jsonl \
  --facts outputs/order-facts.jsonl --auto-reject
```

`--stub` runs the same sidecar path with a labeled fixture client. The review
commands preserve their original formats and keep accepted hypotheses in the
sidecar. Provider exhaustion leaves any existing proposal file untouched.

## Evidence and scoring policy

An exact RDF IRI or explicit `ctx:` identifier has precedence. Otherwise an
exact registered label, qualified class name, or exact identifier in the
default contract namespace must resolve uniquely. Matching is case-sensitive.
Relationship predicates retain their namespace and direction. Literal target
matching is limited to declared scalar fields. An unresolved literal that
mentions a service cannot stand in for that service's canonical URI.

| Status | Required evidence | Adjusted score |
| --- | --- | --- |
| Direct | The same directed assertion, or a documented dependency witness between the same canonical endpoints | `(original + 1) / 2` |
| Partial | An explicitly related predicate with the same canonical, directed pair | Original |
| None | No qualifying relationship witness | Original |
| Conflicting | An explicit OWL negative property assertion for the same pair and predicate | Original, with conflict recorded and projection withheld |

Dependency witnesses include explicit calls and service invocations, a typed
Java/Groovy call site linked to the caller and canonical service, and exact
non-static imports of a uniquely identified qualified class. A legacy XML
implementation URI can be joined to an AST method when both the qualified
class and the method resolve uniquely. Ambiguous overloads do not supply that
join. A reference under a related predicate can remain partial evidence.
Endpoint existence, name similarity, and a model's quoted text leave the
score unchanged. Missing facts alone do not signal a conflict.

The direct policy is an equal-weight ranking score across two signals, the
model score and one binary deterministic relationship check. Evidence count
cannot raise the score. Duplicate claims keep the first score and retain all
original model observations, including their scores and quoted evidence.
These values are uncalibrated. The proposal's 0.95+ target requires a held-out,
human-adjudicated evaluation. Report accuracy, direct match rate and score
calibration on that evaluation and keep fixture checks out of those metrics.

Each inference has a `ctx:ProbabilisticClaim` record in the existing contract
ontology with original and adjusted confidence, model identity, corroboration
status, canonical terms, and positive or conflicting evidence. Evidence
records name the deterministic graph, terms, and available file, line and
extractor information. Statement-level evidence takes precedence over
subject-level metadata, and the evidence record describes which scope was
available. Shared projected nodes keep one compatibility metadata stamp
when graphs are merged. The assertion records retain all per-claim scores
and provenance.

The CUAD and SEC corpus commands use source-backed extraction by default.
Enable optional relationship extraction with `--semantic`. The
[public corpus guide](https://github.com/Vedantsc-1110/Drift-Detection-in-multi-modal-AI-systems-for-software-development/blob/main/docs/public-corpora.md) documents source setup, output
validation and upstream smoke tests.

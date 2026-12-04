# Live probabilistic extraction

## Algorithm 2 implementation

The pipeline reads located source text, extracts named-entity hints, retrieves
relevant deterministic facts, and sends a structured request to the selected
model. Source text, titles, NER hints and RDF labels enter the request as JSON
data. The system message instructs the model to disregard commands inside those
strings. The response validator and RDF projection independently enforce that
boundary. [Project proposal](../Context_Project_Proposal_Final.pdf)

The previous implementation allowed partial schema failures, truncated SEC
model input before inference, and supplied CUAD annotated clauses in the
prompt. Some inferred OFBiz and SEC links were materialized from lexical
matches alone. The located extraction path sends raw contract text and
filing sections, validates each live response as a unit, and checks the
quoted evidence before projection. [Repository audit](REPOSITORY_AUDIT.md)

| Algorithm 2 stage | Implementation |
| --- | --- |
| Source ingestion | `prob.py modules` summarizes OFBiz structural Turtle. `scripts/extract_enterprise_documents.py` reads PDF and DOCX. `scripts/extract_public_corpora.py` reads original CUAD and SEC 10-Ks. |
| Located preprocessing | `prob/document_source.py::read_source`, `prob/chunker.py::located_batches`, `prob/ner.py::extract_entities`, and `prob/grounding.py::extract_spans` retain section, page when available, paragraph and half-open character offsets. |
| Deterministic context | `prob/corroboration.py::EvidenceIndex.grounding` provides scoped canonical identifiers and graph facts. `corroborate` checks exact direction and predicate, retains conflicts, and records the matching source observations. |
| Providers and response validation | `prob/router.py::Router`, `prob/groq_client.py::GroqClient`, `prob/client.py::OllamaClient`, and `prob/json_validator.py::validate_response` route requests, validate the entire live response, retry transient HTTP failures, and cache valid completions. |
| Source verification | `prob/grounding.py::located_evidence/classify_claim` resolve quotations inside sent spans and test predicate-specific evidence. `prob/documents.py::_support` adds document-specific mention and requirement checks. |
| RDF and graph integration | `prob/inference.py::claim_witnesses/write_claim_records` preserve the model ID, raw and adjusted confidence, extraction method, UTC timestamp, source SHA-256 and quotation coordinates. Existing contract graph names and the bridge generator accept these Turtle partitions. |

Verified edges require DIRECT support and an available canonical target when a
predicate references a deterministic resource. INDIRECT, SYNTHETIC and
UNRESOLVED claims remain inspectable as `ctx:ProbabilisticClaim` records with
`ctx:projectionStatus "candidate"`. DIRECT means that the configured source
checks accepted an explicit assertion. It remains probabilistic and can still
be semantically wrong. The verified RDF witness uses
`ctx:factType "probabilistic"`. A deterministic conflict withholds projection.
Only a DIRECT claim corroborated by an exact deterministic result can receive
the existing arithmetic confidence adjustment. Reported model confidence
remains available and is not calibrated by that adjustment.

PDF and DOCX coordinates refer to normalized extracted text, with one newline
between source paragraphs. PDF preserves page numbers. DOCX retains paragraph
and table cell locators. It has no fixed page numbers without a renderer. CUAD
uses offsets in the published contract text. SEC sections recovered separately
from HTML use section-local offsets. OFBiz offsets and SHA-256 describe the
generated deterministic summary. Deterministic evidence records can trace
corroborations back to their source-file locators and hashes.

## Provider configuration

Set `OLLAMA_MODEL` to an installed model. The proposal names `qwen3.5:4b`.
The Ollama host defaults to `http://localhost:11434` and accepts loopback
endpoints only. Groq retired the proposal's `llama-3.3-70b-versatile` for free
and developer accounts on August 16, 2026. The environment-configured
provider defaults to `openai/gpt-oss-120b`. Enterprise accounts that retain
access can set `GROQ_MODEL=llama-3.3-70b-versatile`. A Groq request requires
both `GROQ_API_KEY` in the environment and `--allow-external` on a CLI
invocation, or an explicit authorized provider configuration in Python.
Review the source **and grounding data** before authorizing external
processing. The new default uses Groq strict structured output. A custom model
uses JSON Object Mode unless `GROQ_STRICT_SCHEMA=1` is set. Local validation
checks both modes. Ollama receives the schema directly in its chat request.
The HTTP transport disables proxy use and redirects.
[Groq deprecation notice](https://console.groq.com/docs/deprecations) · [Groq structured output modes](https://console.groq.com/docs/structured-outputs) · [Ollama structured outputs](https://ollama.com/blog/structured-outputs)

Timeouts use `GROQ_TIMEOUT_SECONDS` and `OLLAMA_TIMEOUT_SECONDS`.
`LLM_MAX_ATTEMPTS` bounds transient retries. HTTP 429 retry windows up to
60 seconds are honored before retry; longer windows permit fallback without
prematurely retrying. `OLLAMA_MAX_OUTPUT_TOKENS`, `CONTEXTGRAPH_CHUNK_CHARS` and
`CONTEXTGRAPH_MAX_BATCHES` bound local completion size and request volume. A
request budget that leaves input unprocessed is reported explicitly.
Set `CONTEXTGRAPH_LLM_CACHE` to opt into a persistent SQLite cache in a
private directory. Cached responses may contain source excerpts. Secrets are
not part of cache records or diagnostic HTTP messages.

## Reproducing the checks

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
$env:OLLAMA_MODEL = 'qwen2.5-coder:7b'
$env:OLLAMA_HOST = 'http://127.0.0.1:11435'
$env:OLLAMA_TIMEOUT_SECONDS = '300'
$env:OLLAMA_MAX_OUTPUT_TOKENS = '420'
$env:LLM_MAX_ATTEMPTS = '1'
python prob.py modules --evidence-dir <deterministic-output-dir> --out <context-output-dir>
python scripts/extract_enterprise_documents.py --evidence-dir <deterministic-output-dir> --out <context-output-dir>
python scripts/extract_public_corpora.py cuad --source-json <CUAD_v1.json> --limit 1 --semantic --out <context-output-dir>
python scripts/extract_public_corpora.py edgar --cik 320193 --semantic --out <context-output-dir>
python scripts/validate_context_graph.py --data <context-output-dir> --pyshacl --bridges --report <validation.json> --normalized-dir <normalized-output-dir>
python scripts/evaluate_probabilistic_extraction.py --cuad <CUAD_v1.json> --limit 50 --batch-size 5 --out <evaluation.json>
```

Use `--evidence-store <existing-oxigraph-store>` in place of
`--evidence-dir` to query deterministic named graphs read-only. This route
keeps the full OFBiz structural graph on disk. Combine the deterministic and
semantic Turtle partitions in the validation input directory to generate
cross-artifact bridges. The existing `ContractStore.load_directory` maps
each canonical filename to its named graph.

## Live and mocked checks

The opt-in live Ollama transport test passed with a synthetic health-check
sentence. The Groq case was skipped because there was no configured
credential. The live tests in `tests/test_live_probabilistic_providers.py` are
separate from transport mocks and recorded extraction fixtures.
The final focused suite passed 75 tests with three live-gated skips in
127.80 seconds. The separate live run passed the Ollama test and skipped
Groq. The focused suite includes malformed-response rejection, authorization,
cache reuse, PDF and DOCX locators, SEC repeated-section offsets, Turtle
round-trip, SHACL, named-graph isolation and bridge provenance.

A live canonical CUAD extraction used a single public governing-law excerpt.
The returned `qwen2.5-coder:7b` claim had INDIRECT support and remained a
candidate. The resulting 187-triple graph passed SHACL and loaded into
`urn:cuad`. Parsing the published Turtle recovered all 187 triples and the
same SHACL verdict. This run checks the production request, grounding and RDF path.
The OFBiz, DOCX, PDF and SEC adapter regressions use controlled model output.

```powershell
$env:CONTEXTGRAPH_TEST_LIVE_OLLAMA = '1'
python -m pytest -q tests/test_live_probabilistic_providers.py
```

## Ground-truth evaluation

The evaluator verifies the pinned CUAD v1 hash and selects 50 distinct
contracts in sorted title order. It uses one independently annotated
Governing Law span per contract. Each task presents neutral sentence splits
from a window around the annotated passage. The annotation itself is held
back for scoring. This tests clause selection when the relevant neighborhood
is supplied. The result cannot establish whole-document retrieval or
accuracy across other claim types. The cases are all positives and provide
no estimate of false positives on contracts that lack the clause. The gold traces to the published
expert annotation, rather than outcomes written by the prototype. [CUAD paper and dataset](https://www.atticusprojectai.org/cuad)

The deterministic baseline selects a clause with a legal cue. The
probabilistic path selects one of the same excerpts using a live model. The
hybrid keeps a source-supported model selection and falls back to the baseline
for unsupported selections or abstentions. It does not get a second model
call. Accuracy uses all 50 gold cases, including abstentions as misses.
Correct predictions require source support and at least 0.70 token F1 against
the expert span. Corroboration is an exact agreement with the deterministic
selection. Unsupported-claim rate uses all emitted selections. The Brier
score and confidence bins use model-scored outputs only. These probabilities
are confidence estimates, not calibrated probabilities.

The first live protocol used a loose array of case selections. Six of seven
batches returned a valid envelope, but some case indices were invalid. It
emitted 20 scored claims with four gold matches. The final run uses a
per-batch schema that requires every case ID and restricts each selected
index to the presented excerpts or abstention. The pilot is kept separate
from the final measurements.

The local runs used Ollama 0.40.16 on Windows, an Intel Core i5-1235U CPU
and 15.7 GiB of RAM. The selected model was `qwen2.5-coder:7b` in Q4_K_M,
digest `dae161e27b0e90dd1856c8bb3209201fd6736d8eb66298e75ed87571486f4364`.
The client set temperature 0 and seed 42. CUAD was pinned to revision
`a3c393f5d103fd0c516374e4fdff676c8176dcb1` and archive SHA-256
`ed0b77d85bdf4014d7495800e8e4a70565b48ee6f8a2e5dca9cf8655dbf10eae`.

### Results

Ollama returned 50 selections across ten successful live requests, with no
abstentions or request diagnostics in the final run. Total evaluation time
was 1,613.219 seconds, including request waits and local scoring.

| Method | Correct out of 50 | Semantic accuracy | Exact deterministic agreement | Unsupported claims | Brier score |
| --- | ---: | ---: | ---: | ---: | ---: |
| Deterministic only | 44 | 88% | — | 0/50 | — |
| Probabilistic only | 47 | 94% | 43/50 (86%) | 1/50 (2%) | 0.0600 |
| Hybrid | 48 | 96% | 44/50 (88%) | 0/50 | 0.0408 |

The hybrid retained 49 live selections, with deterministic agreement on
43 of those (87.8%). It replaced the one unsupported selection with the
deterministic result. The 88% in the table includes that fallback. The
hybrid still made two errors among source-supported selections.

The model assigned 1.00 confidence to every selection. Its empirical
accuracy was 94%, six percentage points below the assigned confidence.
Among the 49 model selections retained by the hybrid, empirical accuracy
was 95.9% (47/49).
The hybrid Brier score excludes the deterministic fallback. The observed
probabilistic results exceed the proposal's 80% accuracy and 60%
corroboration targets on this bounded clause-selection task. Broader
probabilistic extraction accuracy remains unverified.

[Raw final evaluation](../../.prob-audit/cuad-evaluation-final.json) ·
[Final live log](../../.prob-audit/cuad-evaluation-final.log)

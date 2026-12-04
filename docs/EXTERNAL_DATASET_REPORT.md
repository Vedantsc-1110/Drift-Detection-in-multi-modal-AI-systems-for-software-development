# External dataset integration

The real dataset run uses original CUAD v1 contracts and the SEC submissions/archive transport. SEC retrieval requires a monitored contact identity in `SEC_USER_AGENT`. None was configured when this run started. The SEC manifest records 12 requested companies and zero retrieved documents. Real SEC integration remains unverified. The parser tests use explicitly labeled test doubles.

## Reproduction

Run from the repository root with the dependencies in `requirements.txt` and the spaCy English model installed.

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python scripts/extract_public_corpora.py cuad --source-json <original-CUAD_v1.json> --limit 25 --out <output>
$env:SEC_USER_AGENT = 'Your Project your-monitored-contact@example.org'
python scripts/extract_public_corpora.py edgar --as-of 2026-12-03 --cache-dir <cache> --out <output>
python scripts/validate_external_datasets.py --data <output> --store <new-store> --report <validation.json>
```

The SEC command defaults to Apple, Microsoft, Amazon, Alphabet, Meta, Tesla, NVIDIA, Intel, Exxon Mobil, Walmart, JPMorgan Chase and Johnson & Johnson. It selects an original 10-K on or before the specified date. `SECClient._get` limits requests to four per second per client, retries transient failures up to three times and honors Retry-After. Access denial stops the batch. Submissions cache expires after one day. Filing bodies are cached by accession and filename. Per-company results retain CIK, company name, accession, filing date, source URL, body SHA-256 and extracted item identifiers.

Add `--semantic` with `OLLAMA_MODEL` configured to request the grounded probabilistic pipeline. Use `CONTEXTGRAPH_MAX_BATCHES` to set a request budget and inspect the reported unprocessed remainder. `--evidence-store` reads existing deterministic Oxigraph named graphs without loading the full OFBiz graph into RDFLib. External Groq processing requires `--allow-external` and `GROQ_API_KEY`. The final real dataset counts below measure annotation, parser and NER output. They do not establish live LLM accuracy on 25 complete contracts or SEC filings.

## Implemented checks

`cuad_source.load_original` groups questions under their original contract document and checks every annotated answer against its character offset. `cuad.extract_contract` retains annotation category, QA identifier, contract identifier, party links, governing-law passage and clause spans. Obligation and indemnification patterns retain INDIRECT support. NER mentions retain their source offsets. Governing law preserves the annotated wording rather than interpreting a jurisdiction from a court venue.

`edgar.extract_sec_filing` combines structured company/submission metadata, visible HTML text, form-aware section recovery and selected inline XBRL facts. `edgar.split_sections` retains Item 1, 1A, 7, 8 and 9A when present. Item 9A preserves internal-controls text. Its section presence is distinct from the semantic interpretation of an individual control.

Both adapters attach source hashes to assertion witnesses. `extract_public_corpora._document_report` runs the canonical SHACL shapes per document. The publication checks contract-to-clause and filing-to-section links and serializes Turtle atomically. `ContractStore` routes canonical outputs to `urn:cuad` and `urn:edgar`. The bridge discovery path now accepts source-verified clause-to-entity and section-to-service assertions.

## Evidence and limits

An explicit source mention and an unambiguous canonical target are required for verified mappings. Shared labels and domain resemblance remain candidate relationships. An unrelated public company's risk disclosure supplies evidence of its disclosed business context. A conceptual resemblance to order management supplies no evidence that the company deploys OFBiz or invokes a particular OFBiz service.

The executable queries in `evaluation/external_dataset_queries.sparql` inspect legal clauses, legal-to-code-to-workflow paths and filing-to-code-to-workflow paths. Query rows require existing evidenced edges. Missing graphs and absent verified edges produce empty results. The validation report records those actual rows.

## Measured dataset results

The final real-source run processed **25 distinct contracts** and checked **617 annotated answer spans** against the source text. All 25 per-document SHACL checks conformed, with zero extraction errors and no reported warnings. The merged export contains **1,327,896 distinct triples**, including NER mentions and assertion metadata. Its SHA-256 is `fa31907e54dafc0dd20fcff68e48f18b92364e32eb321f2e2cfe6cc58426fe94`. The original CUAD archive is pinned by `cuad_source.SHA256`; the per-contract text hashes are in the manifest.

The real SEC command requested the default 12-company batch and stopped during identity validation. **Zero real SEC filings were fetched or processed.** Network reachability was not tested because a monitored identity was unavailable. No synthetic filings contribute to these real dataset counts. Item and XBRL parsing, retry and cache behavior are verified with controlled transports only.

The committed [dataset manifest](../evaluation/external-dataset-manifest.json) preserves each successfully processed contract and the SEC failure. Generated Turtle and full run logs remain in workspace scratch `../.external-dataset-final`, `../external-cuad-final.log`, and `../external-edgar.log`.

The dataset, bridge and grounding suite passed **26 tests** in 29.10 seconds. After the final manifest status change, the affected public dataset and bridge suite passed **17 tests** in 23.96 seconds. The final four dataset-specific regressions passed in 3.41 seconds. These are overlapping suites and their counts should be read separately.

```powershell
python -m pytest -q tests/test_external_dataset_validation.py tests/test_public_corpora.py tests/test_bridges.py tests/test_grounded_live_extraction.py
```

Native Oxigraph loading recovered exactly **1,327,896 triples in `urn:cuad`**. The legal clause query returned its requested 20-row sample. The legal/code/workflow, financial/code/workflow and combined four-family queries each returned zero rows. This input directory contained the real CUAD export only. **Zero verified cross-artifact links and zero candidate links** were discovered in that directory. These empty results cannot evaluate linking recall across missing code, workflow and SEC partitions. The committed manifest includes the actual query rows.

The final native-loading and SPARQL regression suite passed **5 tests in 8.29 seconds**. The initial validation attempt constructed redundant RDFLib graphs and was interrupted at approximately 2.5 GB working set. The validator now loads single-family exports through native Oxigraph. Multi-family bridge discovery still uses an RDFLib union and can require substantial memory.

## Before and after

Before this change, ingestion published no run manifest or per-document SHACL result. SEC section selection omitted Item 9A, and CUAD governing-law annotations were retained only as clauses. After the change, manifests retain document identities, diagnostics and export hashes, SHACL failures cause a nonzero exit, Item 9A has its own section, governing-law passages have an explicit contract property, and source hashes accompany assertion evidence. Clause and filing-section bridge witnesses are now recognized by the existing discovery module.

The remaining real-source requirements are retrieval and semantic processing of 10–20 SEC companies, live semantic extraction across the complete contract sample, and verified financial/legal/code/workflow links. A monitored SEC identity is required to progress the filing work. The live model experiment documented in `PROBABILISTIC_EXTRACTION_REPORT.md` covers a narrower public clause-selection task.

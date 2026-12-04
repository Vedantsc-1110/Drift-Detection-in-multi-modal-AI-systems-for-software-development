# OFBiz deterministic extraction performance

## Workload and measurement

The experimental targets are above 95% deterministic symbol coverage against a manual inventory and under five minutes for full deterministic extraction. The extraction benchmark ends after the three Turtle files and manifest are published. SHACL runs are measured separately. [Final proposal](../Context_Project_Proposal_Final.pdf) · [Repository audit](REPOSITORY_AUDIT.md)

- Apache OFBiz 24.09.07 official source release, archive SHA-256 `3a627be9e33974cf78b3551d3d49fe3aac3d794e3bcbae980cbc038dfc998f20`. The normal source selector scans Order, Accounting and Party, plus supported shared datamodel and root Gradle files.
- Windows 11 build 26300, x64, 12th Gen Intel Core i5-1235U, 12 logical processors, 16,849,293,312 bytes physical RAM visible to Windows (15.69 GiB). CPU-only execution. Source and scratch output were on the local OneDrive workspace volume.
- Python 3.14.8 with the repository pins, including RDFLib 7.6.0, PyOxigraph 0.5.11, PySHACL 0.40.1, tree-sitter 0.26.0 and dekobon-tree-sitter-groovy 0.6.0.
- One run per configuration. Cold means a fresh application output directory with no fact checkpoint or graph artifacts. The OS file cache was left intact. Peak RAM is the process peak working set from Windows `GetProcessMemoryInfo`; it excludes the OS cache and other processes. Stage timings use `time.perf_counter`. All extraction comparisons use a fixed observation time.

## Reproducing the baseline

Ran commit `82a9a1031eabe5f91c851bfddfb52dc6d7b718a1` from its unmodified Git archive on the full release. Source scanning, hashing, parsing and reference resolution completed. The RDFLib graph build then consumed gigabytes without producing Turtle. The pinned run was still building at 276.21 elapsed seconds with a 4.50 GB peak (decimal). It resumed after a long host suspension and was interrupted before serialization at a 6.98 GB peak. CPU usage was already 401.1 seconds at the final process check. The interrupted wall time includes the suspension and supplies no valid completion time. A separate preliminary run without the pinned Groovy grammar reached 303.38 seconds in the same stage with a 5.66 GB peak. That run is diagnostic evidence of memory pressure. The pinned baseline is the comparison for code and dataset scope.

| Full baseline stage | Observed duration or outcome |
| --- | --- |
| Source hashing | 0.164 s |
| Per-file parsing, including the old per-file provenance read | 4.829 s |
| Reference resolution | 0.117 s |
| RDF projection and in-memory graph insertion | Interrupted while building, 6.98 GB peak process working set |
| Turtle serialization and SHACL | Unreached in the full baseline |

The old path read bytes for the content scan, read them again for parser input and provenance hashing, then hashed the files again when building RDF. The RDFLib graph indexed every emitted triple and held the fact list at the same time. Turtle serialization requested one complete Python string. SHACL retained a set of all triples and allocated a second set to check mutation. The single-partition combined validator also copied the entire graph into a union.

## Optimized path

- `contract_pipeline.py::extract_source`, `provenance.py::ParseContext` and the parser modules hash and parse the same byte snapshot. XML keeps lxml line/XPath evidence and caches repeated XPath lookups within one document. JVM emitters reuse one tree-sitter parser per grammar and thread and read byte positions from AST nodes. Gradle follows the same path as Groovy. Reference resolution remains a global indexed pass over the current input set so a cached file's links can change when another source changes or disappears.
- `extraction_checkpoint.py` stores compressed per-file results in SQLite after successful parsing. SHA-256 is verified from the source bytes on every run. The context fingerprint includes the parser implementation, Python and pinned parser versions. Checkpoints commit every 32 results by default. A restart reuses committed records, parses the remaining files, and starts a fresh RDF export. Malformed inputs retain their diagnostics and are retried. The output directory has a single-writer lock.
- `serializer.py` writes Turtle in its N-Triples subset in bounded buffers, using the staged files for native ingestion and publication. Each partition loads into a separate named graph. Oxigraph merges duplicate quads and the manifest reports distinct triple counts. Repeated physical lines can appear in the exports, with the same RDF set semantics. Distinct source witnesses survive. Conflicting definitions on one stable ID appear in the manifest. An input ID mapping to two subjects aborts projection. The manifest publishes last and its file digests identify an interrupted or damaged output set. Existing immutable drift versions retain their storage model.
- `contract_validate.py::validate` keeps the canonical shapes and collects all violations. It avoids RDFLib triple-set copies and uses one populated source graph directly when possible. Multi-partition validation still uses a deduplicated union. For a large standalone Turtle partition, `validate_disk_file` uses PySHACL's native Oxigraph data backend. It converts plain strings in the in-memory shapes to their RDF 1.1 `xsd:string` representation to match Oxigraph. The real XML sample exposed this discrepancy through the `sh:in` constraint on `ctx:factType`. Tests compare both backends on valid and invalid assertion metadata.
- `--batch-size` caps statements per N-Triples write, `--bulk-chunk-size` caps input statements per native load, `--io-workers` caps simultaneous file reads, and `--checkpoint-every` sets the checkpoint frequency. Defaults are 16,000 statements per write, 500,000 per native load, one reader and 32 results per checkpoint. `--bulk-chunk-size 0` loads each partition in one pass with higher peak memory. Global facts, resolved references and native index caches still consume memory.

## Measured results

| Full release metric | Original cold | Optimized cold | Optimized cached | Optimized incremental |
| --- | ---: | ---: | ---: | ---: |
| Total elapsed | Interrupted | 383.834 s | 14.917 s | 560.976 s |
| Peak process working set | 6.98 GB observed | 1.021 GB | 0.318 GB | 1.146 GB |
| Inputs selected | 732 | 732 | 732 | 732 |
| Files handed to parsers | 732 | 732 | 0 | 1 |
| Reused source checkpoints | — | 0 | 732 | 731 |
| Input processing wall time | — | 26.210 s | 4.945 s | 42.411 s |
| Parser time | 4.829 s | 3.202 s | 0 s | 0.001 s |
| Resolution time | 0.117 s | 0.079 s | 0.161 s | 0.203 s |
| RDF generation | Combined with graph insertion | 73.793 s | 0 s | 218.708 s |
| Oxigraph ingestion and distinct counts | Unreached | 258.415 s | 0 s | 276.742 s |
| RDF serialization, fsync and output checksum | Unreached | 20.820 s | 0 s | 18.698 s |
| Structural graph distinct triples | Unavailable | 8,503,614 | 8,503,614 | 8,503,614 |

Cold and cached runs overlapped the independent SHACL profiler. Subsequent runs
also overlapped validation, so the reported wall times reflect contention on the
same host. The cold run took 6 minutes 24 seconds. It missed the five-minute
target, with native ingestion and distinct counting as the largest stage.
The streaming output occupies 1,685,701,846 bytes. The cached run hashed the
current inputs and verified those output files in 4.019 seconds before reuse.
Both Airflow and CI/CD graphs contained zero triples in this OFBiz-only input.
The structural manifest also reported conflicting definitions of
`createQuoteWorkEffort` in `applications/order/servicedef/services_quote.xml`.
The source witnesses remain available for each definition.
The baseline was interrupted, so there is no paired full-extraction speedup.

An additional cold run used a single native load per partition
(`--bulk-chunk-size 0`). It finished in **313.654 seconds** with a **6.037 GB**
peak. Native ingestion and distinct counting took 131.371 seconds, generation
took 150.980 seconds, and serialization took 16.245 seconds. All three exports
had identical SHA-256 digests to the bounded cold run. The structural file
digest was `fc5984bab8fa05fdfb3a408bbe22335c32ff181dc42455f92f6744745e57006a`.
The single load came closer to five minutes and consumed almost six times the
peak memory, so the default uses the measured 500,000-statement limit.

The one-file change reused 731 parser checkpoints. It still triggered global
reference resolution, RDF projection and ingestion, and took 9 minutes 21
seconds under concurrent full SHACL validation. Its mirror used a different
absolute repository URI. This measures incremental input processing and a new
export without a graph cache. Exact cross-root assertion identity was outside
this benchmark.

### Full-graph SHACL

All three checks used the published 8,503,614-triple structural export.

| SHACL execution | Load finished (CLI elapsed) | Validation time | CLI elapsed | Peak working set | Verdict |
| --- | ---: | ---: | ---: | ---: | --- |
| Production disk-backed, canonical shape layout | 101.953 s | At least 1,950.539 s | Stopped after 2,052.492 s or more | 1.444 GB | No verdict |
| Diagnostic in-memory Oxigraph, canonical shape layout | 72.276 s | At least 630.867 s | Stopped after 703.143 s or more | 3.457 GB | No verdict |
| Diagnostic in-memory Oxigraph, direct property targets | 82.919 s | 341.467 s | 436.847 s | 3.289 GB | Conforms, zero violations |

The stop times are lower bounds from the last process sample before
interruption. A short stack sample of the disk-backed run found
`OxigraphDataGraph.objects` in 17 of 19 collected top frames. The canonical
layout invokes the property constraints separately for each assertion.
Changing only the store backing still left that run in the validator after
more than 10 minutes of validation.

The completed diagnostic kept the canonical constraint predicates, values and
identifiers. In its private shape graph it assigned the 11 assertion property
shapes directly to `rdf:Statement`, the same class targeted by their parent.
This lets PySHACL evaluate each property across the target class in one call.
An invalid assertion and service fixture produced 13 identical violations in
both layouts. The production command keeps the canonical layout. The two
canonical-layout runs were stopped after the direct-property result, so full
conformance has been demonstrated with the diagnostic layout only.

The parser and reference-resolution comparison ran both revisions directly
against the full release before counting RDF. Their ordered JSON fact digests
were identical, `147605b6c18fdf8927ae349d7e4c642fe8157aba7b78db8196dd7f03557847f6`.
Both selected 732 files, processed 694, skipped 38 unsupported XML files and
reported zero file errors and 28 syntax-recovery warnings. The inventories
include 1,533 service declarations, 354 base-entity declarations, 136 views,
143 JVM types and 2,617 JVM methods or constructors. These are declaration
counts. Repeated definitions can map to one RDF resource.
The full Turtle contains 1,532 distinct service resources and 399,906
assertion records. The export contains 8,587,508 physical statement lines,
of which Oxigraph counted 8,503,614 as distinct triples.

| Source group | Processed | Unsupported | Syntax-recovery warnings |
| --- | ---: | ---: | ---: |
| Order | 309 | 10 | 8 |
| Accounting | 254 | 21 | 12 |
| Party | 126 | 7 | 7 |
| Shared or root files | 5 | 0 | 1 |

The skipped files are listed in the extraction manifest and include test data,
test definitions, and unsupported widget and service-related XML dialects.
The proposal's coverage target remains unverified pending an independent
manual inventory.

In a separate read-and-SHA-256 microbenchmark over all 732 files, the median of
three warm-cache sweeps was 0.650 s with one reader, 0.699 s with two readers,
and 0.484 s with four readers. Each sweep returned identical digests in the same
order. It ran alongside the cold extraction. The measurements describe the I/O
stage only. Full benchmark runs used one reader.

The final focused regression run passed **65 tests** in 109.71 seconds. It
covered all three graph
partitions, exact equality with the in-memory RDF projection, independent
witnesses for repeated definitions, parser restart, same-size and same-mtime
changes, deletion, regeneration after a damaged export, drift extraction
and historical agent snapshot reads. The run included seven SHACL tests,
including two cases for assertion fact-type validation.

A matched real-source XML sample used
`applications/order/servicedef/services_reservations.xml`,
`applications/accounting/servicedef/services_sample.xml`, and
`applications/party/servicedef/services_communication.xml`. The old
in-memory projection and the new Turtle parsed back to the same **1,405
triples**, including reified witness IDs. Comparing the two raw Windows Turtle
exports exposed two literal-value differences on one service description.
The legacy text writer inserted CRLF inside a multiline literal and its
reified object. The new binary export preserves the normalized LF value
emitted by the XML parser. Both XML sample exports conformed to the same
canonical shapes. The final disk-backed sample run loaded all 1,405 triples in
0.685 seconds and validated them in 1.409 seconds, with zero violations and a
61.48 MB process peak. Its local RDFLib, PyOxigraph and PySHACL versions matched
the repository pins.

| Matched real XML sample | Baseline | Optimized |
| --- | ---: | ---: |
| Complete extraction CLI wall time | 1.461 s | 2.015 s |
| Extraction process peak | 46.33 MB | 62.71 MB |
| RDF generation and insertion | 0.074 s combined | 0.035 s generation + 0.017 s insertion |
| Turtle serialization | 0.095 s | 0.056 s |
| PySHACL stage | 0.779 s | 0.757 s |
| Validation process peak | 54.76 MB | 54.12 MB |

The optimized sample column above measures the intermediate transactional
writer. The runs used locally installed dependencies common to the XML path.
Full release comparisons used the pinned environment. The sample timings are
single measurements on three small real files taken alongside the full trial.

The pinned final-writer sample added `TaxwareException.java` from Order and
`GetContactMechs.groovy` from Party to the same XML inputs. Both versions
emitted 40 facts and 2,128 distinct triples, and both exports passed the
in-memory PySHACL check. The original CLI took 2.779 seconds (47.80 MB peak)
and the streaming CLI took 5.120 seconds (132.70 MB peak), including 2.291
seconds for native insertion and counting on the optimized path.

On a separate synthetic insertion probe, 192,000 quads in 16,000-quad
batches took 8.287 s using transactional `Store.extend` and 10.071 s using
repeated `Store.bulk_extend`. These timings isolate insertion on the synthetic
workload.

On the real release, the intermediate writer with repeated
`Store.extend` transactions was interrupted after more than 1,130 seconds,
with a sampled peak of 2.36 GB and no published Turtle. That result led to
bounded lexical spooling and a single native load per partition.

The first full native-spool trial completed at 849.62 s with a 5.96 GB peak,
8,503,614 distinct structural triples and a 485,539,709-byte compact
Turtle file. It spent 316.42 s generating the intermediate spool, 93.31 s
loading it into Oxigraph and 422.75 s in the count, second Turtle formatting
pass and output checksum. The second formatting pass was then removed.

## Commands

From the repository root in PowerShell, using the pinned environment and an external source checkout:

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
$env:OFBIZ_ROOT = 'C:\path\to\apache-ofbiz-24.09.07'
$stamp = '2026-12-03T00:00:00Z'
python -m contextgraph.contract_pipeline --root $env:OFBIZ_ROOT --out .tools/ofbiz-performance --generated-at $stamp --io-workers 1 --batch-size 16000 --bulk-chunk-size 500000 --checkpoint-every 32
python -m contextgraph.contract_pipeline --root $env:OFBIZ_ROOT --out .tools/ofbiz-performance --generated-at $stamp --io-workers 1 --batch-size 16000 --bulk-chunk-size 500000 --checkpoint-every 32
python scripts/validate_context_graph.py --shacl-file .tools/ofbiz-performance/ofbiz_structural.ttl --report .tools/ofbiz-performance/shacl.json
```

The general partition validator remains available as
`python scripts/validate_context_graph.py --data <directory> --pyshacl --report <report.json>`.

The second extraction reuses the published exports only if the run stamp, source root, writer fingerprint, file hashes, skipped inputs and all output digests agree. Without a fixed timestamp, the parser checkpoint still works and projection emits a new observation time. For the incremental benchmark, copy the selected source tree into a separate directory with the same release basename. In that copy append an XML comment to `applications/order/servicedef/services_reservations.xml`. Copy only `.extraction-checkpoint.sqlite` into a clean incremental output directory and run the same extraction command with the copied tree and new destination.

The stage profiler and raw logs are in workspace scratch `../.ofbiz-perf`.
The original source is archived under `../.context-audit/source-revision/src`.
The profiler invokes the regular CLI and samples Windows process memory. The
extraction CLI also writes stage durations under `timings_seconds` in
`contract-manifest.json`.

```powershell
$archived = (Resolve-Path ../.context-audit/source-revision/src).Path
$deps = (Resolve-Path ../.context-audit/deps).Path
$env:PYTHONPATH = $archived + [IO.Path]::PathSeparator + $deps
python -u ../.ofbiz-perf/profile_run.py baseline $env:OFBIZ_ROOT ../.ofbiz-perf/baseline-full
$env:PYTHONPATH = (Resolve-Path src).Path + [IO.Path]::PathSeparator + $deps
python -u ../.ofbiz-perf/profile_run.py optimized $env:OFBIZ_ROOT ../.ofbiz-perf/release-output --bulk-chunk-size 500000
python -u ../.ofbiz-perf/profile_run.py optimized $env:OFBIZ_ROOT ../.ofbiz-perf/release-single-load --bulk-chunk-size 0
python -u ../.ofbiz-perf/profile_run.py validate ../.ofbiz-perf/release-output/ofbiz_structural.ttl ontology/contract-shapes.ttl --disk
python -u ../.ofbiz-perf/profile_shacl_memory.py validate ../.ofbiz-perf/release-output/ofbiz_structural.ttl ontology/contract-shapes.ttl --disk
python -u ../.ofbiz-perf/profile_shacl_property_targets.py validate ../.ofbiz-perf/release-output/ofbiz_structural.ttl ontology/contract-shapes.ttl --disk
python ../.ofbiz-perf/check_property_targets.py
```

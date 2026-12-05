# Canonical source graphs and assertion evidence

Revision 2 defines Oxigraph ground truth and isolated agent checkpoint
graphs. The seven source partitions below supply evidence to that lifecycle.
The contract layer retains the repository's `ctx:` vocabulary and existing
resource identifiers. Source partition loading does not promote triples into
`urn:ground_truth` or create agent checkpoints. The Part 3 bridge table
provides the five cross-source relationships used here.

| Oxigraph graph | Turtle file |
| --- | --- |
| `urn:ofbiz_structural` | `ofbiz_structural.ttl` |
| `urn:ofbiz_semantic` | `ofbiz_semantic.ttl` |
| `urn:document_semantic` | `document_semantic.ttl` |
| `urn:airflow` | `airflow.ttl` |
| `urn:cicd` | `cicd.ttl` |
| `urn:cuad` | `cuad.ttl` |
| `urn:edgar` | `edgar.ttl` |

`urn:bridges` is a derived projection. Files use plain Turtle. The store
assigns the graph name on ingestion. The same triple in two partitions
counts once in each partition.

## Compatibility and migration

The prototype OFBiz Turtle, JSONL ledger and extraction manifest remain
available in their original format. Legacy consumers can still query
the prototype store and vocabulary. To create a canonical structural
projection, use the JSONL ledger and matching manifest. The adapter reads
known legacy parameter and field IDs to recover owners, and retains
the original extraction time and recorded file digests. Unsupported
legacy vocabulary and evidence stay available in the original artifacts.
A legacy-only Turtle file can still be read by the prototype tools.
Independent evidence for historic `ctx:` artifacts is recovered by
running the corresponding native writer again on its inputs. The validator
reports missing witnesses when only subject stamps are available.
Current structural extraction emits `implementedBy` when a Java binding
resolves to one extracted method. Other stated bindings retain their exact
spelling in `implementationReference`. Unresolved relation targets retain
their names in `relatedEntityName`.

```bash
python scripts/validate_context_graph.py --data outputs \
  --legacy-facts outputs/order-facts.jsonl \
  --legacy-manifest outputs/order-manifest.json \
  --report validation.json --normalized-dir outputs/normalized
```

The migration destination is a separate directory. Older canonical files
with a structural partition already present are validated as supplied,
by omitting the legacy flags.

## Statement witnesses

An extracted payload triple stays in its source graph. Each evidence
occurrence also has a standard `rdf:Statement` record with `rdf:subject`,
`rdf:predicate`, and `rdf:object`. The record carries
`prov:wasGeneratedBy`, `prov:atTime`, `prov:hadPrimarySource`,
`ctx:sourceLocation`, `ctx:confidence`, and `ctx:factType`. Optional
locators include `ctx:atLine`, `ctx:sourceXPath`, `ctx:sourceColumn`,
`ctx:sourcePage`, `ctx:sourceSection`, and text character offsets. A
whole-source location reports the granularity of a document-wide fact.
Claims produced from model summaries retain that summary scope and
provider evidence. Verified document claims can carry one record for
each supporting text span. Claim ledgers continue to retain unresolved
model proposals.

Repeated writes of the same source witness deduplicate. Distinct locators
or source identities retain separate witnesses the same triple can cite.
Evidence identity excludes the observation time so a subsequent import
of the same source can retain its existing record. Store imports preserve
supplied RDF and validation diagnostics. A new run should use a clean
output directory or store so stale artifacts do not become part of that run.

Query exact assertion evidence in SPARQL with a source graph and a bound
subject, predicate and object. The API exposes statement witnesses through
`GET /assertions` with `subject`, optional `predicate` and optional `graph`.

```sparql
PREFIX ctx: <http://context.example.org/>
PREFIX prov: <http://www.w3.org/ns/prov#>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
SELECT ?record ?source ?location ?time
WHERE {
  GRAPH <urn:airflow> {
    ?s ctx:dependsOn ?o .
    ?record a ctx:ExtractionObservation ;
      rdf:subject ?s ;
      rdf:predicate ctx:dependsOn ;
      rdf:object ?o ;
      prov:hadPrimarySource ?source ;
      prov:atTime ?time ;
      ctx:sourceLocation ?location .
  }
}
```

## Bridges

The five contract relationships are Task `invokesService` Service,
Policy `constrains` Service, Contract `mentionsEntity` Entity,
Filing `referencesModule` Module and Document `relatedTo` Document.
Exact source assertions with valid witnesses may become verified
bridges. The enterprise document manifest emits source-backed
`relatedTo` links for explicit related document IDs. Direct document
`mentionsService` witnesses, reviewed document-to-code references and
unique local Actions paths within the same repository can connect
workflows, code or templates to the wider graph.

Use `--reviewed-bridges reviews.json` to import explicitly reviewed
relationships. Each row contains `subject`, `predicate` (local name),
`object`, `source` (UTF-8 text path relative to the review file), `line`
(one-based), `quote` (verbatim source text), and `reviewed_by`. Import
checks endpoint types and the exact quoted line. The reviewer decides
whether the evidence supports the relationship. Both the source and
review file are retained in provenance.

Lexical matches are written as reified `ctx:BridgeCandidate` records
with status `candidate`, a fixed heuristic score, and a matching rationale. They remain absent from
relationship queries over materialized triples. Filing candidates use
sections belonging to that filing. Verified bridges cite the exact source
witness with `prov:wasDerivedFrom`. The historic fixture experiment can
still exercise its original lexical projection via the explicit
`legacy_candidates=True` function option.

## Validate and report

```bash
python scripts/validate_context_graph.py --data outputs --bridges \
  --normalized-dir outputs/normalized --report validation.json --pyshacl
```

The report lists unique payload assertions, valid and invalid assertions,
assertions with missing or unusable evidence, multiple witnesses, bridge
candidates, and violations by graph, focus node and predicate. It reports
absent partitions with `present: false`. The detailed partition pass
checks statement shape, evidence and graph membership, and types across
the available partitions. `--pyshacl` additionally runs portable SHACL on
the union and generates relationship and datatype constraints from the
canonical ontology. The standalone static shapes remain available to
older consumers. Both passes leave the inputs untouched and report
violations. This command may exit with status 1 when validating older
extractions with subject-only evidence.

The checked-in [legacy migration report](https://github.com/Vedantsc-1110/Drift-Detection-in-multi-modal-AI-systems-for-software-development/blob/main/outputs/assertion-validation-report.json)
evaluates the OFBiz Order ledger. The [fixture report](https://github.com/Vedantsc-1110/Drift-Detection-in-multi-modal-AI-systems-for-software-development/blob/main/outputs/assertion-validation-fixtures.json)
exercises all seven source writers with repository fixtures and recorded model
responses. These runs measure graph conformance and evidence coverage.

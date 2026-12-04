# Enterprise document extraction corpus

**Synthetic research data.** Meridian Retail Group, its teams, participants,
APIs, controls and decisions are fictional. Any explicit OFBiz identifiers in
the original material refer to the historical source scope documented there.

[`manifest.yaml`](manifest.yaml) selects **34 unique documents across ten
categories**, with 24 DOCX files and 10 text PDFs. It indexes 20 existing
documents from the v1.0 corpus and 14 distinct additions. Each work appears
once in the manifest. The Markdown source copies in v1.0 do not contribute to
the document count.

| Category | Count |
| --- | ---: |
| Software requirement specifications | 5 |
| Technical design documents | 5 |
| Procurement policies | 2 |
| Meeting notes | 2 |
| Compliance guidelines | 2 |
| Architecture documents | 3 |
| API documentation | 2 |
| Project planning documents | 2 |
| Operational policies and procedures | 9 |
| Security requirements | 2 |

The new documents share the organization, systems and document identities
from the original corpus. For example, the order retry notes lead to gateway
design AR01, API reference API01 and release plan PL01. Access review notes
MN02 link the Party Directory requirements in SE01 to the CO02 attestation
process. New documents carry explicit related IDs, listed in the manifest and
body. API01 and AR01 include page breaks for multipage evidence tests.

`additions.yaml` holds the authored text of the new documents. Rebuild their
binary files and the combined manifest from the repository root.

```bash
python scripts/build_enterprise_document_corpus.py
```

The original v1.0 files, their labels, and their distribution copies remain
the inputs to the historical dataset validator.

## Extraction and support

Run the [manifest-based extractor](../../HowToRun.md#extract-the-enterprise-docxpdf-corpus).
It feeds located text and spaCy entity hints to the existing model router.
Every semantic assertion is stored as a `ctx:ProbabilisticClaim`. Records
include the document name and URI, source file URI, model and extractor,
confidence, support type, and verified quotations with page, section,
paragraph and table coordinates when available.

| Support | Verification rule |
| --- | --- |
| DIRECT | A verified quotation explicitly states the relationship or statement under a supported predicate rule, or explicitly mentions the entity in the document. |
| INDIRECT | Verified text supports the interpretation. For example, a quote can describe a directed delivery relationship that implies a dependency without stating it. |
| SYNTHETIC | A grounded claim is explicitly marked `[SYNTHETIC]` in its cited source span. The document-wide banner records corpus origin independently. |
| UNRESOLVED | Missing or unverifiable quotes, invalid span IDs, unsupported predicates, open references, insufficient evidence or deterministic conflicts. The record remains available for review. |

Verification matches exact quotation text after allowing whitespace changes,
such as PDF line wrapping. The stored evidence is the substring extracted
from the document. Model-suggested support labels are advisory. The document
rules evaluate the quoted evidence, and the existing deterministic
corroboration rules can adjust confidence for directly supported claims.
A DIRECT label indicates source support within the corpus. It does not
verify a fictional statement against real operations.

PDF page numbering is one-based. Section headings are inferred from visible
headings, and paragraph boundaries depend on readable PDF text layout.
Malformed files, missing text and per-page extraction failures produce
diagnostics. DOCX extraction traverses main-body paragraphs and tables and
reports their locations without inferring page numbers.

The offline corpus test reads all 34 real document files, runs spaCy, and
uses a mocked provider with one checked textual anchor per document. It
checks that each document yields at least one grounded RDF assertion and
that document text is distinct. These checks validate file handling,
evidence alignment and RDF integration. Live-provider quality and support
classification accuracy remain unmeasured.

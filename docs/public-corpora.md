# CUAD and SEC public corpus extraction

The commands in [HowToRun.md](../HowToRun.md#extract-cuad-contracts-and-sec-10-k-filings)
use the shared `ctx:` ontology. Each validates its graph and replaces its
Turtle file atomically after the requested record count is satisfied. On
an acquisition or extraction failure, the destination remains untouched.
The base extraction uses source annotations, parsers and spaCy. Add
`--semantic` to request additional model relationships through the existing
router. Use `--evidence-dir` to supply deterministic Turtle for canonical
entity links. Model failures are reported and source-backed facts are still
available. See the [provider setup](probabilistic-layer.md).

## CUAD

The upstream is The Atticus Project's
[CUAD v1 dataset on Hugging Face](https://huggingface.co/datasets/theatticusproject/cuad),
licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
The extractor uses the original
[`CUAD_v1/CUAD_v1.json`](https://huggingface.co/datasets/theatticusproject/cuad/blob/a3c393f5d103fd0c516374e4fdff676c8176dcb1/CUAD_v1/CUAD_v1.json)
at revision `a3c393f5d103fd0c516374e4fdff676c8176dcb1`. The expected
SHA-256 is `ed0b77d85bdf4014d7495800e8e4a70565b48ee6f8a2e5dca9cf8655dbf10eae`.
The file is about 40 MB. The verified download is cached under
`.cache/public-corpora/cuad` by default. `--source-json` accepts a separately
downloaded copy with the same checksum. The downloaded archive stays out of
version control.

The native format has a `version` and a `data` array. Each original title
identifies a contract. Its single paragraph has the full contract `context`
and 41 `qas` entries. Each question has an original ID of the form
`<title>__<category>`, an `is_impossible` flag and an `answers` array with
`text` and `answer_start` fields. The adapter verifies exact substring
alignment with the contract text. Queries with no answer produce no clause
assertion. The flat text view on the upstream dataset card and the
repository's adapted fixture JSON use different formats.

The Turtle graph contains the real contract text, original titles and
question IDs, clause spans and categories, annotated parties, and named
entity mentions. The 1.0 score on publisher annotations denotes exact span
recovery. It does not estimate legal validity. Supplemental obligations,
termination, liability and indemnification spans are keyword- and
sentence-boundary candidates with a fixed 0.65 heuristic score. Named
entity types use a fixed 0.70 heuristic score. Neither score is calibrated,
and these rules cover a subset of possible wording. Renewal and
governing-law spans use the publisher's annotations.

## SEC EDGAR

The public [SEC Submissions API](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)
provides the company and filing metadata. Primary documents are downloaded
from SEC Archives using accession-specific URLs. This requires HTTPS access
to `data.sec.gov` and `www.sec.gov` and a `SEC_USER_AGENT` containing the
requesting project or organization and a monitored contact email. The CLI
uses one sequential client paced at up to four requests per second. Run
with a single client per shared network when using the defaults to stay
within the aggregate [SEC fair-access limit](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data).

The client retries temporary network and server failures and honors SEC
`Retry-After` on rate limits. Persistent rate limits, access denials, or a
requested wait over one minute stop that run. Company submissions are cached for 24 hours.
Accession-specific primary documents are reused from
`.cache/public-corpora/sec`. Supply `--cache-dir` to use another location.
Missing filings and source errors are reported by CIK.

The extractor records company name, CIK, submission tickers and industry
where available, accession, form, filing date, report period and SEC links.
It extracts Item 1 Business, Item 1A Risk Factors, Item 7 Management's
Discussion and Analysis, and Item 8 financial statements from the primary
document. EdgarTools can recover alternate HTML section headings using
the cached bytes. Item 1A risk blocks are paragraph-level excerpts.
Missing substantive items are reported. A filing requires at least one
substantive item for inclusion. Named entity locations are relative to the
extracted section text. Financial records preserve selected inline
US-GAAP facts with reported context, periods, units, scale, sign and
lexical values. They are not normalized financial statements.

## Verification

Run the offline fixture tests without SEC contact details or model
credentials.

```bash
python -m pytest -q tests/test_cuad.py tests/test_edgar.py tests/test_public_corpora.py
```

Opt in to the upstream tests separately. Optionally set `CUAD_SOURCE_JSON`
to reuse the verified publisher file, or `PUBLIC_SOURCE_CACHE` to reuse
downloaded source data. The SEC test skips if `SEC_USER_AGENT` is unset.

```bash
RUN_PUBLIC_SOURCE_TESTS=1 python -m pytest -q -rs tests/external/test_public_sources_live.py
```

The repository run extracted 25 contracts from the checksum-verified
publisher file. SEC access was not tested live in that run because the
SEC contact identity was unavailable. The SEC offline cases use mocked HTTP
responses and exercise transport, caching, section processing and RDF
publication.

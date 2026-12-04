# Datasets and research fixtures

The [34-document enterprise extraction corpus](enterprise-documents/README.md)
combines the 20 historical DOCX documents with 14 distinct additions. It is the
manifest-driven input for the current DOCX/PDF extraction pipeline. The
sections below describe the original v1.0 dataset and its historical
ground truth and source-validation scope.

## Setup

- Apache OFBiz 24.09.07 is an external source checkout. Set `OFBIZ_ROOT`
  and follow [OFBiz extraction](../HowToRun.md#5-extract-ofbiz-2409).
- The synthetic [enterprise corpus](enterprise-documents/README.md) contains
  34 manifest-listed DOCX and PDF documents. Use the supplied manifest to
  preserve stable source identifiers.
- CUAD v1 is pinned to the original Atticus Project archive. SEC EDGAR
  input consists of public filings with accession and source URLs. Follow
  the [public corpora guide](../docs/public-corpora.md).
- Airflow, GitHub Actions, FinPay, held-out drift, and sample filing inputs
  are fixtures. Their measured results are reported separately from real
  upstream data. See the [evaluation protocol](../evaluation/system/README.md).

## 1. What the historical dataset contains

Two parts are referenced: (a) Apache OFBiz 24.09.07 (external, read-only source;
**not bundled in this checkout**), and (b) 20 synthetic enterprise documents about a
fictional company, Meridian Retail Group, plus controlled ground truth.

## 2. Why Apache OFBiz is used

OFBiz is a large, real enterprise system with services, entities, relations,
and business rules in machine-readable XML. It gives us honest, verifiable
structure: what exists, how components relate, and where each fact came from.

## 3. Why synthetic documents are included

OFBiz structure alone does not state business meaning (why a service matters,
who approves, what policy constrains it). The synthetic documents provide
controlled business semantics plus ground truth, so we can later test whether
a probabilistic/LLM extractor recovers meaning without hallucinating.

## 4. What the 20 documents represent

5 Requirements (R01–R05: order-to-cash, creation/validation, fulfillment,
payment/status, customer/party), 5 Designs (D01–D05, one per requirement
area), 5 Policies (P01–P05: approval, payment authorization, cancellation,
data access, inventory control), 5 SOPs/Decisions (S01–S04 procedures plus
S05 architecture decision record). Each is DOCX (primary) plus MD (source).

## 5. How documents relate to OFBiz

Documents cite real OFBiz identifiers marked [OFBiz-existing] (verified in the
extraction: storeOrder, sendOrderConfirmation, changeOrderStatus,
createPaymentFromPreference, OrderHeader, OrderItem, …). Concepts outside the
current order plus order-entitymodel.xml scope (e.g.
issueImmediatelyFulfilledOrder in applications/product) are marked
[OFBiz-reference-out-of-scope] and treated as UNRESOLVED. Pure business
inventions (thresholds, timers, roles) are marked [SYNTHETIC].

## 6. What ground truth means

`synthetic-enterprise/ground_truth/fact-mappings.yaml` lists 72 semantic facts.
Each fact states its support: DIRECT (OFBiz proves it), INDIRECT (business
reading anchored on real artifacts), SYNTHETIC (fictional, no OFBiz source),
or UNRESOLVED (references outside scope). Business interpretations are never
presented as DIRECT.

## 7. What negative cases mean

`synthetic-enterprise/ground_truth/negative_cases.yaml` lists 18 claims that are false or
unsupported (nonexistent services/entities, wrong keys, fabricated rules).
Each states why it is unsupported and the expected verdict (UNSUPPORTED,
NOT_FOUND, or PARTIALLY_SUPPORTED). They measure hallucination resistance.

## 8. How the dataset will be used

Stage 1 (done): deterministic extraction and evaluation of OFBiz structure.
Stage 2 (planned dataset evaluation; fixture processors now exist): probabilistic extraction over the 20 documents, scored against
ground truth (supported vs hallucinated), without modifying OFBiz or the
deterministic baseline.

## 9. What is real vs synthetic

Real: Apache OFBiz 24.09.07 source and everything deterministically extracted
from it. Synthetic: Meridian Retail Group, all 20 documents, all thresholds,
roles, timers, codes, and business interpretations. Labels in every document
keep the two apart.

## 10. Current limitations

Order plus order-entitymodel.xml scope only (467 services, 112 base entities,
55 views, 567 relations, 111 ECAs); product/party masters unresolved by
design; Java/Groovy bodies unparsed in the historical baseline (a separate contract AST path now exists); live business meaning not yet evaluated;
synthetic docs are controlled, not a substitute for real enterprise text.

## Validation

Run `python scripts/validate_dataset.py` with the pinned OFBiz tree exposed at
the legacy dataset path to check original references. The manifest-driven
34-document extraction and current scored datasets are assessed by
`python evaluate.py system`. See the final report for the measured scope.

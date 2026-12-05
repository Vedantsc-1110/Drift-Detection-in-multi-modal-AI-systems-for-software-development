# Agent context drift and remediation

Revision 2 uses the existing `ctx:` ontology and Oxigraph store. The
[Word proposal](../Context_Drift_Detection_Complete_Proposal.docx) defines
the five drift types, four path severity categories, and six remediation
levels. Its SPARQL directions take precedence over the reversed impact
arrows in the schema narrative. Turtle seeds can use `cdr:` as an alias
for `http://context.example.org/`. The historical Part 4 functions and
fixture scores remain available through `drift_pipeline.run`.

## Store and registries

| Named graph | Contents |
| --- | --- |
| `urn:ground_truth` | Latest published project state and specification history |
| `urn:truth-version:<version>` | Immutable copy of that ground-truth version |
| `urn:spec_registry` | Versioned specifications and their requirements |
| `urn:context_registry` | Projects, agent profiles, version pointers and checkpoint metadata |
| `urn:context_ontology`, `urn:context_shapes` | Shared OWL schema and registry shapes |
| `urn:agent:<agent-id>:checkpoint_<n>` | Immutable observed RDF for one agent |

The twelve Revision 2 types are declared in the shared OWL ontology.
Projects, specifications, requirements, tasks and agents have stable
IRIs. The registry checks EARS clause structure when publishing
requirements. The supported forms are ubiquitous, event-driven,
state-driven, unwanted, optional, and complex. The supplied validation
status records the author's review decision. It complements the
structural checks in [agent-shapes.ttl](../ontology/agent-shapes.ttl).

A specification has a versioned URI and one or more requirements with
stable identifiers across versions. Publishing the next version writes
`supersedes` edges, preserves history, and advances the immutable
ground-truth version in one Oxigraph update. The source document is
recorded with `prov:hadPrimarySource`. Supply canonical code or service
IRIs as `implemented_by` and exact source assertion IRIs as `evidence`.
These references make a requirement queryable alongside the extraction
provenance in [the assertion guide](contract-graph.md).

The agent profile records identity, name, role, assigned task and
specifications, and relevant entities, services, documents, dependencies
and assumptions. Its active checkpoint reports version, capture time,
completeness, the frozen scope declaration, observed resources and
coverage gaps. An agent can submit its own observed Turtle with the
known truth version. The registry compares available subject/predicate
cardinalities with that version and reports missing facts even when
each resource has some captured data. A default checkpoint copies the
scoped facts and assertion witnesses from the selected version.

Oxigraph commits each publication or checkpoint with its metadata.
SQLite appends registry events, assessments and remediation
acknowledgments. These use separate storage transactions. The event
log is an audit record of completed actions and does not control
the current graph pointers.

## Comparison and impact

The detector runs scoped SPARQL MINUS queries in both directions over
the actual named graphs. It uses the frozen checkpoint scope and the
current task declaration to close over dependencies in both versions.
A newly reachable dependency can contribute new context even if the
target already existed elsewhere in the prior graph. Removals,
additions, unambiguous single-value modifications, relationship and
constraint changes, specification revisions, invalidated assumptions
and newly relevant dependencies appear separately in the report.
Datatypes and language tags are retained in structured RDF terms.
Anonymous values are matched by their rooted RDF descriptions.

Coverage matters to the result. Facts missing from an incomplete
checkpoint can be listed as uncertain. An agent with incomplete
coverage and no confirmed drift receives an indeterminate assessment.
For a partial checkpoint, the detector can recover comparison facts from
its pinned version along typed paths rooted in observed work. Deferred
decisions have `decision_status: "deferred"` and carry no patch. An
assessment can include severity bounds when impact or factors remain uncertain.
[Incomplete-context evaluation](https://github.com/Vedantsc-1110/Drift-Detection-in-multi-modal-AI-systems-for-software-development/blob/main/docs/INCOMPLETE_CONTEXT_EVALUATION.md)
An unaffected verdict requires sufficient coverage. Each affected
verdict includes the dependency path, RDF terms and available
statement evidence. A direct or same-resource impact is HIGH, two or
more dependency hops are MEDIUM, and an optional-only path is LOW.
No path from a complete context is NONE. Structural links such as
task to requirement establish scope without adding a dependency hop.

| Drift category | Revision 2 definition |
| --- | --- |
| Code Drift | Agent A commits changes; Agent B still works against the old code. |
| Spec Drift | A human updates requirements mid-run and running agents are not informed. |
| Environment Drift | The runtime or toolchain changes while agents are working. |
| Coordination Drift | Two agents hold conflicting assumptions about the same thing. |
| Intent Drift | An agent's code violates a recorded design decision. |

Code comparison uses graph facts, optional GitPython commit inspection
and exact source-path mapping, and optional ripgrep checks in supplied
workspaces. Spec drift follows the `supersedes` lineage and distinguishes
additions from changes to existing obligations. Environment drift follows
explicit environment references. For coordination, scope canonical
assumptions to the project via `ctx:canonicalAssumption`. The detector
compares separate agents on the same `ctx:about` resource and optional
`ctx:assumptionKey`. A unique canonical value identifies the stale side.
Intent drift requires a supplied proposed agent graph, a changed code
resource linked to a recorded design decision, and an actual PySHACL
violation from the supplied design shapes.

## Severity and remediation

The Word proposal specifies path severity categories and gives no
numeric factor weights. The numeric score therefore uses this repo's
[CONTRACT.md](../CONTRACT.md) six-factor weights, independently of the
Revision 2 path category.

| Factor | Weight |
| --- | ---: |
| Criticality | 0.15 |
| Contract/API breakage | 0.35 |
| Directness | 0.20 |
| Invalidated assumption | 0.10 |
| Constraint impact | 0.10 |
| Conflicting evidence | 0.10 |

Each score reports symbolic inputs, factor values, weights,
contributions, evidence and whether inputs came from the caller,
graph evidence or heuristics. It is an uncalibrated ranking score.
Remediation uses the Revision 2 decision table. RESTART requires
explicit last-resort conflict evidence and a declaration that targeted
remediation is impossible. Unspecified cases use the lightest review or
planning action consistent with available evidence.

A patch contains exact typed RDF changes, affected assumptions, evidence,
the originating checkpoint and the target context version. Acknowledgment
rejects stale patches, updates superseded assigned specs or uniquely
canonical assumptions as appropriate, and creates a new checkpoint.
Rollback or restart requires explicit confirmation that the external
operation is finished. The local engine and UI leave agent processes
and worktrees under the caller's control.

## Run the FinPay fixture

The seed files below are authored test data. The example demonstrates
the direct checkout dependency, the indirect orders dependency, and the
unaffected catalog agent.

```bash
context_store=$(mktemp -d)/quads
fixtures=tests/fixtures/agent_context

python scripts/agent_context.py --store "$context_store" project finpay FinPay
python scripts/agent_context.py --store "$context_store" publish v1 "$fixtures/finpay-v1.ttl"
for agent in checkout orders catalog; do
  python scripts/agent_context.py --store "$context_store" agent "$fixtures/$agent.json"
  python scripts/agent_context.py --store "$context_store" checkpoint "$agent"
done
python scripts/agent_context.py --store "$context_store" publish v2 "$fixtures/finpay-v2.ttl"
python scripts/agent_context.py --store "$context_store" assess --out /tmp/finpay-drift.json
python scripts/agent_context.py --store "$context_store" snapshot urn:agent:checkout:checkpoint_1
```

`publish --sources DIR` merges explicitly selected extracted source
partitions into the authored truth. Use `specification FILE.json` for
a spec record with `spec_id`, `project`, `source_document`,
`version_id` and `requirements`. Each requirement has `id`, `text`,
`category` and optional `implemented_by`, `dependencies` and
`evidence` arrays. Optional spec fields include `component`, `entities`,
`dependencies`, `assumptions`, `constraints` and `validation_status`.
Retrieve a version with `spec SPEC_ID --version N` or the latest version
by omitting the version flag.

`assess --git-root PATH --since SHA` includes commit evidence.
`--workspace ID=PATH` enables stale-symbol scanning.
`--shapes rules.ttl --proposed ID=proposed.ttl` enables intent
checks. `acknowledge PATCH.json` accepts a patch from an assessment.
Use a single process to own a persistent Oxigraph directory. Close the
CLI process before serving the same directory.

```bash
python serve_contract_api.py --context-store "$context_store"
```

Open `/context/dashboard` for the current checkpoint, coverage, verdict
and recent events. `/context/agents`, `/context/events` and the per-agent
snapshot routes expose stored evidence. `/context/specifications/{spec_id}`
retrieves the specification and requirement RDF. `POST /context/assess` evaluates
the current truth and checkpoints and appends an event. With configured
design shapes it can also accept proposed Turtle by agent ID. Assessments
are triggered explicitly. The dashboard polls completed events.

The offline tests exercise independent agents and checkpoints, all
five drift types, Git source matching, and SHACL. The proposal's
end-to-end latency, precision and restart-reduction targets still
require independent scenario evaluation including extraction and
delivery.

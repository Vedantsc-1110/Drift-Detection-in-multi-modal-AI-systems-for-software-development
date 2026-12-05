# Git-to-remediation orchestration

The orchestrator uses the [Revision 2 checkpoint runtime](agent-context-drift.md)
and the deterministic `ctx:` extractors. It reads blobs from the requested Git
commit. Supported sources are the existing OFBiz, Java, Groovy, Airflow,
workflow, Gradle and FreeMarker formats. Supported code files also have a
file-level CodeModule and a Git blob version. A generic Python file therefore
has a version even when it contains no statically identifiable Airflow DAG.
The pipeline does not execute source or workflow files.

## Triggers and state

Run `scripts/orchestrate_drift.py` with the same `--repo`, `--store`,
`--state` and, where used, `--seed` for each invocation. The seed is a
tracked repository-relative Turtle path. The first manual invocation
publishes the Git tree selected by `run --revision`, which defaults to HEAD.
Later runs process the first-parent backlog through the requested commit,
including adds, modifications, deletions and Git-detected renames. A
previously completed or irrelevant commit is deduplicated. A rewritten
branch requires a separate orchestration state and store.

- `run` is the explicit or CI trigger. It can accept `--labels` for
  caller-supplied severity and work-conflict inputs.
- `install-hook` creates a POSIX post-commit hook and refuses to overwrite
  an existing hook. It runs synchronously and prints a short commit result.
  Use the monitor instead if commits should return without waiting.
- `monitor --interval 3` polls Git and releases Oxigraph between runs so
  another local command can acknowledge patches. `--watch-files` also
  records uncommitted status changes. Uncommitted content stays outside
  published versions.
- `manifest [REVISION]` retrieves commit status, source file hashes, parent,
  immutable artifact locations and the persisted assessment.

Oxigraph allows one owner of its persistent directory at a time. A
concurrent command can retry after a busy store. In-process writers share
the store's publication lock. The SQLite journal also serializes staging
and reserves one version per commit. To inspect the local dashboard, use
the existing server with the same store after releasing the other owner.

## Publication and recovery

The extractor caches parse facts and unresolved references by Git blob
and repository-relative path. After processing changed files, it resolves
relationships across all retained inputs. Unchanged source facts retain
their witnesses and extraction times. Deleted sources leave the cache
and their facts disappear unless independently supported elsewhere.

The staged graph must pass partition checks and PySHACL before publication.
The optional global `--shapes FILE.ttl` checks the composed candidate truth.
The separate `run --intent-shapes RULES.ttl --proposed AGENT=GRAPH.ttl` checks
proposed agent work for Intent Drift. Existing specification registry
records remain part of published ground truth.

The journal records parent RDF graph, creation time, version ID, commit,
file SHA-256 values and checksums for immutable Turtle and extraction cache
objects. A file is written and synchronized before its journal entry takes
effect. A single Oxigraph transaction publishes the new named graph and
advances the truth pointer. The RDF version records its parent and digest.

An invalid current candidate reports a failure and leaves the previous
valid version current. When a valid descendant is requested, invalid
ancestors can be recorded as rejected while retaining the last valid cache.
Restarting a command recovers a prepared or published row by verifying the
artifact checksums and its RDF parent or published digest. A delivery failure
retries from the saved assessment with the same patch identifiers. A
divergent parent is reported as a conflict. Journal files and content
artifacts are retained for inspection.

## Decisions, patches and delivery

Revision 2 orders **CONTINUE**, **REFRESH**, **RE-BRIEF**, **RE-PLAN**,
**ROLLBACK** and **RESTART** from lightest to heaviest. RESTART is the sixth
level and requires multiple conflicting drifts with no targeted fix.
Rollback and restart remain dry-run recommendations. The orchestrator
performs no Git reset, rollback or filesystem cleanup on an agent's behalf.

Assessments and JSON patches are stored in the journal and audit log.
Each patch has a stable ID, originating checkpoint, previous and new
RDF context versions, fact and dependency changes, invalidated
assumptions, impact evidence and next step. Severity uses the existing
six-factor heuristic and Revision 2's path-based policy.

The default notification adapter queues notices, patches and resume
requests in the local append-only SQLite event log. The Python
`Notifier` protocol supports other adapters. Use the supplied operation
ID to deduplicate retries. An adapter may receive a retry if a process
stops after delivery and before the receipt is persisted. The local
adapter does not operate an external AI agent.

Use `status PATCH_ID` for delivery and acknowledgment state.
`acknowledge PATCH_ID` records that the consumer applied the patch,
creates a new checkpoint, and queues a resume request. A stale patch
is rejected. For rollback or restart, supply `--external-resolution`
only after confirming the external action. The event log keeps Git,
extraction, validation, publication, assessment, severity, recommendations,
patches, delivery, acknowledgments and failures.

The [run guide](https://github.com/Vedantsc-1110/Drift-Detection-in-multi-modal-AI-systems-for-software-development/blob/main/HowToRun.md#run-git-to-remediation-orchestration) includes
the three-observer demo. Agent A takes the unaffected catalog role in this
adaptation. The payment commit author is separate from the three observed
agents. The Java return-type change is an actual extracted fact.

## Committed enterprise documents and canonical partitions

Use `--documents-dir docs` to re-extract committed DOCX, PDF, Markdown, and
plain-text files under that directory. The offline path uses the shared
document reader and records visibly explicit EARS clauses as requirement
facts. A prefix such as `[RET-01]` gives a clause a durable ID within its
file. Unlabeled clauses use their recorded page or paragraph position. The witness
labels explicit text as DIRECT and uses SYNTHETIC for marked fixtures.
Agents can scope their checkpoints to a document URI such as
`http://context.example.org/Document/docs%2Fretention.docx`.

Use `--partitions-dir canonical` to include committed canonical Turtle
files by their [partition filenames](contract-graph.md). This is the
integration point for probabilistic code and document outputs, CUAD, SEC, and
reviewed bridges. The publishing transaction updates current partitions and
the truth pointer together. Historical truth and source partition artifacts
remain recoverable through the version journal. Imported partitions must
meet the same assertion and SHACL checks as extracted sources.

```bash
python scripts/orchestrate_drift.py --repo /path/to/project \
  --store /path/to/quads --state /path/to/state --seed context.ttl \
  --documents-dir docs --partitions-dir canonical run

python serve_contract_api.py --context-store /path/to/quads \
  --orchestrate-repo /path/to/project --orchestrate-state /path/to/state \
  --orchestrate-seed context.ttl --orchestrate-documents docs \
  --orchestrate-partitions canonical --monitor-interval 2
```

Keep the source directory settings consistent across CLI, hook, and server
runs. Register agents and create baseline checkpoints before starting the
server. The server can also trigger a committed change through
`POST /context/orchestrate?revision=HEAD`. Use the server as the sole store
owner while it is running.

Documents with no extractable text reject the candidate and leave the
previous published version active. A partially readable PDF can publish
available spans with page diagnostics. The live path extracts explicit
requirements offline. Provider requests, public acquisitions, and corpus
reprocessing are separate commands whose reviewed RDF results can be
committed under the canonical directory.

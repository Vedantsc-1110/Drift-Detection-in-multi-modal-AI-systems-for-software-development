# Remediation execution

The proposal defines a weighted score and five thresholds. The existing scorer retains criticality 0.15, contract/API breakage 0.35, directness 0.20, assumption invalidation 0.10, constraint violation 0.10 and conflicting code 0.10. The reproducible threshold baseline is `remediate(score)` in `remediation.py`. [Project proposal](../Context_Project_Proposal_Final.pdf)

| Score | Baseline action |
| --- | --- |
| 0 | CONTINUE |
| Above 0 and below 0.35 | REFRESH |
| 0.35 to below 0.60 | RE-BRIEF |
| 0.60 to below 0.85 | RE-PLAN |
| 0.85 or higher | ROLLBACK |

The runtime continues to use the existing Revision 2 policy. It evaluates the drift category, path severity, impact assessment and conflicts. For example, a high-severity code drift can trigger RE-PLAN, while intent drift can trigger ROLLBACK. RESTART requires multiple conflicting drift categories, evidence that targeted recovery is impossible, and explicit approval.

Before this integration, acknowledgment could advance the RDF checkpoint without evidence that an agent changed its working state. `AgentRuntime.remediation()` now creates an executor for the agent's workspace. It verifies a complete current RDF checkpoint and saves immutable copies of named work artifacts. It consumes version-linked patches from the local outbox. Subsequent agent requests carry the resulting working plan, assumptions, constraints, changed facts and briefing.

| Action | Execution |
| --- | --- |
| CONTINUE | Returns the existing state without creating a checkpoint or altering artifacts. |
| REFRESH | Advances context, records changed facts and invalidates affected assumptions while preserving the plan and work. |
| RE-BRIEF | Adds a structured briefing with evidence, incompatible changes and invalidated assumptions. |
| RE-PLAN | Calls the supplied replanner with current graph evidence, validates the revised plan and keeps the saved work. The runtime exposes a model-backed replanner. |
| ROLLBACK | Verifies the named historical agent checkpoint and saved artifacts, activates its plan and work, and requires validation against current truth. |
| RESTART | Starts an agent-local plan with an empty active work manifest and retains archived evidence. |

## Execution and recovery

The executor serializes work and remediation in the agent workspace with a SQLite lease. A competing patch stays available in the outbox. It must match the current checkpoint and target version when evaluated and immediately before acknowledgment. A successful patch ID returns its stored receipt on replay. This guard also prevents a model response from publishing a draft when the context version changes during its request.

After registering the agent and capturing its RDF checkpoint, call `runtime.remediation().checkpoint(plan, artifacts)`. Consume the agent's deliveries with `runtime.pending_patches()` and pass a delivered patch to `runtime.remediation().apply(...)`. For RE-PLAN, pass `replan=runtime.revise_plan` and a task-specific `validate(state, truth)` callback that returns `True` on success. For ROLLBACK, supply the historical checkpoint URI and explicit approval. Retrieve the active copy of a saved artifact through `read_work(name)`.

The append-only log records started, prepared, succeeded and failed events. The prepared candidate survives an acknowledgment timeout. Retrying the same patch recovers the acknowledgment and activates the already prepared state. Provider timeouts come from the existing local provider client. Custom replanners and validators are trusted application callbacks and are responsible for their own execution deadlines. Approval is required for ROLLBACK, RESTART and patches flagged for review. The executor updates an agent-local active manifest. It invokes no shell, Git rollback, file deletion or external side-effect handler.

## Reproduction and measurements

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m pytest -q -s tests/test_remediation_execution.py tests/test_agent_runtime.py tests/test_drift_remediation.py tests/test_drift_severity.py
```

The Git scenario advances a Java service fixture from `PaymentResult` to `TransactionResult`. The existing engine emitted RE-PLAN. The recorded before and after agent outputs contain plans `Review PaymentResult` and `Review TransactionResult` respectively. The follow-up request carried the new signature in its graph changes. The catalog observer remained unaffected. The scenario uses an injected test model and replanner.

The test counted **two active artifacts and 24 bytes preserved** across both agents. The restart-all comparison defines zero active preexisting artifacts or bytes after restarting all agents. This is a measure of retained work on the fixture. It does not estimate productivity savings on external jobs.

The tests exercise all six levels, duplicate receipt handling, stale and competing updates, corrupted work blobs, rejected rollback and acknowledgment timeout recovery. Final test totals are recorded below.

The focused suite reported **21 passed in 38.08s**.

Domain checks for plans and artifacts are supplied by the host application. External model quality and external delivery were outside this experiment. An interrupted external model request can be retried after the host client returns or times out. Historical files remain in the content-addressed workspace archive.

# AI Credit Scoring context monitoring

The local setup uses the existing context orchestrator against the cloned `AI_CreditScoring` repository. It keeps the Git checkout read-only and stores context versions, agent checkpoints, audit events and remediation recommendations in the sibling `.credit-context` directory.

The history import begins with the oldest first-parent commit. Run the orchestrator on HEAD to process the remaining first-parent backlog. `scripts/setup_credit_context.py --store <store>` registers four observers for the data pipeline, model training, fairness and API modules. Their scopes are inferred from the existing source files and should be reviewed against actual agent responsibilities. Re-running setup creates new checkpoints.

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python scripts/setup_credit_context.py --store ../.credit-context/quads
python serve_contract_api.py --context-store ../.credit-context/quads --orchestrate-repo ../AI_CreditScoring --orchestrate-state ../.credit-context/state --monitor-interval 5 --port 8002
```

Open `http://127.0.0.1:8002/dashboard` and `http://127.0.0.1:8002/context/dashboard`. The monitor publishes committed changes. It retains historical immutable versions and does not publish uncommitted edits. Its first-parent history does not enumerate every merged branch commit.

The Python path records source files, content versions and statically resolved imports between tracked files. Each import edge has a line number and source hash. Python function-level, model-feature and data-schema dependencies are not yet extracted. The credit-scoring repository's API is a stub and its training data and trained model artifacts are absent. The project-specific semantic graph and operational impact decisions therefore require additional implementation and evidence. The observers are local records, and patch delivery does not automatically modify external agents.

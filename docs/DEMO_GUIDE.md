# Demonstration guide

## Context identification from inputs

Run from the repository root after installing the pinned requirements. Use a new output directory for each cold run.

```powershell
$env:PYTHONPATH = 'src'
python -m contextgraph.contract_pipeline --root evaluation/system/workflows --out .tools/demo-identification
python scripts/validate_context_graph.py --data .tools/demo-identification --pyshacl --report .tools/demo-identification-validation.json
python serve_contract_api.py --data .tools/demo-identification
```

Open **http://127.0.0.1:8000/dashboard**. Select Airflow or CI/CD and inspect a task or job, its links and source evidence. For real OFBiz replace the source root with a local 24.09.07 checkout. The server accepts canonical Turtle filenames and the compatibility names used in the fixtures.

To add semantic context locally, configure an installed Ollama model and use `python scripts/extract_enterprise_documents.py --evidence-dir <structural-output> --out <canonical-output>`. The generated assertions retain the provider/model and source support. The evaluation report gives complete ingestion and validation commands for additional source families.

## Committed change and local agent

Offline run with three deterministic observer profiles:

```powershell
python scripts/demo_drift_orchestration.py --out .tools/demo-offline
python serve_contract_api.py --context-store .tools/demo-offline/quads
```

The code changes from one Java return type to another. Agent A is outside its dependency path. B and C receive distinct recommendations. Inspect **Monitoring** to view the before/after versions, agent snapshots and delivery events.

Live run with one local Ollama agent and two observer profiles:

```powershell
$env:OLLAMA_HOST = 'http://127.0.0.1:11434'
$env:OLLAMA_MODEL = 'qwen2.5-coder:7b'
python scripts/demo_drift_orchestration.py --out .tools/demo-live --live-ollama --model-timeout 600
python serve_contract_api.py --context-store .tools/demo-live/quads
```

The checkout agent writes a first draft, saves a work checkpoint, receives the real Git-driven RE-PLAN patch, replans with evidence, and writes an updated draft. The validator checks the cited return type against the current RDF and the final draft. The report records a failed run if the provider or validation fails after drift detection. Compare `agent-work/before.md` and `agent-work/after.md` only after the recorded execution succeeds. Provider output stays in the isolated demo workspace and is never run as code.

After a provider failure during replanning or generation, resume the same pending demo with `python scripts/demo_drift_orchestration.py --out .tools/demo-live --resume-live --model-timeout 600`. The command uses the existing patch and verifies that the store still points to the recorded context version.

This demonstrates local agent execution on a small synthetic Java project. The separate single-agent OFBiz source review command is documented in the [agent runtime report](https://github.com/Vedantsc-1110/Drift-Detection-in-multi-modal-AI-systems-for-software-development/blob/main/docs/REAL_AGENT_INTEGRATION.md). The proposal's three real-agent OFBiz scenario remains a separate acceptance requirement.

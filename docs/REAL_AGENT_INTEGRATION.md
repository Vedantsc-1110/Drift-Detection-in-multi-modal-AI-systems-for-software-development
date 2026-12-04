# Agent runtime integration

`contextgraph.drift.agent_runtime.AgentRuntime` is an initial adapter for the existing registry, checkpoints and local event outbox. It reads bounded source files without executing them, records file hashes and graph subjects, updates the agent's scope before checkpointing, reads unacknowledged delivered patches, and produces one model-generated draft in a separate workspace. The model receives no shell or filesystem tools. Artifact events retain the model identifier, plan, input paths and hashes, graph subjects, context version and optional patch ID.

The runtime does not run generated code or validate its business correctness. Pending patches block unpatched executions. `acknowledge` delegates to the existing orchestrator and inherits its patch and checkpoint checks. The event outbox is local and its delivery requires the agent process to poll `pending_patches`.

## Live single-agent check

Start a local Ollama server and run from the repository root with an installed model and a fresh output directory:

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python scripts/demo_agent_runtime.py --source <ofbiz-checkout> --file applications/accounting/servicedef/services_sample.xml --out <new-output-directory> --model <installed-model> --host http://localhost:11434
```

This command runs one development agent against an OFBiz source file and creates a local checkpoint and draft. Its graph is a single manually seeded source-module record. It does not run the requested three-agent signature-change scenario.

On this machine, Ollama `qwen2.5-coder:7b` completed a live run against the actual OFBiz 24.09.07 `applications/accounting/servicedef/services_sample.xml` file. It wrote `../.real-agent-local-demo/workspace/plan.md` and checkpoint `urn:agent:A:checkpoint_1`. The Ollama log reported 65.13 seconds for prompt processing and generation. The plan is a model-generated review draft and has not been independently assessed for correctness.

## Verification and remaining work

`python -m pytest -q tests/test_agent_runtime.py` passed one mocked integration test in 4.27 seconds. It exercises source-read tracking, checkpoint creation, artifact bounds, and durable outbox polling. It does not establish live patch remediation or output correctness.

Three independent running roles, the real OFBiz service-signature change scenario, concurrent delivery during model execution, current plan and execution-state persistence, final-output validation against the updated graph, and recovery across agent-process restarts remain to be implemented and verified. The existing orchestrator and drift detector remain in use. The FinPay demonstration is a separate deterministic fixture and does not establish real LLM-agent execution.

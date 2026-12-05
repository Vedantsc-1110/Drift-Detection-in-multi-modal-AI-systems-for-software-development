# Context Atlas · minimal

This branch ships the local Context Atlas web app, extraction and drift engine, and the standalone VS Code extension. Use the [full research branch](https://github.com/Vedantsc-1110/Drift-Detection-in-multi-modal-AI-systems-for-software-development/tree/main) for datasets, archived graphs, benchmark results, and extended reports. The minimal dashboard links to the full evidence from **Evaluation**.

## Install

Use Python 3.14 and Git. In PowerShell, from the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:PYTHONPATH = 'src'
```

On macOS or Linux, activate with `source .venv/bin/activate` and set `export PYTHONPATH=src`.

## Run the Command Center

Choose one command and open [Context Atlas on port 8017](http://127.0.0.1:8017/command-center).

| Goal | Command |
| --- | --- |
| Explore a small sample graph | `python serve_contract_api.py --demo --port 8017` |
| Import a public GitHub repository | `python serve_contract_api.py --empty --port 8017` |
| Open an existing directory of canonical Turtle outputs | `python serve_contract_api.py --data PATH_TO_TURTLE --port 8017` |

For a versioned demo with three observer agents, run:

```powershell
python scripts/demo_drift_orchestration.py --out .tools/finpay
python serve_contract_api.py --context-store .tools/finpay/quads --source-root .tools/finpay/source --demo-context --port 8017
```

Use a fresh demo output directory for each run and one server per port. For real projects, see [Import and track agents](docs/COMMAND_CENTER_USER_GUIDE.md#import-a-github-project), [local Git orchestration](docs/drift-orchestration.md), and [provider configuration](docs/configuration.md).

## Prepare datasets and build context

The extractors run on artifacts you provide. To load a public GitHub repository, use **Import project**. To extract a local OFBiz checkout, set `OFBIZ_ROOT` to your checkout and run `python -m contextgraph.contract_pipeline --root $env:OFBIZ_ROOT --out .tools/context`. The full branch has the [research data preparation and reproduction commands](https://github.com/Vedantsc-1110/Drift-Detection-in-multi-modal-AI-systems-for-software-development/blob/main/README.md#prepare-datasets-and-build-context).

## VS Code extension

See [Context Atlas Agents](context-atlas-vscode/README.md) for building and installing the VSIX. The extension uses its own Gemini key and runs independently of the Python server.

## Verify and hand off

Run `python scripts/run_offline_tests.py` for the self-contained suite. Research tests that need external artifacts identify those prerequisites. From `context-atlas-vscode/`, run `npm test` and `npm run test:vscode`.

Start AI coding sessions with [AGENTS.md](AGENTS.md). See the [architecture](docs/FINAL_ARCHITECTURE.md), [ontology and runtime contract](CONTRACT.md), and [known limitations](docs/KNOWN_LIMITATIONS.md).

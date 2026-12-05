# Bookshop test project

Bookshop is a tiny checkout project you can use to try Context Atlas. It calculates a price in Python, formats it in JavaScript, defines a payment service in Java and XML, and includes an Airflow example, a CI workflow, and three policy documents. The demo copies this project into a new Git repository and creates two commits so there is a real change to investigate.

## Run the demo

From the **Context Atlas repository root**, in PowerShell with the project environment active:

```powershell
$demo = ".tools/bookshop-" + (Get-Date -Format 'yyyyMMdd-HHmmss')
python scripts/demo_bookshop.py --out $demo
python serve_contract_api.py --context-store "$demo/quads" --source-root "$demo/source" --demo-context --port 8017
```

Open the [Command Center](http://127.0.0.1:8017/command-center). If an existing workspace is using port 8017, stop that server before starting Bookshop. To reopen an earlier run, use the same paths and run only the server command.

To try the sample Python checkout itself, run `python examples/bookshop/checkout.py` from the Context Atlas repository. Two notebooks cost **$9.00**. The Java, Airflow, and CI examples give the extractor code and configuration to read. The demo makes no external payments and runs no CI or Airflow jobs.

## Test the website

| Feature | What to do and what to look for |
| --- | --- |
| **Overview** | Check the **Git demonstration** badge, two published versions, three agent profiles, and two affected agents. |
| **Source Explorer** | Search for `Payment.java`, `services.xml`, `order.js`, or `policy.md`. Open a matched file and one linked entity. Search for `receipt-policy.pdf` and `order-checklist.docx` to test downloads. The runner creates these documents in the generated checkout. |
| **Extraction Studio** | Select the structural method. Look up `processPayment` and inspect its source. Switch to **Airflow workflows** for `bookshop_orders`, **CI/CD** for **Checkout check**, or **Enterprise documents** for the written requirements. Use **Both methods** if a record has no extraction label. |
| **Knowledge Graph** | Focus `web/order.js`. Look for the arrows **imports formatTotal** and **loads styles shop.css**. Click a link to see its source line. Try the label toggle, isolated-node toggle, zoom, **Fit graph**, source search, and **Entity directory**. Look up `checkout.py` for its Python import of `inventory.py`. |
| **Agent Monitoring** | Open Agent B and inspect its saved checkout task and earlier checkpoint. Use **Browse checkpoint graph** to see what it knew before the change. |
| **Drift Detection** | Compare the previous and latest versions. Look for the changed return type from `PaymentResult` to `TransactionResult`. Choose each agent in the latest assessment. |
| **Impact Analysis** | Open **Follow dependencies** for B or C. Inspect the paths from checkout or orders to the changed service. Agent A's catalog work is outside the recorded impact. |
| **Remediation Center** | Compare **A → CONTINUE**, **B → RE-PLAN**, and **C → RE-BRIEF**. Open B's generated patch and check **Delivery**, **Acknowledgment**, and **Execution** separately. |
| **Event Timeline** | Follow the flow chart from **Git change** to **Patch delivery**. Open an event, filter by type, switch to **Chronological list**, and page back to the first publication. |
| **Evaluation** | Open the recorded benchmark and expand its limitations. The benchmark belongs to Context Atlas's research data. Running this demo does not change those figures. |
| **Classic Explorer and validation** | Open **Classic explorer**. Export a small filtered graph and use **Load validation results** under **Monitoring**. |
| **Public GitHub import** | To exercise the fetch button with this sample, publish the generated `$demo/source` checkout to a public repository you control, then submit its URL under **Import project**. That path builds a fresh graph of the latest commit. The two-version demo, checkpoints, and patches are in the local store above. |

### Move a patch from queued to executed

Before running this, inspect B's queued patch in the browser. Stop the server so the script can write to the same local store.

```powershell
python scripts/demo_bookshop.py --out $demo --apply-checkout-patch
python serve_contract_api.py --context-store "$demo/quads" --source-root "$demo/source" --demo-context --port 8017
```

Open B's **historical assessment** again and check the patch for **Acknowledged** and **succeeded**. Agent B now has a checkpoint on the new version. Compare `$demo/agent-work/before.md` and `$demo/agent-work/after.md`. The Bookshop adapter uses a deterministic rule to revise the plan from the current graph. It does not use an LLM for this step.

### Try model-assisted evidence and other research features

- To see a saved semantic example without a model, serve the existing graph fixtures with `python serve_contract_api.py --demo --port 8017` and browse **OFBiz semantics** in Extraction Studio. Stop the Bookshop server first.
- To try live document extraction, configure a local Ollama model and create a fresh Bookshop run with `--semantic-documents`. Which claims appear depends on the provider output and evidence checks. [Provider configuration](../../docs/configuration.md)
- A live LLM agent, other remediation branches, and unavailable or externally sourced corpora each have independent checks. [Live agent guide](../../docs/DEMO_GUIDE.md) · [Remediation scenarios](https://github.com/Vedantsc-1110/Drift-Detection-in-multi-modal-AI-systems-for-software-development/blob/main/docs/REMEDIATION_EXECUTION_REPORT.md) · [External dataset experiments](https://github.com/Vedantsc-1110/Drift-Detection-in-multi-modal-AI-systems-for-software-development/blob/main/docs/EXTERNAL_DATASET_REPORT.md)

The sample covers the main website workflow from source to corrective action. The **Import project** route needs a public remote, Evaluation shows published results, and the real OFBiz, CUAD, and SEC experiments use their own datasets.

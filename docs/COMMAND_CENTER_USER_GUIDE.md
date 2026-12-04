# Context Atlas Command Center user guide

[Open Context Atlas](http://127.0.0.1:8017/command-center) on the computer running the server. If the page is closed or the server is off, see [Run or reopen the website](#run-or-reopen-the-website).

Context Atlas shows how files, services, workflows, and AI agents are connected. Say an agent starts working on checkout and a teammate changes the payment service. The agent may still be working from the old service definition. The website helps you see **what changed, which agents it affects, and what each agent should do next**. This is called **context drift**.

## Contents

- [Start here](#start-here)
- [Import a GitHub project](#import-a-github-project)
- [Navigation and shared controls](#navigation-and-shared-controls)
- [Overview](#1-overview)
- [Source Explorer](#2-source-explorer)
- [Extraction Studio](#3-extraction-studio)
- [Knowledge Graph](#4-knowledge-graph)
- [Evidence inspector](#the-evidence-inspector)
- [Agent Monitoring](#5-agent-monitoring)
- [Drift Detection](#6-drift-detection)
- [Impact Analysis](#7-impact-analysis)
- [Remediation Center](#8-remediation-center)
- [Event Timeline](#9-event-timeline)
- [Evaluation](#10-evaluation)
- [Walk through the FinPay demonstration](#walk-through-the-finpay-demonstration)
- [Classic Explorer](#classic-explorer)
- [Run or reopen the website](#run-or-reopen-the-website)
- [Troubleshooting](#troubleshooting)
- [Read-only API reference](#read-only-api-reference)

## Start here

- **Want to see how drift works?** Open the [FinPay demo overview](http://127.0.0.1:8017/command-center#overview), then follow the [guided walkthrough](#walk-through-the-finpay-demonstration).
- **Want a project you can test yourself?** Build the [Bookshop sample](../examples/bookshop/README.md) and follow its feature checklist. It includes code, workflows, documents, two versions, and a patch you can execute locally.
- **Want to see your own project?** Open [Import project](http://127.0.0.1:8017/command-center#import) and paste a public GitHub repository link.
- **Want to explore a real graph before importing?** Open the [saved Codeflix graph](http://127.0.0.1:8017/projects/f6cc3bad4fc9428bb15b0c551fdc4749/command-center#graph) if it is available on this computer. Choose `client/src/App.tsx` under **Focus on related neighbors** and select **Focus neighborhood**.

### Read the workspace badge

The badge at the top tells you which data you are looking at.

| Badge | What it means |
| --- | --- |
| **Git demonstration** | A sample project with recorded Git changes. The supplied FinPay demo has two versions and three observer profiles. The observers let you see the system's decisions and patch records. |
| **Fixture demo** | Sample graph data for trying the graph controls. It has no agent history. |
| **Local graph** | Graph files loaded from this computer. You can browse their contents. Agent history requires a workspace that has recorded it. |
| **GitHub workspace** | A graph built from a public GitHub repository. Each import has its own saved version. Agent profiles require separate setup. |
| **Recorded workspace** | A saved project with a version history and an event journal. The website shows whatever that project has recorded. |
| **Connecting** or **Store unavailable** | The site is loading or cannot reach the store. Try **Refresh workspace**. |
| **Offline evidence** | The Evaluation section displays results from earlier tests and experiments. |

### Terms used on the website

| Term | Plain meaning |
| --- | --- |
| **Entity** or **node** | A thing in the graph, such as a file, service, task, or agent. |
| **Relationship** or **edge** | An arrow connecting two things. For example, checkout **depends on** the payment service. |
| **RDF statement** or **triple** | One fact written as a thing, a property or relationship, and a value or target. |
| **Named graph** or **partition** | A labeled group of facts. A group might contain workflow facts, one published version, or an agent checkpoint. |
| **Context version** | A saved snapshot of what the project knows at a point in time. |
| **Agent checkpoint** | A saved record of the information an agent had available while working. |
| **Assessment** | A check of whether changes in the published project affect an agent. |
| **Provenance** or **statement witness** | The evidence behind a fact, such as the file, line, page, or tool that found it. |
| **Context patch** | A record of the update an affected agent needs, with links to the old and new versions. |
| **SHACL** | Rules that check whether stored graph data has the expected structure and required fields. |

## Import a GitHub project

1. Choose **Import project** in the sidebar or **Import GitHub repo** on Overview.
2. Paste the public repository's main URL into **Public GitHub repository URL**. Use the form `https://github.com/owner/repository`.
3. Select **Generate knowledge graph**. The page shows when the job is waiting, downloading files, building the graph, or ready.
4. The site opens **Knowledge Graph** when the import finishes. Look for the **GitHub workspace** badge. Open **Source Explorer** to view the files behind the nodes and arrows.
5. Use **Recent imports** to reopen a saved graph or check a running job. A failed import shows an error and leaves earlier workspaces available.

The importer reads the latest commit from the repository's default branch. It creates a node for each regular tracked file and adds relationships where its source readers can verify them. It can, for example, link JavaScript or TypeScript files through local imports, re-exports, and `require()` calls. Arrow names can say **imports DashboardHome** or **loads styles App.css**. A file can appear with no arrows if the importer could not resolve any connections. External packages, aliases, and computed import paths are outside the current JavaScript and TypeScript lookup.

Import reads the files without running the repository, installing its packages, starting agents, or calling a model. To make a separate workspace from a newer commit, submit the repository URL again. To keep the existing workspace's versions, agents, and assessments, follow the steps below.

### Track an agent and check for drift in an imported project

1. Open the imported project's **Knowledge Graph**. Select an entity the agent relies on, such as a Java method, a service, or a workflow. In its inspector, choose **Track as agent dependency**.
2. In **Agent Monitoring**, enter a unique **Agent ID**, a recognizable **Agent name**, and a **Role or task**. Confirm the selected dependency URI and choose **Register agent and save baseline**. Do this when the selected graph version represents the context the external agent is working from. The resulting checkpoint tracks the declared entity and its graph dependencies. It is marked partial because the application has no direct view of the external session.
3. After the default branch changes, return to **Agent Monitoring** and select **Check GitHub for changes**. The server fetches the public branch, processes available new commits against this workspace's history, and compares the resulting graph with saved agent checkpoints.
4. Choose **Review remediation** and select the assessment and agent. When the assessment records a **RE-BRIEF** or **RE-PLAN** patch, review and copy the suggested prompt.

The update check fetches 33 levels of Git history at a time. If the current baseline is outside the fetched first-parent history, such as after a force-push or a long gap, the app asks you to import the latest commit as a new workspace. An unchanged commit produces no duplicate assessment. A file-only inventory may show that a file exists without enough extracted facts to establish meaningful drift. A Turtle-only graph can be browsed immediately, while a drift prompt requires an agent checkpoint and a later assessment that records a patch.

### Private, local, and new projects

Use a public GitHub URL without a branch path, query string, or token. The server needs network access to GitHub. A new public project needs its first pushed commit. For a project on your computer, including a private repository you already have access to, use a local Git checkout and the [local repository setup](drift-orchestration.md).

### If the repository is too large

The import page shows the current limits. The defaults are **5,000 entries**, **120 MiB total**, and **8 MiB per file**. The error tells you which limits the repository hit. To raise them, restart the server with the relevant flags and submit the link again. This example starts an empty landing workspace and keeps access to the default saved-import directory.

```powershell
python serve_contract_api.py --empty --port 8017 --import-max-files 12000 --import-max-total-mib 550 --import-max-file-mib 100
```

If a committed virtual environment or build folder is causing the problem, remove it from the branch before importing. Adding it to `.gitignore` helps prevent future commits of that folder. Git keeps files that are already tracked until you remove them from tracking.

## Navigation and shared controls

- Click **Context Atlas** to return to Overview. The name at the top of the page shows your current section.
- **Toggle navigation** collapses the sidebar on desktop and opens it on phones. On a phone, selecting a page closes the menu.
- **Refresh workspace** reloads the current view. It shows what the server has already recorded.
- Use browser **Back** and **Forward** to revisit pages. Many filters and selections appear after `#` in the address and can be bookmarked. Camera positions are temporary.
- Use **Tab** to reach controls and **Enter** or **Space** to activate buttons. Press **Esc** or choose **Close inspector** to close the evidence panel. The **Entity directory** gives you a keyboard-friendly way to select nodes.
- When a live event feed is connected, **Overview** and **Event Timeline** can update as new events arrive. Use **Refresh workspace** to reload other views.
- A dash means the website lacks a value for that item. A zero is a recorded count or score. Read the status text alongside its color.

## 1. Overview

[Open Overview](http://127.0.0.1:8017/command-center#overview).

| Card | What to look for |
| --- | --- |
| **Context version** | The current published snapshot of the project. **Unversioned** means there is no published snapshot for the loaded graph. |
| **Graph entities** | How many things are stored in the selected scope. The small preview shows only a sample. |
| **Registered agents** | How many profiles the workspace knows about. Check their events or execution records to see what they have done. |
| **Affected agents** | How many agents were flagged for the current version and their current checkpoints. An earlier assessment can still show historical impact. |

Open **Connected context** to explore the small graph or choose **Open graph** for all controls. In **Latest assessment**, select an agent's row to open its action and evidence. **Recent activity** links to saved events. **Agent status** links to agent profiles and checkpoints. **Context and extraction** shows stored relationship counts, graph groups, the latest recorded extraction or publication event, and recent versions. Select a version to open that exact saved graph.

A new attempt can fail while an earlier graph stays current. Open the event to see which Git commit or version it refers to.

## 2. Source Explorer

[Open Source Explorer](http://127.0.0.1:8017/command-center#sources).

1. In **Find a source**, enter part of the file name, path, extension, or source URL. Try `Payment.java` or `services.xml` in the FinPay workspace.
2. Choose a **Context graph** to search current files, one named group, or a historical version.
3. Select **Find sources**, then choose a row under **Indexed artifacts**. Read the full path when two files share a name.
4. Use **Next** and **Previous** to move through results. The page lists up to 40 sources at a time.
5. Select an item under **Linked entities** to see what the file contributed to the graph. The source panel displays up to 40 linked records.

The right panel can show three kinds of content.

- **Working-copy preview** shows up to 48,000 bytes of a supported text file currently on disk. It requires a matching file under the server's configured `--source-root`.
- **Recorded excerpt** shows up to 4,000 characters of text saved in the graph, if available.
- **Download local document** appears for a registered PDF or DOCX available under the configured source root. Open the download in a document viewer.

Code, XML, Airflow, workflow YAML, Markdown, public contract records, and filing references can appear when their data is loaded. The list describes sources found in the graph. It does not browse your entire computer. A current file may differ from a historical version. For historical evidence, use the saved statement and its source hash.

## 3. Extraction Studio

[Open Extraction Studio](http://127.0.0.1:8017/command-center#extraction).

**Structural · deterministic** means the system read explicit definitions from code or configuration. **Semantic · model-assisted** means a model helped identify something described in text, such as a policy or a business rule. Choose **Browse structural entities** or **Browse semantic entities** to try either view.

| Control | What it does |
| --- | --- |
| **Search** | Finds part of an entity name. |
| **Method** | Shows both methods, structural results, or model-assisted results. **Both methods** can also include records without a method label. |
| **Minimum confidence** | Shows all scores or limits results to 60% or 85% and above. A minimum excludes records with no score. |
| **Context graph** | Chooses the current graph, a source group, or a saved version. |
| **Apply filters** | Runs the search with those settings. |

Select an entity in **Extracted entities** or an arrow in **Visible relationships** to see its evidence. The relationship list shows up to 25 arrows with both endpoints in the result. Under **Named graph partitions**, click a group to narrow the view. Its statement count includes stored evidence and other metadata.

A confidence score expresses the recorded extraction estimate. Read it with the underlying source before trusting the claim. Some suggested relationships stay in the evidence as candidates, so they do not appear as confirmed graph links. The studio displays saved extraction results. [Prepare and extract data](../README.md#prepare-datasets-and-build-context).

## 4. Knowledge Graph

[Open Knowledge Graph](http://127.0.0.1:8017/command-center#graph).

A dot represents an entity. Read an arrow from its starting entity to its target. For example, `App.tsx → loads styles App.css → App.css` tells you what one file gets from the other. Blue marks code and data, green marks workflows, purple marks documents and business concepts, and amber marks agents.

| Control | What it does |
| --- | --- |
| **Search**, **Graph**, **Method**, **Confidence**, and **Source** | Narrow the graph by name, saved graph, extraction type, score, or file location. Select **Apply filters** to see the result. |
| Drag the background or a node | Move around the canvas or reposition a dot temporarily. |
| **Zoom in**, **Zoom out**, and **Fit graph** | Move closer, move farther away, or bring the current selection back into view. |
| **Relationship labels** | Show or hide arrow names. Names appear by default. Hover an arrow to see both endpoints and the full label. Click it for evidence. |
| **Show isolated nodes** | Show or hide dots with no visible arrows. By default, the canvas hides these when links exist. The **Entity directory** still lists them. |
| **Focus on related neighbors** and **Focus neighborhood** | Pick one entity and see its nearby connections. If filters are active, it focuses within the filtered result. |
| **Reset focus** | Return to the previous full result for the current filters. |
| **Entity directory** | Open the list of entities and select one without clicking the canvas. |

The layout spaces nodes into columns and separates connected groups. A large result can show **Bounded view** because the main query returns up to 300 node rows and 1,200 relationship rows. One entity can appear in multiple source rows, so you may see fewer than 300 dots. An unfiltered neighborhood looks at up to 60 relationship rows. Use the source or name filters to narrow large results.

## The evidence inspector

Click a node, arrow, source link, checkpoint, finding, or event to see details in the panel on the right.

- **Node.** See what kind of thing it is, where it came from, how it was found, and its confidence when recorded. Use **Find in graph** to see its neighbors or **Open source** to see the file. Select a **Statement witness** for the evidence behind one specific fact.
- **Arrow.** Read **From**, **To**, and **Relationship**. The title can show what the files share, while **Relationship** shows the underlying machine-readable predicate. **Inspect source entity** and **Inspect target entity** open either endpoint.
- **Witness.** Read the file or page, line or section, extractor or model, time, confidence, and source hash when available. **Support type** describes how direct the evidence is. **Bridge status** describes the status of a link between different sources.
- **Checkpoint, finding, or event.** See the recorded details and expand the raw entry for more information. Assessment events link back to **Drift Detection**.

A source hash is a fingerprint of the file at the time it was read. It helps you tell whether your current file is the same revision. A missing witness means the selected graph did not return detailed evidence for the fact. [How model-assisted facts are checked](PROBABILISTIC_EXTRACTION_REPORT.md).

## 5. Agent Monitoring

[Open Agent Monitoring](http://127.0.0.1:8017/command-center#agents).

1. Pick an agent under **Registered agents**.
2. Read its role, assigned task, pinned version, and known dependencies.
3. Open any linked assumptions, constraints, services, documents, or specifications to see their evidence. The amount of detail depends on what the agent recorded.
4. Under **Checkpoints**, select a saved entry. Check when it was taken, how many facts were stored, and what known resources were covered or missing. Expand **First 25 stored facts** or select **Browse checkpoint graph**.
5. Under **Assessment history**, select a result to see what changed for that agent.

**Marked complete** means the checkpoint was recorded as complete for its stated scope. **Partial** means it may be missing information. **No checkpoint** means there is no saved entry for that agent. Compare its **Pinned version** to the project version on **Overview**.

## 6. Drift Detection

[Open Drift Detection](http://127.0.0.1:8017/command-center#drift).

1. Select an assessment. Its row shows when it ran and how many agents were affected. Use **Older** or **Latest** to change pages.
2. Select an agent. Check the outcome, severity, checkpoint version, and recommendation. **Affected** means the check found a relevant change. **Unaffected** means it found no impact within the scope it checked. **Indeterminate** means there was too little evidence for a clear answer.
3. In **Before and after**, read changed values side by side. Open added or removed facts to inspect the record.
4. Select a **Recorded finding** to read the reason and evidence. Use **Follow dependencies** or **Review remediation** to continue with the same agent and assessment.

Drift can come from code changes, changes to requirements or policies, changes to dependencies or runtime configuration, conflicting work between agents, or a proposed change that breaks a recorded constraint. The **What can drift?** panel calls these **Code**, **Specification**, **Environment**, **Coordination**, and **Intent** drift.

To compare the whole project instead of one agent, use **Compare context versions**. Pick different **Before version** and **After version** entries. The result shows totals and up to 12 examples per change kind.

## 7. Impact Analysis

[Open Impact Analysis](http://127.0.0.1:8017/command-center#impact).

From an agent's profile, select **View impact analysis**. Before the first change assessment, this shows the agent's tracked dependencies and a link to its saved baseline graph. After an assessment is recorded for the agent, the same link opens its latest recorded result.

Choose an assessment and agent. Choose **All recorded paths** or pick one item in **Dependency path**. Click a node, arrow, or the finding below the chart to see how the agent's work reaches the changed file or service.

An arrow's direction shows the relationship as it was stored. For example, an arrow from orders to checkout can mean orders depends on checkout. The assessment can follow a link backward to find who depends on a changed item. Check the recorded traversal direction if that distinction matters. **Dependency steps** gives the recorded distance. **Weak link** means the path was marked as less certain. If there is no path to draw, use **Read assessment** to check the findings and checkpoint. Use **Review remediation** to see the action for this same agent.

## 8. Remediation Center

[Open Remediation Center](http://127.0.0.1:8017/command-center#remediation).

Choose an assessment and agent. Read the action, the reason, and the old and new versions. Open **Version-linked context patch** for the original update and **Decision evidence** for why the system chose the action.

For **RE-BRIEF** or **RE-PLAN**, review **Suggested agent prompt** and select **Copy prompt**. Paste it into the separate AI session working on that task. If clipboard access is unavailable, the site selects the text so you can copy it manually. Copying leaves the patch and its delivery, acknowledgment, and execution records as they were. Check those records and the agent's checkpoint separately to verify what happened.

| Action | What it asks for |
| --- | --- |
| **CONTINUE** | Keep working with the current plan. |
| **REFRESH** | Load the new information and keep the plan. |
| **RE-BRIEF** | Review changes to assumptions or rules before continuing. |
| **RE-PLAN** | Revise the affected part of the plan and keep work that still fits. |
| **ROLLBACK** | Return the affected agent to a verified checkpoint and check it against the current context. |
| **RESTART** | Start that agent again when a targeted recovery is unavailable. |
| **Decision deferred** | Review more evidence before choosing an action. |

**Severity score** estimates how disruptive the change could be. **Weighted severity factors** gives the reasons behind the score, including contract breakage, dependency distance, importance, invalid assumptions, violated rules, and conflicting work. **Severity bounds** gives a range when some evidence is missing.

Read these three fields separately.

| Field | What it tells you |
| --- | --- |
| **Delivery** | Whether the update was queued or has another recorded receipt. **No receipt recorded** means the site found no delivery record. |
| **Acknowledgment** | Whether the agent recorded that it accepted the patch. |
| **Execution** | Whether the agent's integration recorded an attempt, success, failure, or other execution state. An **Execution error** explains a recorded failure when available. |

Use the **Patch ID** to find the same update in Event Timeline. Opening this page does not apply a patch. The FinPay observer demo can show queued delivery without acknowledgment or execution. [Agent execution and approvals](REMEDIATION_EXECUTION_REPORT.md).

## 9. Event Timeline

[Open Event Timeline](http://127.0.0.1:8017/command-center#events).

The default **Flow chart** groups events into **Source change → Extraction → Validation & publication → Drift assessment → Remediation**. It runs left to right on desktop and top to bottom on small screens. The arrows show the usual stages. One page can hold several runs, so use an event's commit, version, or patch ID to see which records go together.

- Click a card to see its event ID, time, and available details. For an assessment, choose **Open assessment** to see the affected agents.
- The count beside each stage shows how many events match on this page. Use **Show more** for additional records. **Other journal activity** includes items such as agent registration and checkpoint creation.
- Use **Chronological list** to see the exact order, newest first. An event ID helps when two entries have the same displayed time.
- Use **Event type** to filter the current page. Use **Older events** and **Latest events** to page through the journal.
- Expand **Recorded event payload** for the raw details. To verify remediation, find delivery, acknowledgment, or execution events for the same patch ID.


## 10. Evaluation

[Open Evaluation](http://127.0.0.1:8017/command-center#evaluation).

This page shows earlier research and test results. It does not measure your current workspace when you open it.

| Card | What the recorded result means |
| --- | --- |
| **Clean-suite passes** | The recorded Windows test run passed 449 tests, skipped 13, and had no failures or errors. Open the test details to see individual results. |
| **OFBiz inventory coverage** | The extractor found 4,065 of 4,065 declarations in the scored XML and Java sample. Open **Inventory limitations** to see what was outside that check. |
| **CUAD excerpt accuracy** | The tested method selected the correct governing-law excerpt in 48 of 50 sampled cases. The result describes that task. |
| **Verified query answers** | The strict graph answered 5 of 10 predefined questions under its evidence rules. See **Research limitations** for the separate graph validation outcome. |

**Drift detection latency** shows how long earlier test cases took at different graph sizes. The **median** is the middle result. The **95th percentile** is the time that about 95% of those runs finished within. The 500-fact case recorded about **560 ms median** and **1,802 ms** at the 95th percentile across 60 runs.

**Benchmarked extraction** reports the earlier full OFBiz run. It recorded 8,503,614 statements, roughly 29 minutes of elapsed time, and about 654 MiB of peak memory. The saved verdicts matched across 30 repeat runs in the tested setup.

Open **Research limitations** for the areas that still need evidence, including broader business claim review, real cross-source links, SEC filings, and a three-agent live trial. [Research results](RESEARCH_RESULTS_AND_DISCUSSION.md) · [Known limits](KNOWN_LIMITATIONS.md) · [Raw results](../evaluation/final-research/results.json)

## Walk through the FinPay demonstration

This walkthrough takes about five minutes. Three observer profiles start from an earlier version. A Git commit changes the return type of `processPayment()` from `PaymentResult` to `TransactionResult`.

1. Open **Overview**. Look for **Git demonstration**, two recent versions, three registered agents, and two affected agents in the supplied demo.
2. In **Source Explorer**, search for `Payment.java`. Open the result and point out `TransactionResult` in the current code. Search for `services.xml` to see where the payment service is declared.
3. In **Drift Detection**, select the newest assessment and **B · Affected**. Use **Compare context versions** to show the earlier and later facts, then return to the agent's result.
4. Select **Follow dependencies**. Show the path from Agent B's checkout work to the changed service. Switch to Agent C to show the orders path.
5. Open **Remediation Center**. Compare **B → RE-PLAN**, **C → RE-BRIEF**, and **A → CONTINUE**. Open B's patch and show the old and new versions. The supplied observer run records the patch as queued. The execution and acknowledgment fields show what has actually been recorded.
6. Open **Event Timeline → Flow chart**. Click **Git change**, **Version published**, **Assessment**, and **Patch delivery** to follow the change through the saved records.
7. If you have extra time, open the saved **Codeflix** graph. Focus `App.tsx`, then click **loads styles App.css** or **imports DashboardHome** to show the source line behind a real imported relationship.

If you only have three minutes, show the old and new payment type, Agent B's dependency path, and the three different recommendations. Event IDs and timestamps vary between runs. Select the newest assessment in your copy of the demo. [Live-agent and offline demo commands](DEMO_GUIDE.md)

## Classic Explorer

Choose **Classic explorer** at the bottom of the sidebar for the older view of the same workspace.

- **Find anything in the graph**, **Refine results**, and **Source navigator** narrow the results.
- **Graph** and **List** switch how those results appear. Use **Zoom**, **Fit graph**, and **Auto-layout** to arrange the canvas.
- Click a dot or arrow to inspect it. **Focus** centers the selection, and **Clear** removes the selection.
- **Export graph** downloads the visible nodes, links, and filter settings as JSON. Check the displayed limits if you need a more complete export.
- **Monitoring** shows agent checkpoints, assessments, version comparisons, patches, and journal entries together. **Load validation results** opens the relevant graph checks. Check which candidate or graph the report covers.

[Classic dashboard details](drift-dashboard.md)

## Run or reopen the website

If [port 8017](http://127.0.0.1:8017/command-center) already works, you can skip this section. Run the commands below from the Context Atlas repository in PowerShell with the project's Python environment active. [Install the requirements](../README.md#install)

Use one server command at a time on port 8017. If you started the current server in a terminal, press **Ctrl+C** there before switching workspaces. Leave the new server's terminal open while using the website.

### Reopen the saved FinPay demo

```powershell
$env:PYTHONPATH = 'src'
python serve_contract_api.py --context-store .tools/command-center-demo/quads --source-root .tools/command-center-demo/source --demo-context --port 8017
```

### Create a fresh FinPay demo

The first command needs a new output directory. The second command opens the saved demo.

```powershell
$env:PYTHONPATH = 'src'
$demo = ".tools/command-center-demo-" + (Get-Date -Format 'yyyyMMdd-HHmmss')
python scripts/demo_drift_orchestration.py --out $demo
python serve_contract_api.py --context-store "$demo/quads" --source-root "$demo/source" --demo-context --port 8017
```

### Use fixtures or import from an empty landing page

```powershell
python serve_contract_api.py --demo --port 8017
```

For a blank starting page with **Import project** available, use this instead.

```powershell
python serve_contract_api.py --empty --port 8017
```

### Use data from your own project

Load previously extracted Turtle files with `--data`, or open saved versions and agent records with `--context-store`. The paths below are examples. The optional `--source-root` lets Source Explorer preview registered files under that directory.

```powershell
python serve_contract_api.py --data .tools/normalized --source-root 'C:\data\project-source' --port 8017
```

```powershell
python serve_contract_api.py --context-store .tools/my-workspace/quads --source-root 'C:\data\project-source' --port 8017
```

To follow new Git commits automatically, use the repository and monitoring settings in the orchestration guide. The local server is intended for the computer running it. [Prepare project data](../README.md#prepare-datasets-and-build-context) · [Follow changes in a local Git checkout](drift-orchestration.md) · [Configure providers](configuration.md)

## Troubleshooting

| What you see | What to check |
| --- | --- |
| The page will not open | On the server computer, try `http://127.0.0.1:8017/command-center`. Start the local server if it is off. |
| Port 8017 is already in use | Try the website first. Reuse the running server or stop it before starting another workspace on that port. |
| An import failed | Read the error. Confirm that the URL points to a public GitHub repository, that GitHub is reachable, and that the repository fits the active limits. |
| There are dots but few or no lines | Clear filters and try **Focus neighborhood**. Imported links require a supported, resolvable connection in the source. Import older workspaces again to get newer link extraction and labels. |
| The graph is difficult to read | Filter by file or name, switch off **Relationship labels**, or use **Focus neighborhood** and **Entity directory**. |
| A confidence score is missing | Use **Any confidence** and inspect the source. Some facts have no stored score. |
| A file has no preview | Check the graph, recorded path, and configured **`--source-root`**. For an external document, look for a saved excerpt. |
| The preview differs from the historical record | The preview shows the file on disk now. Check the saved version, witness, and source hash for the older record. |
| There are no agents or timeline events | Check the workspace badge. Open the recorded FinPay demo or a store with agent history. A fixture graph has no journal, and a GitHub import does not register agents. |
| Version comparison is unavailable | Check that the store has at least two published versions. |
| An old assessment shows affected agents but Overview does not | Compare the old assessment's version and checkpoint to the current ones. Overview counts active impact for current records. |
| A patch is queued and the agent has not acted | Check acknowledgment and execution for that patch. The observer demo records delivery without running the agent. |
| Timeline updates seem missing | Close the inspector, clear the event filter, return to the latest page, and select **Refresh workspace**. |
| A validation check failed | Read the validation event to see which candidate failed. The latest successful publication can stay current. |
| Evaluation numbers did not change | Evaluation shows saved research results. Check Overview, Drift Detection, or Event Timeline for current activity. |

## Read-only API reference

The optional [local API page](http://127.0.0.1:8017/docs) is useful when you need to see the data behind the site. Use the same workspace and graph in the API as you use in the UI. For an imported workspace, its API paths start with the `/projects/<id>` part of its address.

| To see | Read this route |
| --- | --- |
| Workspace summary and counts | `/graph/summary`, `/graph/statistics`, `/context/overview` |
| Nodes, evidence, and sources | `/graph/nodes`, `/node`, `/assertions`, `/workbench/sources`, `/workbench/source`, `/workbench/neighborhood` |
| Versions and comparison | `/context/version`, `/context/versions`, `/context/compare` |
| Agent profile and checkpoints | `/context/agents/{id}`, `/context/agents/{id}/snapshots` |
| Drift, patches, and events | `/context/drift`, `/context/drift/{event}`, `/context/drift/{event}/agents/{id}/remediation`, `/context/events` |
| Shape checks and saved research | `/context/validation`, `/facts/incomplete-provenance`, `/workbench/evaluation` |

For example, PowerShell can ask the FinPay workspace for Agent B's saved profile.

```powershell
Invoke-RestMethod 'http://127.0.0.1:8017/context/agents/B' | ConvertTo-Json -Depth 8
```

To try a custom read-only graph query, this example returns up to ten statements from the currently published version. With graph-only data, replace `urn:ground_truth` with a loaded graph name from `/graph/summary`.

```powershell
$body = @{
  query = 'SELECT ?subject ?predicate ?object WHERE { GRAPH <urn:ground_truth> { ?subject ?predicate ?object } } LIMIT 10'
  limit = 10
} | ConvertTo-Json

Invoke-RestMethod 'http://127.0.0.1:8017/sparql' `
  -Method Post -ContentType 'application/json' -Body $body
```

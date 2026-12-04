# Context Atlas Command Center user guide

Open the [Command Center](http://127.0.0.1:8017/command-center) in a browser on the machine running Context Atlas. The main workspace is on port **8017**. The root address `http://127.0.0.1:8017/` opens the same interface.

Context Atlas helps you answer three questions after code, requirements, or another tracked source changes. What changed? Which agents were working from the earlier information? What evidence supports asking an agent to continue, refresh, or revise its plan?

## Contents

1. [Start here](#start-here)
   - [Import a GitHub project](#import-a-github-project)
2. [Navigation and shared controls](#navigation-and-shared-controls)
3. [Overview](#1-overview)
4. [Source Explorer](#2-source-explorer)
5. [Extraction Studio](#3-extraction-studio)
6. [Knowledge Graph](#4-knowledge-graph)
7. [Evidence inspector](#the-evidence-inspector)
8. [Agent Monitoring](#5-agent-monitoring)
9. [Drift Detection](#6-drift-detection)
10. [Impact Analysis](#7-impact-analysis)
11. [Remediation Center](#8-remediation-center)
12. [Event Timeline](#9-event-timeline)
13. [Evaluation](#10-evaluation)
14. [Walk through the FinPay demonstration](#walk-through-the-finpay-demonstration)
15. [Classic Explorer](#classic-explorer)
16. [Run or reopen the website](#run-or-reopen-the-website)
17. [Troubleshooting](#troubleshooting)
18. [Read-only API reference](#read-only-api-reference)

## Start here

### Explore a recorded change in five minutes

1. Open **Overview** and check the workspace badge. The supplied versioned demo is labeled **Git demonstration**.
2. Open **Drift Detection** and select the newest assessment.
3. Select **B · Affected** in the assessment. Read the category, the agent's checkpoint version, and the **Before and after** evidence.
4. Select **Follow dependencies**. In **Impact Analysis**, choose a **Dependency path** and select a finding row or an arrow.
5. Select **Review remediation**. Read the action and **Decision evidence**, then check **Delivery**, **Acknowledgment**, and **Execution** separately.
6. Open **Source Explorer**, search for `Payment.java`, and select the matching row. Read the working-copy preview alongside the historical evidence from the selected assessment.
7. Open **Event Timeline** and inspect events such as **Version published**, **Assessment**, **Patch generated**, and **Patch delivery**.

[Open the recorded FinPay assessment](http://127.0.0.1:8017/command-center#drift?event=22&agent=B). The event number is specific to the supplied running workspace. For a different run, select an assessment from the list.

### Import a GitHub project

1. Open **Import project** in the sidebar or select **Import GitHub repo** on Overview.
2. Paste a public repository URL such as `https://github.com/owner/repository` into **Public GitHub repository URL**.
3. Select **Generate knowledge graph**. The status shows when the job is queued, fetching the default branch, extracting and validating the graph, or ready.
4. When the graph is ready, the browser opens **Knowledge Graph** for the imported project. Look for the **GitHub workspace** badge. Open **Source Explorer** to inspect indexed files or **Extraction Studio** to see saved facts.
5. Use **Recent imports** to reopen a completed graph or check a running import. An import failure reports its reason without replacing another workspace.

The importer reads the latest commit on the public repository's default branch using a shallow clone. The published context has that commit as its baseline. For newer changes, submit the repository again to create another workspace. The import indexes regular tracked files and adds deeper facts and relationships for supported formats. The import itself does not run builds, install dependencies, start agents, or call a model.

JavaScript and TypeScript links come from literal relative imports, re-exports, and require calls that resolve to tracked files. External packages, configured aliases, and computed paths are outside this resolution. Re-import a repository to add these links to a graph generated before this support was available.

Arrow names can show the imported symbols or the action recorded at the source line, such as `imports DashboardHome`, `loads styles App.css`, or `re-exports mode`. Click an arrow to read its canonical predicate and every recorded statement witness. Re-import older workspaces to record the more specific labels.

The server must be able to reach GitHub. Paste the repository homepage URL without a branch path, access token, or query string. The defaults are 5,000 entries, 120 MiB total regular files, and 8 MiB per regular file. **Import project** shows the active limits and a rejected import reports which limits were exceeded. A greenfield repository needs a first pushed commit with tracked files. For a local project without a GitHub remote, use the local Git setup. [Local repository setup](drift-orchestration.md)

To increase a limit, restart the server with `--import-max-files`, `--import-max-total-mib`, or `--import-max-file-mib` and submit the repository again. For example, this starts an import-only landing workspace with room for a larger Git tree. Use the same project import directory to keep access to existing imports.

```powershell
python serve_contract_api.py --empty --port 8017 --import-max-files 12000 --import-max-total-mib 550 --import-max-file-mib 100
```

If the excess size comes from a tracked virtual environment or generated build output, remove those entries from the branch you intend to import and add appropriate ignore rules. The importer reads the files tracked in the remote commit. Updating ignore rules alone does not remove files already tracked.

### Vocabulary you will see

| Term | What it means |
| --- | --- |
| Source artifact | A file or document used as evidence. Examples include Java code, an XML service definition, a workflow, a policy, or a contract. |
| Graph entity or node | A thing the system identified, such as an agent, service, task, class, document, or business concept. |
| Relationship or edge | A stored directional link between two entities. For example, a task can depend on a service. |
| RDF statement or triple | A record with a subject, predicate, and object. It reads as thing, relationship or property, then target or value. For example, `checkout dependsOn processPayment`. An object can also be a value such as text, a number, or a timestamp. |
| Named graph or partition | A labeled collection of statements. It groups records by source, publication, or checkpoint. |
| Context version | A published snapshot of shared project information. A Git-backed version commonly begins with `git-`. |
| Agent checkpoint | A saved record of the context one agent could use at a particular point in time. Two agents can have different checkpoints for the same published version. |
| Context drift | A relevant mismatch between what an agent was using and what the project currently records. An unrelated change may leave the agent unaffected. |
| Assessment | A recorded comparison of agent checkpoints against a published version. It includes an outcome for each evaluated agent. |
| Provenance | Information about the source, extractor, and location behind a stored fact. |
| Statement witness | Evidence attached to one particular statement. A witness can cite a source file, page, line, model, or timestamp. |
| Context patch | A version-linked record that describes the proposed context update and reasoning for one agent. |
| SHACL | A set of rules that checks the shape and required fields of RDF data. A shape check and a review of business correctness answer different questions. |

### Choose the right workspace

Read the badge at the top of the site before interpreting the numbers.

| Badge | What you can inspect |
| --- | --- |
| **Git demonstration** | A versioned demonstration store containing records produced by a controlled Git workflow. The supplied FinPay run has three observer profiles, two published versions, and an audit journal. |
| **Fixture demo** | Curated RDF sample data for browsing the graph. Agent registration, assessments, patches, and event history are unavailable in this mode. |
| **Local graph** | Extracted graphs opened from local Turtle files. Source and graph views work for the loaded partitions. Agent and version history require a versioned store. |
| **Recorded workspace** | A connected context registry and event journal. The available activity depends on what that workspace has recorded. |
| **GitHub workspace** | The published structural graph for a public repository import. It starts with its own version and event journal. Agent profiles require separate registration. |
| **Connecting** or **Store unavailable** | The browser is loading data or could not reach the store. Use **Refresh workspace** and check the address if the state persists. |
| **Offline evidence** in Evaluation | Published test and benchmark artifacts bundled with the project. The other views read data from your current workspace. |

Green highlights some healthy or completed states. Amber flags caution, a demonstration, or an affected or deferred result. Red highlights severe conditions or errors. The text label gives the precise meaning. Graph colors group entity types and have their own legend.

## Navigation and shared controls

- **Context Atlas** in the upper-left corner opens **Overview**.
- **Toggle navigation** collapses or expands the sidebar on desktop. On a small screen, it opens the navigation panel. After choosing a destination on a phone, the panel closes so you can read the page.
- The top breadcrumb shows your current section.
- **Refresh workspace** reloads data for the active view. It reads existing records. Running extraction, registering an agent, or creating an assessment happens through the configured backend workflow.
- Browser **Back** and **Forward** return to previous section links. Several views keep submitted filters or selections in the address after `#`, which lets you bookmark a filtered view or direct assessment link. Some temporary choices, such as graph zoom, are session interactions.
- Clickable rows open a linked view or an evidence inspector. Read the selected row's subtitle for the source path, version, outcome, or event time.
- Use **Tab** to reach navigation, buttons, search fields, and expandable sections. Use **Enter** to activate links, **Enter** or **Space** for buttons, and **Esc** or the **Close inspector** button to close the evidence dialog. Open **Entity directory** for a keyboard- and touch-friendly alternative to selecting points on the canvas.
- A connected registry provides an event feed. **Overview** and **Event Timeline** can refresh when an event arrives and the evidence inspector is closed. Use **Refresh workspace** to reload the view you are currently inspecting.
- An em dash indicates a value was unavailable for that record or view. A displayed zero is a count or score. Read the workspace badge and selected graph before interpreting either.

## 1. Overview

[Open Overview](http://127.0.0.1:8017/command-center#overview).

### Summary cards

| Card | How to read it | Where it leads |
| --- | --- | --- |
| **Context version** | The currently published shared graph version. A short Git-based identifier fits the card. **Unversioned** means the graph has no published version attached. | **Drift Detection** |
| **Graph entities** | Count of identified objects in the current graph scope. The count can exceed the number drawn in the preview. | **Knowledge Graph** |
| **Registered agents** | Count of profiles recorded in the workspace. This number describes registration. Check recorded events or execution receipts for agent activity. | **Agent Monitoring** |
| **Affected agents** | Number flagged **Affected** whose current checkpoint matches the recorded assessment for the current version. A recent historical assessment can remain visible after this count changes. | **Impact Analysis** |

### Panels and what they open

- **Connected context** shows a compact graph preview. Select a node for entity evidence or an arrow for relationship evidence. **Open graph** and **Inspect knowledge graph** open the full graph controls. The counts next to the preview describe that preview.
- **Latest assessment** lists the most relevant recent recorded assessment and each agent's recommended action. Select an agent row to open **Remediation Center** with the same assessment and agent. **Drift history** opens the full assessment list.
- **Recent activity** shows up to four recent journal entries. Select a row to inspect its record. With graph-only data, this panel can list loaded graph partitions in place of journal activity. **Timeline** opens the event history.
- **Agent status** previews up to four registered profiles. Rows identify an affected agent, show its checkpoint version, or indicate that no checkpoint exists. **View agents** opens the full panel.
- **Context and extraction** shows the relationship count, number of available named graphs, the latest recorded extraction or publication-related event, and up to three version links. **Inspect latest extraction event** opens the corresponding record. Select a version row to open that exact historical graph.

If an extraction or validation attempt failed, check its event and compare its commit with the version shown on **Overview**. A candidate can fail while an earlier version remains published.

## 2. Source Explorer

[Open Source Explorer](http://127.0.0.1:8017/command-center#sources).

### Find and open a source

1. Type a file name, path fragment, extension, or source URL into **Find a source**. Try `Payment.java`, `services.xml`, or `.yaml` in an appropriate workspace. The search matches text within the recorded source reference.
2. Choose a **Context graph**. Use **Current context** for the current scope, a named source graph to restrict the search, or a version to look back in time.
3. Select **Find sources**. Leaving the search field empty lists indexed sources in the selected graph.
4. Select a row under **Indexed artifacts**. Each row shows the file or artifact name, its inferred source kind, and the full recorded path or URL. If several files share a name, use the path to distinguish them.
5. Use **Next** and **Previous** when available. The site requests 40 source records per page.

The source list comes from references in the selected graph. To see a locally stored file in this list, first load the extracted graph that records it.

### Read the source evidence panel

| Display | What it contains |
| --- | --- |
| **Source reference** | The original recorded file identifier or URL. A `file:///` identifier can represent a path relative to the configured source root. |
| **Working-copy preview** | Up to 48,000 bytes of compatible local text when the server has a matching file under its configured source root. It shows the current file on disk. Use recorded versions, hashes, and witnesses to investigate what the earlier extraction saw. |
| **Recorded excerpt** | Text stored in the graph by a source reader, when available. The preview is limited to 4,000 characters. It can be the primary evidence available for externally sourced material. |
| **Download local document** | Appears for an indexed PDF or DOCX available under the configured source root. Open the download in your document viewer. |
| **Linked entities** | Up to 40 records associated with the source in this graph. Select an entity to open its inspector and follow its statement witnesses. |

Possible entries include Java and Groovy files, XML definitions, Airflow Python files, CI/CD YAML, Markdown, PDF and DOCX documents, contract records, and filing references. A source kind is a display label inferred from its recorded path or URL. Use its actual evidence to confirm which extractor processed it.

A working-copy preview requires `--source-root`, a compatible registered file, and a path that resolves inside that directory. Supported text extensions include `.java`, `.groovy`, `.xml`, `.py`, `.yaml`, `.yml`, `.md`, `.txt`, `.gradle`, `.ftl`, `.json`, and `.adoc`. PDF and DOCX files use the document download. For external records, inspect stored excerpts, locations, and identifiers when they are available. The website uses saved evidence when you open a remote source reference.

## 3. Extraction Studio

[Open Extraction Studio](http://127.0.0.1:8017/command-center#extraction).

### Understand the two extraction methods

- **Structural · deterministic** reads explicit definitions through parsers and fixed rules. Examples include declared services, XML definitions, source types, and workflow dependencies.
- **Semantic · model-assisted** represents business meaning inferred from source text or code summaries. Examples include candidate rules, concepts, and semantic relationships. Use recorded evidence and support status to understand how a claim was handled.

Use **Browse structural entities** or **Browse semantic entities** as a shortcut. They open a prefiltered view. If a structural-only workspace returns no results for semantic entities, return to **Both methods** or choose a partition that contains semantic data.

### Filter the results

| Control | How to use it |
| --- | --- |
| **Search** | Enter part of an entity label. Try a service name, policy title, or concept. |
| **Method** | Choose **Both methods**, **Structural · deterministic**, or **Semantic · model-assisted**. Both methods is the broadest view and can include entities with no recorded method tag. |
| **Minimum confidence** | Choose **Any confidence**, **60% or higher**, or **85% or higher**. Applying a threshold excludes entities with missing scores and entities below that threshold. |
| **Context graph** | Restrict the results to the current scope, a named partition, or a historical graph. |
| **Apply filters** | Submit and load the result. Clear the search and choose the broadest filter options to start over. |

### Inspect the results

- **Extracted entities** lists Entity, Type, Method, and Confidence. Select the entity button to open the inspector. Confidence is the score stored for that entity or assertion. Read it with the evidence and the extraction method.
- **Visible relationships** shows up to the first 25 returned arrows. Both entities at the ends of a relationship must be in the current result. Select a relationship to inspect its own statement witnesses.
- **Named graph partitions** lists the available graphs and their stored RDF statement counts. Select a partition to filter the studio. Statement counts include evidence and metadata and can be larger than the visible entity count.
- A **bounded result** means the store has more rows than the view can display. Narrow by graph, type of extraction, confidence, or a more specific label.

A candidate semantic relationship can be retained in backend evidence without becoming an asserted, visible graph relationship. Follow the witness and its **Support type** or **Bridge status** where available. The studio browses saved extraction output. Use the existing extraction commands to populate it. [Extraction and dataset preparation](../README.md#prepare-datasets-and-build-context).

## 4. Knowledge Graph

[Open Knowledge Graph](http://127.0.0.1:8017/command-center#graph).

Read an arrow from **From** to **To**. For example, `checkout → dependsOn → processPayment` describes checkout's dependency on the service. Select the arrow for the exact predicate, target, and partition.

### Move around the canvas

| Control or gesture | What it does |
| --- | --- |
| Drag empty canvas space | Pan the graph without moving individual entities. |
| Drag a node | Reposition it in the current drawing. This is a visual interaction. |
| **Zoom in** and **Zoom out** | Adjust the camera scale. You can use the canvas zoom gesture supported by your browser and device as well. |
| **Fit graph** | Reframe the entities currently displayed. Use it after panning or zooming. |
| **Relationship labels** | Show or hide arrow names. Labels start on. Hover an arrow to read the full source, relationship, and target, or select it to open the evidence inspector. |
| **Show isolated nodes** | Show entities with no visible links. The canvas starts with connected entities when relationships exist. All matching entities remain in the directory, and the graph summary shows how many isolated entities are hidden. |
| **Focus on related neighbors** and **Focus neighborhood** | Pick a node from the selector and show its nearby recorded connections. In a broad view, the server looks up directly connected incoming and outgoing edges in the selected graph. With search, method, confidence, or source filters active, focus uses the result already in view. |
| **Reset focus** | Restore the result of the current filters from before neighborhood focus. To clear filters, adjust the form and apply it again. |
| **Entity directory** | Expand the accessible table of entities in the current view. Select a named entity to open its inspector. Use this when the canvas is dense, when the labels are small, or when navigating by keyboard. |

Blue groups code and data, green groups workflows, purple groups business and documents, and amber groups agents. A dashed node outline can indicate a model-extracted entity. Use the inspector for the entity's recorded type, extraction method, and provenance.

### Filter the graph

1. Enter all or part of an entity name in **Search**.
2. In **Graph**, choose **Current context**, a named source partition, or a published version. Checkpoint graphs open from **Agent Monitoring**.
3. Set **Method** and **Confidence** if needed. The choices follow the same rules as Extraction Studio.
4. Enter a path fragment or source URL in **Source** to find entities with matching provenance or definitions. For example, enter `Payment.java`.
5. Select **Apply filters** and read the counts below the canvas. Select individual nodes or arrows for evidence.

Selecting **Current context** uses the published combined graph when a version is present. With loaded graph-only data, it browses the available canonical source partitions. A historical graph is a narrower selection. The **Sources**, **Extraction**, and **Graph** pages may offer partitions such as **OFBiz structure**, **OFBiz semantics**, **Airflow workflows**, **CI/CD**, **Enterprise documents**, **CUAD contracts**, **SEC filings**, and **Cross-source links**, depending on the loaded data.

The general graph query is capped at 300 node rows and 1,200 relationship rows. One entity may occupy more than one node row when it belongs to multiple graphs or types, so the displayed entity count can be lower. An unfiltered neighborhood lookup considers up to 60 connected relationship rows. A **Bounded view** message identifies truncation. Narrow a large graph or use a focused neighborhood when a particular relationship is hard to find.

## The evidence inspector

The same right-side dialog opens from source-linked entities, extracted entities, graph nodes and arrows, checkpoint rows, drift findings, and event rows. The contents change based on what you selected.

### For an entity

- **Entity type** identifies the kind of thing in the graph.
- **Extraction method** describes where the entity came from when that metadata was captured.
- **Recorded confidence** gives the stored numerical score. **Unrecorded** means the source graph has no score for that field.
- **Source**, **Source location**, and **Graph** identify the selected scope and the available citation.
- **Find in graph** opens the entity's neighborhood in Knowledge Graph. **Open source** opens Source Explorer when a source reference exists.
- **Statement witnesses** lists assertions about the entity. Choose one for the metadata that supports that precise assertion.

### For a relationship

- **From**, **To**, **Relationship**, and **Graph** show what was recorded and where.
- **Inspect source entity** and **Inspect target entity** open the two ends. Here, “source entity” means the start of the arrow. The source file or document is listed in the witness.
- Choose a statement witness to read its location and extraction metadata. A missing witness means the selected graph did not return statement-level evidence for that exact arrow.
- In Impact Analysis, an arrow can also show the traversal direction recorded for the selected finding. See [how to read paths](#7-impact-analysis).

### For a statement witness

| Field | How to interpret it |
| --- | --- |
| **Object** | The entity or value recorded by the statement. |
| **Support type** | How the extractor categorized the available support. The canonical semantic path uses labels such as **DIRECT**, **INDIRECT**, **SYNTHETIC**, and **UNRESOLVED**. Review the cited source before relying on a claim. |
| **Bridge status** | The recorded status of a cross-source relationship, when one exists. |
| **Confidence** and **Original confidence** | The stored final and initial scores when available. They can differ after evidence checks or corroboration. |
| **Extraction method**, **Model**, and **Extractor** | The process, model identifier, or activity recorded for this statement. Parser results may have no model field. |
| **Source**, **Location**, **Page**, and **Line** | Where to look for the evidence. Location can also show a recorded section or XML path. |
| **Timestamp** | When the evidence activity was recorded. |
| **Source hash** | The source fingerprint at extraction time, if captured. Compare it with the file revision you are inspecting. |
| **Partition** | The graph storing the witness. Keep this scope when investigating a historical claim. |

**Open source** uses the partition associated with the witness. An evidence dialog can open another inspector in the same panel. Use **Close inspector** or **Esc** to return to the page. [Semantic support and corroboration details](PROBABILISTIC_EXTRACTION_REPORT.md).

## 5. Agent Monitoring

[Open Agent Monitoring](http://127.0.0.1:8017/command-center#agents).

1. Select a profile under **Registered agents**. The site opens the first available profile when you arrive without a selection.
2. Read the **Agent context** panel for its ID, role, project, assigned task, pinned version, and checkpoint coverage.
3. Use the dependency, assumption, constraint, entity, service, document, and specification entries to understand the agent's declared scope. Recognized graph identifiers appear as clickable evidence references. Some references can be absent from the selected checkpoint's graph.
4. Select a row under **Checkpoints** to see its version, captured time, statement count, and covered and missing resource counts.
5. Expand **First 25 stored facts** to read the raw record. Select **Browse checkpoint graph** to load that checkpoint into Knowledge Graph.
6. Select an **Assessment history** row to open the assessment for the same agent in Drift Detection.

### Read checkpoint status

| Status | Meaning |
| --- | --- |
| **Marked complete** | The checkpoint was recorded as complete for its declared scope. |
| **Partial** | The saved scope has limited coverage. Check the covered and missing resource counts before drawing firm conclusions. |
| **No checkpoint** | The profile exists, but it has no saved checkpoint to inspect. |

**Pinned version** is the checkpoint's version. The latest published version appears separately on **Overview**. The difference matters when an agent started work before a new context publication. Declared profile fields and actual graph evidence may have different coverage, so inspect both when the impact is unclear.

## 6. Drift Detection

[Open Drift Detection](http://127.0.0.1:8017/command-center#drift).

### Examine an agent assessment

1. Choose an item under **Assessments**. Each row gives the assessment ID, time, and affected-agent count. Use **Older** or **Latest** to move between pages when those controls are shown.
2. Select an agent outcome button. The site prefers a recorded affected agent when no agent is specified.
3. Read the agent's **Severity**, **Checkpoint version**, and **Recommendation**. The header also gives the published version assessed at that time.
4. Under **Before and after**, look for **Changed values**, **Added facts**, and **Removed facts**. A changed value pairs the previous and new statement. Select a fact or **Inspect changed entity** to see the entity and its evidence.
5. Select a row under **Recorded findings**. Its inspector can show the change kind, severity, number of dependency steps, source witnesses, and path data.
6. Use **Follow dependencies** to open Impact Analysis, or **Review remediation** to open Remediation Center for this same agent and assessment.

| Outcome | How to read it |
| --- | --- |
| **Affected** | The assessment found a relevant change for that agent. Review the findings, scope, and recommended action. |
| **Unaffected** | The assessment found no relevant impact for this agent within the evaluated scope. |
| **Indeterminate** or **Decision deferred** | The evidence was insufficient to settle the outcome or action. Check the checkpoint coverage, unresolved evidence, and severity bounds when available. |

### Interpret drift categories

| Category | Example of the kind of change it describes |
| --- | --- |
| **Code drift** | Source or a service contract changed, such as a changed return type. |
| **Specification drift** | A documented requirement, policy, or specification changed. |
| **Environment drift** | A dependency, configuration, or runtime environment changed. |
| **Coordination drift** | Parallel work overlaps or conflicts. |
| **Intent drift** | A proposed change may contradict a recorded constraint or objective. |

The **What can drift?** panel explains the categories. The selected agent's assessment shows the categories it actually recorded.

### Compare two published versions directly

1. Find **Compare context versions** lower on the Drift Detection page.
2. Choose **Before version** and **After version**. When available, the default selection places the previous publication before the latest.
3. Select **Compare versions**. The site requires two distinct published versions.
4. Review the total counts of **Added facts**, **Removed facts**, and **Changed values**. The page shows a preview of up to 12 entries per change kind.
5. For a separate historical graph view, select a version on **Overview** or use the **Graph** selector in Knowledge Graph.

A version comparison shows differences between two shared graphs. An agent assessment considers one agent's checkpoint and dependencies. Use the version comparison to understand the project change, and the selected assessment to understand its effect on an agent.


## 7. Impact Analysis

[Open Impact Analysis](http://127.0.0.1:8017/command-center#impact).

Impact Analysis shows the dependency paths the selected assessment actually recorded. It answers how an agent is connected to a changed resource.

1. Open Impact Analysis directly, or select **Follow dependencies** from Drift Detection.
2. Choose an **Assessment** and an agent. Choose the same pair you were inspecting in Drift Detection if you opened the page from the sidebar.
3. In **Dependency path**, choose **All recorded paths** to see the combined view, or choose an individual numbered finding to isolate it.
4. Select a node to see its graph evidence. Select an arrow to see the subject, predicate, object, and the traversal direction when available.
5. Select a finding row below the graph to open the original change, dependency step count, severity, and witness details.
6. Select **Review remediation** to continue with the same agent and assessment.

### Read the path correctly

- The arrows preserve the direction of the stored relationship. If the arrow reads `orders → dependsOn → checkout`, the statement says orders depends on checkout.
- The assessment can follow an incoming link to trace which agent or resource depends on a changed item. Check **Traversal direction in this finding** and the finding's raw path when investigating why a change reached a particular agent.
- **Dependency steps** is the analysis's recorded hop count. A direct relationship with a checked resource can report zero intermediate dependency hops.
- **Weak link** indicates the assessment marked the route as weak. Open **Source witnesses and recorded path** to inspect what supports it.
- **No traversable impact path is recorded** means that this view has no path to draw for the selected agent and assessment. Select **Read assessment** and review direct findings, checkpoint coverage, or uncertainty. An agent may have an outcome even when there is no path diagram.

Knowledge Graph neighborhoods answer which entities are connected. Impact Analysis answers which connections the selected assessment used.

## 8. Remediation Center

[Open Remediation Center](http://127.0.0.1:8017/command-center#remediation).

1. Select the relevant assessment and agent. From Overview, select the agent's action under **Latest assessment**. From Drift Detection or Impact Analysis, use **Review remediation**.
2. Read the action badge and explanation. If the UI shows **Decision deferred**, inspect the uncertainty and evidence before choosing an operational response.
3. Check the severity category and **Severity score**. A high score represents a more disruptive change under the recorded scoring factors. In the UI, a stored score of `0.625` displays as **62.5%**.
4. Confirm **Previous version** and **New version**. These fields identify the versions linked by the patch.
5. Read **Delivery**, **Acknowledgment**, and **Execution**. Treat each as a separate stage.
6. If the record includes a required next step, read it above **See dependency paths**. Use that button to examine the recorded dependencies again.
7. Expand the available details to see the scoring factors, context changes, and evidence.

### What the actions mean

| Action | What it asks the agent or operator to do |
| --- | --- |
| **CONTINUE** | Keep the current plan and proceed within the assessed scope. |
| **REFRESH** | Load changed context and retain the current plan. |
| **RE-BRIEF** | Review changed assumptions or constraints before continuing. |
| **RE-PLAN** | Revise the affected plan using the new context and preserve reusable work where possible. |
| **ROLLBACK** | Return the affected agent to a verified checkpoint and validate against the current context. This concerns the agent's workspace and state. |
| **RESTART** | Start the affected agent again when targeted recovery is unavailable. |
| **Decision deferred** | Gather or review further evidence before selecting a corrective action. |

### Severity and the expandable details

**Weighted severity factors** lists how much each recorded factor contributed. The configured weights assign 35% to contract or API breakage, 20% to dependency directness, 15% to criticality, and 10% each to invalidated assumptions, violated constraints, and conflicting work. The runtime can also use recorded path severity and decision evidence. Read the categorical verdict together with the weighted score.

**Severity bounds from uncertain facts** shows the recorded lower and upper estimates where missing information makes an exact result uncertain. **Version-linked context patch** opens the original patch, including its ID and available context or evidence. **Decision evidence** opens the recorded justification and inputs for the selected action. These panels appear when the underlying assessment contains the corresponding records.

### Tell recommendation, delivery, and execution apart

| Field or status | What it confirms |
| --- | --- |
| **Patch ID** | Which specific patch this panel refers to. Keep it when matching delivery and execution events. |
| **No patch** | The outcome has no linked patch. This can occur with **CONTINUE**. |
| **Queued** under Delivery | The patch was put in the delivery queue in the recorded workflow. |
| **No receipt recorded** | A patch exists and no matching delivery receipt was returned. |
| **Acknowledged** | The registry or journal recorded the agent acknowledgment for this patch. |
| **No acknowledgment recorded** | The view found no acknowledgment for the patch. Review delivery and execution independently. |
| **Execution** | The latest recorded execution state for the agent and patch. When an adapter reports execution, the record can show states such as prepared, started, succeeded, or failed. |
| **No execution recorded** | The workspace has no saved execution result for the patch. |
| **Execution error** | The failure information reported by the execution adapter, when available. |

Inspecting the panel does not apply a patch. In an observer-only run, an action can have a queued patch and no acknowledgment or execution. Use a configured agent integration to act on a patch, then verify its actual receipts in the website. [Executable remediation and approvals](REMEDIATION_EXECUTION_REPORT.md).

## 9. Event Timeline

[Open Event Timeline](http://127.0.0.1:8017/command-center#events).

1. Read from the top for the latest events on the current page. Each row gives the event kind and time, and may give the agent.
2. Choose **Event type** to filter the events on the current page. Return to **All event types** to see the complete page.
3. Use **Older events** to page backward and **Latest events** to return to the newest page. The page requests up to 30 events.
4. Select an event row to open its details. The dialog shows **Recorded at**, **Event ID**, and the commit or agent when captured.
5. Expand **Recorded event payload** to see the original saved fields. If the event is an assessment, select **Open assessment** to continue in Drift Detection.

### Common event sequences

| Investigation | Events to look for |
| --- | --- |
| What changed in the repository? | **Git change** and the associated commit, then **Extraction completed** if a candidate was produced. |
| Was the change published? | **Validation passed** and **Version published**. Inspect failures if the candidate did not progress. |
| Was an agent assessed? | **Assessment**, plus any recorded **Severity decision** or **Remediation recommended** events. |
| Was a patch produced and queued? | **Patch generated**, **Agent notification**, and **Patch delivery**, where present. Match agent and patch ID across records. |
| Did the agent acknowledge or execute the patch? | Look for acknowledgment or execution records for the same patch. Confirm the summarized status in Remediation Center. |
| How was context captured? | **Agent registered** and **Checkpoint created**, if captured by the connected registry. |
| How long did a stage take? | Inspect timing events such as **Assessment timing**, **Publication timing**, or **Notification timing** when the run recorded them. |

Event IDs identify records in the local journal. A newer ID helps establish recorded order when multiple events share a displayed timestamp. Timestamps appear in your browser's local formatting. The payload retains the recorded values.

## 10. Evaluation

[Open Evaluation](http://127.0.0.1:8017/command-center#evaluation).

This section reads the published research artifacts. The values are tied to their dataset, test environment, and recorded run. Changing the graph or selecting another agent does not change these measurements. The figures below describe the artifacts available with the supplied website.

### Summary cards

| Card | Recorded figure | Scope |
| --- | --- | --- |
| **Clean-suite passes** | **449** | Tests passed in the recorded clean Windows acceptance run. The **Acceptance test record** also shows 13 skipped, zero failures, zero errors, and the saved duration. |
| **OFBiz inventory coverage** | **4,065 of 4,065** scored declarations | Comparison against the independent reference for the included XML and Java scope. Open **Inventory limitations** for excluded or independently unscored items. |
| **CUAD excerpt accuracy** | **96%**, or **48 of 50** | Correct governing-law excerpt selections on the sampled task. Use the experimental scope when discussing broader semantic accuracy. |
| **Verified query answers** | **5 of 10** | Predefined queries answered by the strict evidence projection. The validation status is a separate result described under **Research limitations**. |

### Charts and details

- **Drift detection latency** shows test cases grouped by the number of stored graph facts. The bar shows the median time, meaning the middle observed runtime. The 95th percentile summarizes the slower end. Read the displayed number of runs next to each case before comparing them. For example, the published 500-fact workload shows about **560 ms median** and **1,802 ms** at the 95th percentile across **60 runs**.
- **Acceptance test record** identifies the commit associated with the recorded testing evidence. Open **Skipped and failing test details** for individual outcomes and reasons. A skipped test was excluded from that run, often because a required dataset or service was unavailable.
- **Benchmarked extraction** lists the number of graph statements, wall time, peak process memory, scored reference declarations, and deterministic verdict repeatability. The recorded cold OFBiz run produced **8,503,614 statements** in about **1,763 seconds** with roughly **654 MiB** peak process memory. The verdict hashes matched across **30 recorded repeats** in their tested scope.
- **Research limitations** describes the independent review still needed for open-ended business claims and real cross-source bridges, the unavailable verified SEC export, the difference between the one-model-agent live demonstration and a three-agent live trial, and the strict graph fixture's SHACL result.

A fast test run or a successful graph shape check answers a different question from business correctness. Read the benchmark scope and the limitations when presenting the results. [Research results and discussion](RESEARCH_RESULTS_AND_DISCUSSION.md) · [Known limitations](KNOWN_LIMITATIONS.md) · [Published machine-readable results](../evaluation/final-research/results.json).

## Walk through the FinPay demonstration

The supplied **Git demonstration** begins with a small repository containing `Payment.java`, an XML service definition, and a seed graph. An initial publication and agent checkpoints are created. A later Git commit changes the `processPayment` return type from `PaymentResult` to `TransactionResult`. The orchestrator publishes the updated context, assesses the observer profiles, and saves recommendations and patch events.

### Follow the change from code to agent action

1. On **Overview**, confirm **Git demonstration** and look at **Context version**. The supplied store shows **17 graph entities**, **12 relationships**, **3 registered agents**, and **2 affected agents** in the active assessment.
2. Open **Source Explorer**. Search for `Payment.java`, choose its result, and locate `TransactionResult` in the current working-copy preview. Search for `services.xml` separately to inspect the registered `processPayment` service definition.
3. Open **Drift Detection** and select the latest assessment. In **Compare context versions**, choose the previous publication under **Before version**, the current publication under **After version**, and select **Compare versions**. Review the changed and added or removed statements in the result.
4. Select **B · Affected** and read its saved checkpoint and code drift finding. Select **Follow dependencies** to see how the checkout task and module connect to the changed payment service.
5. Open **Remediation Center** for Agent B. The recorded action is **RE-PLAN**. Expand **Version-linked context patch** to see the old and new versions. In the supplied observer run, delivery is **Queued**, no acknowledgment was recorded, and no execution was recorded.
6. Switch to **C · Affected** while keeping the same assessment. The recorded action is **RE-BRIEF**. Inspect its path through the orders dependencies.
7. Switch to **A · Unaffected**. Its action is **CONTINUE**. The catalog work remains outside the recorded payment impact in this example.
8. In **Agent Monitoring**, open Agent B's checkpoint and choose **Browse checkpoint graph**. Compare that earlier agent view with **Current context** in Knowledge Graph.
9. Open **Event Timeline** and inspect **Git change**, **Version published**, **Assessment**, **Patch generated**, and **Patch delivery** when they are on the current page. If needed, page back with **Older events**. Confirm the associated commit, version, agent, and patch ID in the raw event payload.

IDs, hashes, and times vary across demonstration runs. The source and verdict examples above describe the supplied observer scenario. The optional live-agent demonstration has a different receipt trail when its model and validation complete. [Live-agent and offline walkthrough](DEMO_GUIDE.md).

## Classic Explorer

Open **Classic explorer** at the bottom of the sidebar or go to the [Classic Explorer](http://127.0.0.1:8017/dashboard). It uses the same server, graph store, and journal. Return to [the Command Center](http://127.0.0.1:8017/command-center) at any time.

| Classic feature | How to use it |
| --- | --- |
| **Find anything in the graph** | Enter part of a service, task, policy, or other entity label. |
| **Refine results** | Expand the confidence, extraction method, source graph, and source file filters. Select **Apply filters**. |
| **Source navigator** | Select a graph partition to scope the view. Source totals show stored triples. A combined version remains the current graph scope when available. |
| **Reset** | Clear the graph filters and return to the default scope. |
| **Graph** and **List** | Switch between the canvas and the same result as a list. The expandable node directory provides another way to open evidence. |
| **Zoom out**, **Zoom in**, and **Fit graph** | Change the camera or bring the visible result back into view. |
| **Auto-layout** | Toggle the graph's automatic rearrangement while exploring. |
| **Evidence inspector** | Select a node or arrow to read its technical details and source witnesses. **Focus** centers the selected node or its neighborhood. **Clear** removes the selection. |
| **Export graph** | Download the currently displayed graph payload as JSON, including its nodes, edges, filters, export time, and truncation state when applicable. Narrow a large graph before exporting a focused result. |
| **Context drift monitoring** | Browse agents, snapshots, drift, remediation, versions, and the timeline from panels on the same page. |
| **Version comparison** | Choose **Previous version** and **New version**, then select **Compare versions** or **View new version in graph**. |
| **SHACL validation** | Under **Monitoring**, select **Load validation results** to see the relevant stored validation report or request checks on the available graph data. Review the report scope because a failed candidate and a prior published version can coexist. |
| Built-in help | Expand **How this fits into context drift detection** or **What am I looking at? A quick guide** for orientation. |

The classic graph's visible count, export, and related item list reflect the filters you have applied. The classic validation panel can take longer on large datasets. [Classic dashboard details](drift-dashboard.md).

## Run or reopen the website

Skip these commands while the website on port 8017 is already working. Run commands from the repository root in a PowerShell terminal using the environment with the project's requirements installed. [Installation and dataset preparation](../README.md#install).

### Reopen the existing versioned demonstration

After stopping its previous server process, start the existing store with its original source directory.

```powershell
$env:PYTHONPATH = 'src'
python serve_contract_api.py --context-store .tools/command-center-demo/quads --source-root .tools/command-center-demo/source --demo-context --port 8017
```

Leave the terminal running while you use the site. If you started it in that terminal, use **Ctrl+C** there to stop it. Reopening the same store keeps its recorded version history and agent checkpoints. Open the [Command Center](http://127.0.0.1:8017/command-center).

### Create a fresh FinPay demonstration

Choose a new output directory. The demo script requires a directory that does not already exist. This creates a separate Git repository and graph store.

```powershell
$env:PYTHONPATH = 'src'
$demo = ".tools/command-center-demo-" + (Get-Date -Format 'yyyyMMdd-HHmmss')
python scripts/demo_drift_orchestration.py --out $demo
python serve_contract_api.py --context-store "$demo/quads" --source-root "$demo/source" --demo-context --port 8017
```

The first command produces the project changes and assessment records. The second starts the website. The `--demo-context` flag labels the opened store as demonstration data.

### Use the graph fixtures

After freeing port 8017, start the graph samples with their own mode.

```powershell
python serve_contract_api.py --demo --port 8017
```

Use this for Source Explorer, Extraction Studio, and Knowledge Graph practice. For comparisons, affected agents, and remediation events, reopen the versioned demo instead.

### Use extracted data or your own context store

Use one of the following forms. The path strings are examples to replace with your actual directories.

```powershell
python serve_contract_api.py --data .tools/normalized --source-root 'C:\data\project-source' --port 8017
```

```powershell
python serve_contract_api.py --context-store .tools/my-workspace/quads --source-root 'C:\data\project-source' --port 8017
```

- **`--data`** reads recognized Turtle files in a directory. To validate the prepared dataset before serving it, follow the documented extraction and SHACL commands.
- **`--context-store`** opens saved graphs, versions, registered agents, and available journal history. Omit **`--demo-context`** for your own recorded workspace.
- **`--source-root`** is optional. Set it to the directory relative to which your indexed source paths were recorded if you want local previews and document downloads.
- To publish subsequent Git changes automatically, configure the optional orchestrator and monitoring interval as documented for a versioned store. An operator can also trigger a committed revision through the configured local workflow. The Command Center inspects the resulting records.
- Use the loopback address on the machine running the service. The supplied local server trusts the local operator and may show files and evidence from the registered source root.

[Prepare your datasets](../README.md#prepare-datasets-and-build-context) · [Orchestrate committed changes](drift-orchestration.md) · [Configuration and providers](configuration.md).

## Troubleshooting

| What you see | What to check |
| --- | --- |
| **Connection refused** | Open `http://127.0.0.1:8017/command-center` on the server machine. Start or reopen the server on that port if it stopped. |
| Starting the server reports that port 8017 is in use | Check the address in your browser first. If a Context Atlas server is already listening, reuse it or stop that process before starting a different workspace on 8017. |
| **Store unavailable** | Select **Refresh workspace**. If it persists, open the local graph summary to confirm the API is running. Check the server logs for an invalid data path or store error. |
| The graph is empty | Verify the workspace mode, graph selector, and applied filters. Clear search and source filters and choose **Both methods** and **Any confidence**. Load the expected Turtle partitions or open the versioned demo if the store itself has no data. |
| I can see an entity but no arrows | The other end may have been filtered out. Clear the search and try **Focus neighborhood**, or change graph scope. Cross-source edges can be stored in a separate partition. |
| The graph has too many nodes | Filter by graph, source, method, or label. Turn off **Relationship labels** if text overlaps. Use **Entity directory** and **Focus neighborhood** to work with one entity at a time. |
| A node's confidence is blank | The selected record lacks a score. Use **Any confidence** to include it and inspect its provenance. |
| Full source content is unavailable | Check the exact registered source reference, selected graph, configured **`--source-root`**, and whether a matching supported file exists underneath it. For a remote artifact, look for a stored excerpt or location. |
| The source preview differs from a historical finding | The local preview is the current working copy. Inspect the relevant historical graph, witness location, source hash, and before/after statements for that earlier version. |
| No agents, assessments, or journal entries appear | Check whether the badge says **Fixture demo** or **Local graph**. Open the versioned Git demonstration or a store that contains the required records. |
| I can only select one context version | Comparison needs two published versions. Ensure both runs published successfully and that you opened the correct saved store. |
| An old assessment shows drift but Overview shows no active impact | Open the assessment and compare its published version and agent checkpoint with the current records. The Overview count is tied to current matching evidence. |
| An affected agent has no path diagram | Open **Recorded findings** in Drift Detection and inspect whether the assessment captured direct changes, a partial checkpoint, or another form of evidence without a drawable path. |
| A patch was queued but the agent did not apply it | Confirm the workspace mode, then inspect acknowledgment and execution. The observer demo does not run agent remediation. In a configured agent workspace, inspect the delivery adapter and the journal for the same patch ID. |
| No new timeline updates appear | Check whether you have a connected registry, close the inspector, and use **Refresh workspace**. If you are on an older page or using an event-type filter, return to **Latest events** or clear the filter. |
| The Evaluation numbers are unchanged after a new assessment | Open the relevant assessment or event for runtime data. Evaluation displays published offline evidence. |
| A report says validation failed | Inspect which source or candidate was validated. Compare the failed event with the current publication and its commit. An earlier version can remain available for investigation. |

[Check the local graph summary](http://127.0.0.1:8017/graph/summary).

## Read-only API reference

The website and the API share the local server. Use the [interactive API documentation](http://127.0.0.1:8017/docs) to inspect responses directly. You can open the read endpoints below in the browser when the right workspace is connected.

| What you want to inspect | Local endpoint |
| --- | --- |
| Graph partitions and whether monitoring is connected | `GET /graph/summary` |
| Runtime entity and relationship counts | `GET /graph/statistics` |
| Node and edge results, entity metadata, and witnesses | `GET /graph/nodes`, `GET /node`, `GET /assertions` |
| Indexed sources, source detail, and neighbors | `GET /workbench/sources`, `GET /workbench/source`, `GET /workbench/neighborhood` |
| Current version, version history, and comparison | `GET /context/version`, `GET /context/versions`, `GET /context/compare` |
| Overview and registered agent profile | `GET /context/overview`, `GET /context/agents/{id}` |
| Agent checkpoints | `GET /context/agents/{id}/snapshots`, `GET /context/agents/{id}/snapshots/{checkpoint}` |
| Assessment list and detail | `GET /context/drift`, `GET /context/drift/{event}` |
| Per-agent action, patch, and severity | `GET /context/drift/{event}/agents/{id}/remediation`, `GET /context/drift/{event}/agents/{id}/patch`, `GET /context/drift/{event}/agents/{id}/severity` |
| Journal history and event details | `GET /context/events`, `GET /context/events/{event}` |
| SHACL and incomplete provenance reports | `GET /context/validation`, `GET /facts/incomplete-provenance` |
| Published evaluation evidence | `GET /workbench/evaluation` |

For example, this PowerShell command reads the agent profile for Agent B from the supplied demo.

```powershell
Invoke-RestMethod 'http://127.0.0.1:8017/context/agents/B' | ConvertTo-Json -Depth 8
```

If you need a custom graph question, the local `POST /sparql` endpoint supports bounded, read-only SPARQL queries. The example below selects relationship statements from the current published graph in a versioned workspace. The `LIMIT` and request `limit` constrain the returned results.

```powershell
$body = @{
  query = 'SELECT ?subject ?predicate ?object WHERE { GRAPH <urn:ground_truth> { ?subject ?predicate ?object } } LIMIT 10'
  limit = 10
} | ConvertTo-Json

Invoke-RestMethod 'http://127.0.0.1:8017/sparql' `
  -Method Post -ContentType 'application/json' -Body $body
```

For graph-only data, choose the name of a loaded partition from `/graph/summary` and use that graph in the query. Keep the same graph scope when comparing an API response with what the website displays.

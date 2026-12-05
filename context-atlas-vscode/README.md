# Context Atlas Agents for VS Code

Run Gemini-powered coding agents from a shared task, review drift and recovery, and approve the finished edits in VS Code. This folder builds and runs independently of the existing Context Atlas project.

## Install and run

1. In desktop VS Code 1.106 or later, open **Extensions**, select **…**, then choose **Install from VSIX** and select `context-atlas-agents-0.1.8.vsix`. You can also run `code --install-extension context-atlas-agents-0.1.8.vsix`.
2. Open and trust a local project folder. In the Command Palette, run **Context Atlas Agents: Open**. It opens the Context Atlas Agents view in the right sidebar alongside Codex. If you have moved the view, the command focuses it in its current location.
3. Under **Gemini setup**, click **Enter Gemini API key**. In the password box that appears at the top of VS Code, paste your key from Google AI Studio and press **Enter**. The sidebar will display **Gemini API key saved.** Click **Choose Gemini model** and select an available model. The extension probes structured output with a fixed message. VS Code saves the key in SecretStorage and remembers the model. **Context Atlas Agents: Clear Gemini API Key** removes both.
4. In **Original task**, describe the change and the behavior that must remain intact. Optionally name a new file or protect an API signature under **Optional file scope and protected API signatures**. For example, `src/scoring.js | function score(customer)` protects that exact text.
5. Click **Draft plan**. The extension automatically inventories the open project. Confirm sending the task and file names to Gemini for planning. Review the tasks, file choices, dependencies, and acceptance criteria. To change them, revise your task and draft a new plan.
6. Click **Approve and run** when satisfied. Approval covers the source files listed in the plan and the drafts produced from them. The extension checks each draft and sends corrective prompts when evidence supports a targeted action.
7. Review **Conflicts and actions**. Use **Inspect corrective instructions** to see the original task and the corrective instruction sent to each affected agent. **Export run log** saves a JSON Lines record with evidence categories, file paths, scores, and actions. Source contents and API keys are excluded from that export.
8. Open each file’s native **Diff**. Review any remaining intent concerns against the original task and record your resolution where appropriate. **Apply reviewed changes** asks for final approval and checks the file versions again. Save modified editor buffers after reviewing the applied results. Run project tests yourself and record the outcome in the extension.

## Connect the website and extension

1. Run the local Context Atlas website, then import your GitHub repository or open its versioned store.
2. In that workspace, open **Extension Analytics**, click **Create VS Code connection code**, and copy it.
3. Open the same project's folder in VS Code. In **Context Atlas Agents**, click **Add website connection** below Gemini setup. Paste the code in the box at the top of VS Code and press Enter. The Command Palette also has **Context Atlas Agents: Add Website Connection**.
4. Draft and approve a task. Before each agent request the extension asks the paired workspace for a bounded set of graph facts for that agent's planned paths. It checks for changed facts while the task runs. Use **Extension Analytics** to watch agent states, conflicts, and corrective actions as the events arrive.

The local website receives run metadata, severity, graph versions, conflict categories, and actions. When you approve a plan with **Show agent roles and assignments on the paired local dashboard** enabled, it also receives the displayed role and assignment descriptions plus dependency IDs and file counts. Leave that option unchecked for a run that should only share operational telemetry. Source files, the Gemini key, and raw model requests stay out of the website feed.

**Extension Analytics** shows latest and peak severity for each agent, recovery actions, and grouped timelines you can filter by agent and run. Older runs can show only the details the extension recorded at the time. The graph context is shared with Gemini when you approve the run. The site supplies up to 48 facts per request from an immutable graph snapshot. Pairing codes expire in 24 hours or when the website server restarts.

### What the actions do

| Action | Effect |
| --- | --- |
| Continue | Accept the proposal when the checks find no conflict. |
| RE-BRIEF | Send current facts or a cited intent concern to the affected agent and keep its plan. |
| RE-PLAN | Request revised steps after a confirmed, more significant change, while retaining valid draft work. |
| ROLLBACK | Restore a verified checkpoint from extension storage and send the agent a correction based on current facts. |
| TERMINATE | Stop the affected agent after repeated failed recovery or unavailable rollback. Pause its dependents and keep the audit trail. |

Severity uses the original six weights. Confirmed drift below 0.60 triggers RE-BRIEF, from 0.60 to below 0.85 triggers RE-PLAN, and at or above 0.85 triggers draft rollback. An uncertain Gemini review can prompt a bounded clarification. It cannot authorize rollback or termination. A final unresolved concern blocks Apply until you record a resolution or run a revised task.

## Build and verify

From this folder, use Node.js 22 or newer. Packaging downloads the pinned official VS Code packaging tool. VS Code is required for the extension integration check.

```powershell
npm.cmd test
npm.cmd run test:vscode
npm.cmd run package
```

For a live Gemini smoke test, set `GEMINI_API_KEY` and `GEMINI_MODEL` in the local environment and run `npm.cmd run demo:live`. This sends only the included synthetic task and files to Gemini. The harness creates a temporary workspace and changes the retry policy mid-run. It writes a report containing actual before/after proposals and corrective request payloads. The demo exits unsuccessfully if the output does not adapt to the new policy. API availability, quotas, and model output can affect this test.

## Current boundaries

- An agent is a Gemini-backed task session created by this extension. The extension has no visibility into Copilot’s sessions.
- The planner can see up to 5,000 candidate file names. Dependencies, build output, binary formats, and likely secret paths are excluded. A run can use up to 32 planned paths, 48 KB per UTF-8 text file, and 240 KB per snapshot. New files require an existing parent folder. Deletes and renames are excluded. Protected signature checks verify exact text.
- Approving a path includes changes to that file during the active run. Likely credential files and recognizable key patterns are excluded. Review the selected files before sending them. Checkpoints can contain project drafts and are stored locally in VS Code’s extension storage. Exported event logs can still include file names.
- Runs execute in the active VS Code session. Saved logs can be reopened for export after restarting VS Code. A run interrupted by shutdown needs a new run. If an external edit invalidates an already accepted draft, start a fresh run before applying.
- Git history and previously saved project work are outside agent rollback. Apply uses VS Code’s native edits. A failure involving a file creation may leave a partial editor operation, which can be inspected before retrying. The extension does not execute generated code or project tests.
- The reviewer is probabilistic. Confirmed path, version, and protected-text checks are deterministic. Review the final diff and run the project’s tests to establish correctness.

If Google returns HTTP 404 for a selected model, the sidebar names that model and the picker offers other available text models. Select another model and let it pass the structured-output check before starting a run. A 404 when listing models is displayed separately from a model-specific 404.

HTTP 429 means Gemini throttled the request or hit a quota. The extension honors short retry delays, displays longer delays, and stops retrying when Gemini identifies a daily or zero-quota limit. Check the model's quota in [Google AI Studio Rate limits](https://aistudio.google.com/rate-limit).

The model picker shows separate statuses while fetching the model list, waiting for your selection at the top of VS Code, and testing access to the selected model. Fetching times out after 12 seconds and testing after 20 seconds. Choose **Cancel model check** or press **Esc** while the picker is open to exit setup.

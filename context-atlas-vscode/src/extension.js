"use strict";

const vscode = require("vscode");
const fs = require("node:fs/promises");
const {appendFileSync} = require("node:fs");
const path = require("node:path");
const {randomBytes} = require("node:crypto");
const {Gemini, GeminiHttpError} = require("./provider");
const {Run, validPath} = require("./engine");
const {applyApproved, checkContents, readApproved, samePath} = require("./workspace");
const {decodeConnection, WebsiteBridge} = require("./website");

const namespace = "contextAtlasAgents";
const apiSecret = namespace + ".geminiKey";
const modelPreference = namespace + ".geminiModel";
const websiteSecret = namespace + ".websiteConnection";
const viewId = namespace + ".sidebar";
const scheme = "context-atlas-draft";
const maximumRunsInView = 500;

async function activate(context) {
  let view;
  let run;
  let directory;
  let root;
  let hasKey = Boolean(await context.secrets.get(apiSecret));
  let currentModel = hasKey ? context.globalState.get(modelPreference) : undefined;
  let website = null;
  let websiteStatus = "Standalone mode. Pair to use the project graph.";
  const savedWebsite = await context.secrets.get(websiteSecret);
  if (savedWebsite) {
    try { website = connectWebsite(decodeConnection(savedWebsite)); websiteStatus = "Saved website pairing."; }
    catch { await context.secrets.delete(websiteSecret); }
  }
  let choosingModel = false;
  let modelChoice;
  let modelStage;
  let modelError;
  let busy = false;
  let applying = false;
  const previews = new Map();
  const provider = vscode.workspace.registerTextDocumentContentProvider(scheme, {
    provideTextDocumentContent(uri) { return previews.get(uri.toString()) || ""; }
  });

  function requireTrust() {
    if (!vscode.workspace.isTrusted) throw Error("Trust this workspace to start an agent run.");
  }

  async function report(operation) {
    try { return await operation(); }
    catch (error) { vscode.window.showErrorMessage(error.message); }
  }

  function connectWebsite(connection) {
    return new WebsiteBridge(connection, status => { websiteStatus = status; publish(); });
  }

  async function pairWebsite() {
    if (busy || applying) return;
    const value = await vscode.window.showInputBox({title: "Context Atlas Agents · Add website connection",
      prompt: "Paste the code from Extension Analytics on your project's website and press Enter.",
      placeHolder: "Paste website connection code here", password: true, ignoreFocusOut: true});
    if (!value) return;
    const connectionCode = value.trim();
    const next = connectWebsite(decodeConnection(connectionCode));
    await next.graph([]);
    await context.secrets.store(websiteSecret, connectionCode);
    website?.close();
    website = next;
    publish();
    vscode.window.showInformationMessage("Context Atlas website connected.");
  }

  async function disconnectWebsite() {
    if (busy || applying) return;
    website?.close();
    website = null;
    await context.secrets.delete(websiteSecret);
    websiteStatus = "Standalone mode. Pair to use the project graph.";
    publish();
  }

  async function setKey() {
    if (busy || applying || choosingModel) return;
    const value = await vscode.window.showInputBox({title: "Context Atlas Agents · Gemini API key",
      prompt: "Paste your key from Google AI Studio into this box and press Enter to save it.",
      placeHolder: "Paste Gemini API key here", password: true, ignoreFocusOut: true,
      validateInput: key => key.trim() ? undefined : "Enter the Gemini API key."});
    if (!value) return;
    await context.secrets.store(apiSecret, value.trim());
    hasKey = true;
    currentModel = undefined;
    modelError = undefined;
    await context.globalState.update(modelPreference, undefined);
    publish();
    vscode.window.showInformationMessage("Gemini API key saved. Choose a model in Context Atlas Agents.");
  }

  async function chooseModel() {
    requireTrust();
    if (choosingModel || busy || applying) return;
    choosingModel = true;
    const cancellation = new vscode.CancellationTokenSource();
    const abort = new AbortController();
    const subscription = cancellation.token.onCancellationRequested(() => abort.abort());
    modelChoice = cancellation;
    modelStage = "Fetching models from Gemini…";
    modelError = undefined;
    publish();
    try {
      const key = await context.secrets.get(apiSecret);
      if (!key) throw Error("Set the Gemini API key first.");
      const client = new Gemini(key);
      let models = await client.models(AbortSignal.any([abort.signal, AbortSignal.timeout(12_000)]));
      if (!models.length) throw Error("This Gemini key has no supported text models.");
      let unavailable;
      while (models.length) {
        modelStage = "Choose a model in the picker at the top of VS Code.";
        publish();
        const chosen = await vscode.window.showQuickPick(models, {title: "Choose a Gemini model",
          placeHolder: unavailable ? unavailable + " was unavailable. Choose another model." : "Select a text model"},
        cancellation.token);
        if (!chosen || cancellation.token.isCancellationRequested) return;
        client.model = chosen;
        try {
          modelStage = "Checking access to " + chosen + "…";
          publish();
          const probe = await client.generate("probe", {}, AbortSignal.any([abort.signal, AbortSignal.timeout(20_000)]));
          abort.signal.throwIfAborted();
          if (!probe.ready) throw Error("The model did not pass the structured output check.");
        } catch (error) {
          if (!(error instanceof GeminiHttpError) || error.status !== 404) throw error;
          await modelFailed(error, chosen);
          models = models.filter(model => model !== chosen);
          unavailable = chosen;
          continue;
        }
        currentModel = chosen;
        modelError = undefined;
        await context.globalState.update(modelPreference, chosen);
        return;
      }
    } catch (error) {
      if (cancellation.token.isCancellationRequested) return;
      const timedOut = error.name === "TimeoutError" || error.cause?.name === "TimeoutError";
      modelError = timedOut ? "Gemini did not respond in time. Check your connection, then try again." : error.message;
      throw Error(modelError);
    } finally {
      subscription.dispose();
      cancellation.dispose();
      modelChoice = undefined;
      modelStage = undefined;
      choosingModel = false;
      publish();
    }
  }

  async function modelFailed(error, requestedModel) {
    if (!(error instanceof GeminiHttpError) || ![404, 429].includes(error.status)) return;
    modelError = error.message;
    if (error.status === 404 && requestedModel && currentModel === requestedModel) {
      currentModel = undefined;
      await context.globalState.update(modelPreference, undefined);
    }
    publish();
  }

  function publish() {
    if (!view) return;
    view.webview.postMessage({type: "state", hasKey, model: currentModel, modelError, modelStage, choosingModel, busy, applying,
      websiteStatus, websitePaired: Boolean(website), run: run && {
      state: run.state, plan: run.plan, paired: Boolean(run.website),
      agents: run.agents.map(({id, state, repairs, steps, error}) => ({id, state, repairs, steps, error})),
      stale: run.stale, canApply: run.canApply, manualTests: run.manualTests,
      edits: [...run.accepted.values()].map(({path: relative, agent}) => ({path: relative, agent})),
      findings: run.semanticFindings, events: run.events.slice(-maximumRunsInView)
    }});
  }

  const dirty = absolute => vscode.workspace.textDocuments.some(doc => doc.isDirty &&
    doc.uri.scheme === "file" && samePath(doc.uri.fsPath, absolute));

  async function plan(task, newPathsText, rulesText) {
    requireTrust();
    if (busy || applying || choosingModel) return;
    busy = true;
    publish();
    try {
      const key = await context.secrets.get(apiSecret);
      if (!key || !currentModel) throw Error("Set a Gemini key and choose a model.");
      if (!task.trim() || task.length > 12_000) throw Error("Enter a task of up to 12,000 characters.");
      checkContents(task);
      if (task.includes(key)) throw Error("Remove the Gemini API key from the task.");
      const folders = (vscode.workspace.workspaceFolders || []).filter(folder => folder.uri.scheme === "file");
      if (!folders.length) throw Error("Open a local project folder.");
      const folder = folders.length === 1 ? folders[0] : (await vscode.window.showQuickPick(
        folders.map(folder => ({label: folder.name, description: folder.uri.fsPath, folder})),
        {title: "Choose the workspace for this run"}))?.folder;
      if (!folder) return;
      const files = await vscode.workspace.findFiles(new vscode.RelativePattern(folder, "**/*"),
        "**/{node_modules,.git,.venv,dist,build,.tools,__pycache__,.next,vendor}/**", 5001);
      const readable = files.map(uri => path.relative(folder.uri.fsPath, uri.fsPath).split(path.sep).join("/"))
        .filter(relative => validPath(relative) &&
          !/\.(?:png|jpg|jpeg|gif|webp|ico|woff2?|ttf|pdf|docx?|pptx?|xlsx?|zip|gz|exe|dll|bin|sqlite3?)$/i.test(relative)).sort().slice(0, 5000);
      const existing = new Set(readable);
      const newPaths = newPathsText.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
      const contracts = rulesText.split(/\r?\n/).map(line => line.trim()).filter(Boolean).map(line => {
        const separator = line.indexOf("|");
        if (separator < 0) throw Error("Use path | exact signature for protected text.");
        return {path: line.slice(0, separator).trim(), text: line.slice(separator + 1).trim()};
      });
      const confirmedRoot = folder.uri.fsPath;
      const read = async paths => {
        const contents = await readApproved(confirmedRoot, paths, dirty);
        for (const [relative, value] of Object.entries(contents)) {
          if (!existing.has(relative) && value !== null) throw Error("A proposed new file already exists or was outside the inventory: " + relative);
          if (existing.has(relative) && value === null) throw Error("A project source file disappeared: " + relative);
        }
        return contents;
      };
      const inventoryTruncated = files.length === 5001;
      const consent = await vscode.window.showWarningMessage(
        "Send the task and " + readable.length + " project file names to Google Gemini for planning? " +
          "Source contents are shared after you approve the plan." +
          (website ? " The paired local website also receives agent status and drift activity." : "") +
          (inventoryTruncated ? " The inventory is limited to the first 5,000 candidates." : ""),
        {modal: true}, "Send for planning");
      if (consent !== "Send for planning") return;
      previews.clear();
      let nextDirectory;
      const runWebsite = website;
      const next = new Run({prompt: task, scope: {readable, writable: newPaths, contracts, discover: true, inventoryTruncated},
        provider: new Gemini(key, currentModel), readFiles: read, checkDraft: checkContents, website: runWebsite,
        journal(record) {
          appendFileSync(path.join(nextDirectory, "events.jsonl"), JSON.stringify(record) + "\n", {mode: 0o600});
          runWebsite?.enqueue(record);
          queueMicrotask(publish);
        },
        async saveCheckpoint(agent, checkpoint) {
          await fs.writeFile(path.join(nextDirectory, agent + "-" + checkpoint.digest + ".json"),
            JSON.stringify(checkpoint), {mode: 0o600});
        },
        async loadCheckpoint(agent, checkpoint) {
          return JSON.parse(await fs.readFile(path.join(nextDirectory, agent + "-" + checkpoint.digest + ".json"), "utf8"));
        }});
      nextDirectory = path.join(context.globalStorageUri.fsPath, "runs", next.id);
      await fs.mkdir(nextDirectory, {recursive: true, mode: 0o700});
      directory = nextDirectory;
      root = confirmedRoot;
      run = next;
      await run.prepare();
      try { await read(run.paths); }
      catch (error) {
        run.state = "failed";
        run.event("plan_files_unavailable");
        throw error;
      }
    } catch (error) {
      if (run?.state === "planning") {
        run.state = "failed";
        run.event("planning_failed");
      }
      await modelFailed(error, run?.provider.model);
      if (run?.state !== "cancelled") throw error;
    } finally { busy = false; publish(); }
  }

  async function start(shareAssignments) {
    if (!run || busy || run.state !== "awaiting_approval") return;
    busy = true;
    publish();
    try {
      const accepted = await vscode.window.showWarningMessage(
        "Approve these assignments and share the source text from the listed files and proposed edits with Google Gemini?" +
          (run.website ? " Relevant facts from the paired knowledge graph are also included." : "") +
          (run.website && shareAssignments ? " Agent roles and assignments shown in this plan are shared with the local dashboard." : ""),
        {modal: true}, "Approve and run");
      if (accepted === "Approve and run") await run.execute({shareAssignments: Boolean(run.website && shareAssignments)});
    }
    catch (error) {
      if (run.state !== "cancelled") {
        run.state = "failed";
        run.event("run_failed");
        await modelFailed(error, run.provider.model);
        throw error;
      }
    } finally { busy = false; publish(); }
  }

  async function openFileDiff(relative) {
    const item = run?.accepted.get(relative);
    if (!item) return;
    const before = vscode.Uri.from({scheme, path: "/" + run.id + "/before/" + relative});
    const after = vscode.Uri.from({scheme, path: "/" + run.id + "/after/" + relative});
    previews.set(before.toString(), item.before ?? "");
    previews.set(after.toString(), item.content);
    await vscode.commands.executeCommand("vscode.diff", before, after, relative + " (Agent proposal)");
  }

  async function apply() {
    requireTrust();
    if (applying || !run?.canApply) return;
    applying = true;
    try {
      const approved = await vscode.window.showWarningMessage(
        "Apply the " + run.accepted.size + " reviewed file changes to the workspace?",
        {modal: true}, "Apply reviewed changes");
      if (approved !== "Apply reviewed changes") return;
      await run.validateGraph();
      await applyApproved(vscode, root, run);
      run.state = "applied";
      run.event("changes_applied", {paths: [...run.accepted.keys()]});
      vscode.window.showInformationMessage("Agent changes applied. Review and save your editor buffers.");
    } catch (error) {
      run.event("apply_failed");
      throw error;
    } finally { applying = false; publish(); }
  }

  async function exportLog() {
    const id = run?.id;
    const file = id && path.join(directory, "events.jsonl");
    const logsRoot = path.join(context.globalStorageUri.fsPath, "runs");
    let selected = file;
    if (!selected) {
      const runs = await fs.readdir(logsRoot, {withFileTypes: true}).catch(() => []);
      const pick = await vscode.window.showQuickPick(runs.filter(entry => entry.isDirectory())
        .map(entry => entry.name), {title: "Select a run to export"});
      if (!pick) return;
      selected = path.join(logsRoot, pick, "events.jsonl");
    }
    const target = await vscode.window.showSaveDialog({filters: {"JSON lines": ["jsonl"]}});
    if (target) await vscode.workspace.fs.writeFile(target, await fs.readFile(selected));
  }

  async function resolve(id) {
    const target = run;
    if (!target) return;
    const reason = await vscode.window.showInputBox({title: "Record why this review concern is resolved",
      ignoreFocusOut: true, validateInput: value => value.trim() ? undefined : "Enter a resolution."});
    if (reason && run === target) target.resolve(id, reason);
    publish();
  }

  function open() {
    requireTrust();
    return vscode.commands.executeCommand(viewId + ".focus");
  }

  function resolveWebviewView(resolvedView) {
    view = resolvedView;
    view.webview.options = {enableScripts: true, localResourceRoots: []};
    view.webview.html = html();
    const visibility = view.onDidChangeVisibility(() => { if (resolvedView.visible) publish(); });
    const messages = view.webview.onDidReceiveMessage(message => report(async () => {
      switch (message.type) {
        case "ready": publish(); break;
        case "key": await setKey(); publish(); break;
        case "model": if (!busy && !applying) await chooseModel(); break;
        case "cancelModel": modelChoice?.cancel(); break;
        case "pairWebsite": await pairWebsite(); break;
        case "disconnectWebsite": await disconnectWebsite(); break;
        case "plan": if ([message.task, message.additions, message.rules].every(value => typeof value === "string"))
          await plan(message.task, message.additions, message.rules); break;
        case "start": await start(message.shareAssignments === true); break;
        case "stop": if (busy) run?.stop(); publish(); break;
        case "diff": await openFileDiff(message.path); break;
        case "apply": await apply(); break;
        case "resolve": await resolve(message.id); break;
        case "export": await exportLog(); break;
        case "prompts":
          if (run) {
            const content = run.prompts.map(({agent, action, request}) => JSON.stringify({
              agent, action, originalTask: request.originalTask, assignment: request.assignment,
              criteria: request.criteria, correction: {...request.correction,
                reusableEdits: request.correction.reusableEdits.map(item => item.path)}
            }, null, 2)).join("\n\n");
            const document = await vscode.workspace.openTextDocument({language: "json", content: content || "[]"});
            await vscode.window.showTextDocument(document);
          }
          break;
        case "tests":
          if (run && ["review", "applied"].includes(run.state)) {
            const outcome = await vscode.window.showQuickPick(["Passed", "Failed", "Not run"], {title: "Record manually run project tests"});
            if (outcome) { run.manualTests = outcome; run.event("manual_test_outcome", {outcome}); }
            publish();
          }
          break;
      }
    }));
    view.onDidDispose(() => {
      visibility.dispose();
      messages.dispose();
      if (view === resolvedView) view = undefined;
    });
  }

  context.subscriptions.push(provider,
    vscode.window.registerWebviewViewProvider(viewId, {resolveWebviewView},
      {webviewOptions: {retainContextWhenHidden: true}}),
    vscode.commands.registerCommand(namespace + ".open", () => report(open)),
    vscode.commands.registerCommand(namespace + ".key", () => report(setKey)),
    vscode.commands.registerCommand(namespace + ".addConnection", () => report(pairWebsite)),
    vscode.commands.registerCommand(namespace + ".clearKey", () => report(async () => {
      if (busy || applying || choosingModel) return;
      await context.secrets.delete(apiSecret);
      hasKey = false;
      currentModel = undefined;
      modelError = undefined;
      await context.globalState.update(modelPreference, undefined);
      publish();
    })),
    {dispose() { modelChoice?.cancel(); if (busy) run?.controller.abort(); website?.close(); }});
}

function html() {
  const nonce = randomBytes(16).toString("base64");
  return String.raw`<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'nonce-${nonce}'; style-src 'nonce-${nonce}'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style nonce="${nonce}">
body { max-width: 760px; margin: 0 auto; padding: 12px; font-family: var(--vscode-font-family); color: var(--vscode-foreground); }
header, section { margin-bottom: 16px; } section { border-top: 1px solid var(--vscode-panel-border); padding-top: 10px; }
h2 { font-size: 1.1em; margin: 0 0 8px; } p { margin: 6px 0; overflow-wrap: anywhere; }
button, textarea { font: inherit; padding: 7px 12px; } textarea { width: 100%; box-sizing: border-box; background: var(--vscode-input-background); color: var(--vscode-input-foreground); border: 1px solid var(--vscode-input-border, var(--vscode-panel-border)); }
button { margin: 3px 6px 3px 0; background: var(--vscode-button-background); color: var(--vscode-button-foreground); border: 0; cursor: pointer; }
button:hover { background: var(--vscode-button-hoverBackground); } button:disabled { opacity: .5; cursor: default; }
:focus-visible { outline: 2px solid var(--vscode-focusBorder); } pre { white-space: pre-wrap; overflow-wrap: anywhere; }
label { display: block; margin: 12px 0 4px; } .hint { color: var(--vscode-descriptionForeground); }
</style></head><body>
<header><h2>Gemini setup</h2>
<p id="key-help" class="hint">Click below. Paste your Gemini API key into the password box at the top of VS Code and press Enter.</p>
<button data-action="key" aria-describedby="key-help">Enter Gemini API key</button>
<p id="key-state" role="status">Checking for a saved key…</p>
<button data-action="model" disabled>Choose Gemini model</button>
<button data-action="cancelModel" hidden>Cancel model check</button>
<p id="model" role="status">No model selected</p><p id="model-error" role="alert" hidden></p>
<h2>Website connection</h2>
<p id="website-help" class="hint">Get a connection code from your project's Extension Analytics page. Then paste it into the box at the top of VS Code.</p>
<p id="website-status" role="status">Standalone mode.</p>
<button data-action="pairWebsite" aria-describedby="website-help">Add website connection</button>
<button data-action="disconnectWebsite" disabled>Disconnect</button></header>
<section><label for="task">Original task</label><textarea id="task" rows="6" maxlength="12000"></textarea>
<p class="hint">Agents find the relevant files in your open project. Review their file choices before you run the plan.</p>
<details><summary>Optional file scope and protected API signatures</summary>
<label for="additions">New files (one exact relative path per line)</label><textarea id="additions" rows="2"></textarea>
<label for="rules">Text to preserve (path | exact text)</label><textarea id="rules" rows="2"></textarea></details>
<div id="assignment-sharing" hidden><label><input type="checkbox" id="share-assignments" checked>
Show agent roles and assignments on the paired local dashboard</label></div>
<button data-action="plan" disabled>Draft plan</button><button data-action="start" disabled>Approve and run</button>
<button data-action="stop" disabled>Cancel run</button></section>
<section><h2>Run status</h2><p id="state" role="status">No run yet.</p><div id="agents"></div><div id="plan"></div></section>
<section><h2>Review proposed changes</h2><p class="hint">Open each native diff. Manually run project tests as appropriate.</p>
<div id="edits"></div><div id="findings"></div><p id="test-state"></p><button data-action="tests" disabled>Record test outcome</button>
<button data-action="apply" disabled>Apply reviewed changes</button></section>
<section><h2>Conflicts and actions</h2><button data-action="prompts" disabled>Inspect corrective instructions</button>
<button data-action="export">Export run log</button><pre id="events"></pre></section>
<script nonce="${nonce}">
const api = acquireVsCodeApi();
const get = id => document.getElementById(id);
const send = (type, args = {}) => api.postMessage({type, ...args});
const disable = (action, yes) => { document.querySelector('[data-action="' + action + '"]').disabled = yes; };
const text = (parent, value, tag = 'p') => {
  const node = document.createElement(tag);
  node.textContent = value;
  parent.append(node);
};
const button = (parent, label, callback) => {
  const item = document.createElement('button');
  item.textContent = label;
  item.addEventListener('click', callback);
  parent.append(item);
};
for (const item of document.querySelectorAll('[data-action]')) item.addEventListener('click', () => {
  send(item.dataset.action, item.dataset.action === 'plan' ? {task: get('task').value,
    additions: get('additions').value, rules: get('rules').value} :
    item.dataset.action === 'start' ? {shareAssignments: get('share-assignments').checked} : {});
});
window.addEventListener('message', ({data}) => {
  if (data.type !== 'state') return;
  const {run, busy} = data;
  get('key-state').textContent = data.hasKey ? 'Gemini API key saved.' : 'Gemini API key required.';
  document.querySelector('[data-action="key"]').textContent = data.hasKey ? 'Replace Gemini API key' : 'Enter Gemini API key';
  get('key-help').hidden = data.hasKey;
  get('model').textContent = data.modelStage || data.model || 'No model selected';
  document.querySelector('[data-action="cancelModel"]').hidden = !data.choosingModel;
  get('model-error').textContent = data.modelError || '';
  get('model-error').hidden = !data.modelError;
  get('website-status').textContent = data.websiteStatus;
  document.querySelector('[data-action="pairWebsite"]').textContent =
    data.websitePaired ? 'Replace website connection' : 'Add website connection';
  get('state').textContent = (run?.state || 'No run yet').replaceAll('_', ' ');
  for (const id of ['agents','plan','edits','findings']) get(id).replaceChildren();
  disable('plan', busy || data.applying || data.choosingModel || !data.hasKey || !data.model);
  disable('key', busy || data.applying || data.choosingModel);
  disable('model', busy || data.applying || data.choosingModel || !data.hasKey);
  disable('pairWebsite', busy || data.applying);
  disable('disconnectWebsite', busy || data.applying || !data.websitePaired);
  disable('start', busy || run?.state !== 'awaiting_approval');
  get('assignment-sharing').hidden = !run?.paired || run.state !== 'awaiting_approval';
  disable('stop', !busy || !['planning','running'].includes(run?.state));
  disable('apply', !run?.canApply || data.applying);
  disable('prompts', !run?.events.some(event => event.type === 'corrective_prompt_sent'));
  disable('tests', !['review','applied'].includes(run?.state));
  if (!run) return;
  for (const a of run.agents) {
    text(get('agents'), a.id + ' · ' + a.state + ' · ' + a.repairs + ' repairs' + (a.error ? ' · ' + a.error : ''));
    if (a.state === 'accepted' && a.repairs) text(get('agents'), 'Current plan: ' + a.steps.join(' → '));
  }
  if (run.plan) {
    text(get('plan'), 'Approved scope and acceptance criteria', 'h3');
    for (const criterion of run.plan.criteria) text(get('plan'), criterion);
    for (const agent of run.plan.agents) text(get('plan'), [agent.id + ' (' + agent.role + '): ' + agent.task,
      'Steps: ' + agent.steps.join(' → '), 'Reads: ' + agent.reads.join(', '), 'Writes: ' + agent.writes.join(', '),
      'Depends on: ' + (agent.dependsOn.join(', ') || 'none')].join('\n'), 'pre');
  }
  for (const edit of run.edits) button(get('edits'), 'Diff · ' + edit.path, () => send('diff', {path: edit.path}));
  if (run.stale?.length) text(get('findings'), 'Workspace inputs changed. Start a new run for: ' + run.stale.join(', '));
  for (const issue of run.findings) {
    text(get('findings'), (issue.cited ? 'Cited concern' : 'Unverified concern') + ' · ' +
      (run.plan.criteria[issue.criterion] || 'Unrecognized criterion') + ' · ' + issue.reason +
      (issue.path ? ' · ' + issue.path : '') + (issue.quote ? '\nEvidence: ' + issue.quote : '') +
      (issue.resolution ? '\nResolved: ' + issue.resolution : ''), 'pre');
    if (!issue.resolution) button(get('findings'), 'Record resolution', () => send('resolve', {id: issue.id}));
  }
  get('test-state').textContent = 'Manual project tests: ' + (run.manualTests || 'Not run');
  get('events').textContent = run.events.slice().reverse().map(event =>
    '#' + event.seq + ' ' + event.at + ' ' + event.type + ' ' + [event.agent, event.action, event.reason,
      event.severity ? 'severity ' + event.severity.lower + '–' + event.severity.upper : '',
      event.findings?.map(item => item.code + ' (' + item.path + ')').join(', ')].filter(Boolean).join(' · ')).join('\n');
});
send('ready');
</script></body></html>`;
}

module.exports = {activate, html};

"use strict";

const vscode = require("vscode");
const fs = require("node:fs/promises");
const assert = require("node:assert/strict");
const path = require("node:path");
const vm = require("node:vm");
const {applyApproved} = require("../src/workspace");
const {hash} = require("../src/engine");

exports.run = async function run() {
  const extension = vscode.extensions.getExtension("context-atlas-local.context-atlas-agents");
  assert.ok(extension);
  await extension.activate();
  const manifest = extension.packageJSON;
  assert.equal(manifest.contributes.viewsContainers.secondarySidebar[0].id, "context-atlas-agents");
  assert.equal(manifest.contributes.views["context-atlas-agents"][0].type, "webview");
  assert.ok((await vscode.commands.getCommands()).includes("contextAtlasAgents.addConnection"));
  await vscode.commands.executeCommand("contextAtlasAgents.sidebar.focus");
  await vscode.commands.executeCommand("contextAtlasAgents.open");
  assert.ok(!vscode.window.visibleTextEditors.length, "Opening the sidebar should leave the editor area alone.");
  const {html} = require("../src/extension");
  const panel = html();
  assert.match(panel, /Enter Gemini API key/);
  assert.match(panel, /password box at the top of VS Code/);
  assert.match(panel, /Add website connection/);
  assert.match(panel, /Cancel model check/);
  assert.match(panel, /Agents find the relevant files in your open project/);
  assert.match(panel, />Draft plan</);
  const script = panel.match(/<script[^>]*>([\s\S]*?)<\/script>/)[1];
  assert.doesNotThrow(() => new vm.Script(script));
  const root = process.env.ATLAS_TEST_WORKSPACE;
  const oldFile = path.join(root, "origin.txt");
  const newFile = path.join(root, "new.txt");
  await fs.writeFile(oldFile, "before");
  const pending = {canApply: false,
    agents: [{observed: {"origin.txt": hash("before"), "new.txt": null}}],
    stalePaths(current) { return current["origin.txt"] === "before" && current["new.txt"] === null ? [] : ["origin.txt"]; },
    accepted: new Map([
      ["origin.txt", {path: "origin.txt", before: "before", content: "after"}],
      ["new.txt", {path: "new.txt", before: null, content: "new text"}]
    ])};
  await assert.rejects(applyApproved(vscode, root, pending), /resolve/i);
  assert.equal(await fs.readFile(oldFile, "utf8"), "before");
  pending.canApply = true;
  await fs.writeFile(path.join(root, "stale.txt"), "edited during review");
  const stale = {...pending, agents: [{observed: {"stale.txt": hash("before")}}],
    stalePaths: current => current["stale.txt"] === "before" ? [] : ["stale.txt"],
    accepted: new Map([["stale.txt", {path: "stale.txt", before: "before", content: "after"}]])};
  await assert.rejects(applyApproved(vscode, root, stale), /changed after review/);
  await applyApproved(vscode, root, pending);
  const old = await vscode.workspace.openTextDocument(vscode.Uri.file(oldFile));
  const added = await vscode.workspace.openTextDocument(vscode.Uri.file(newFile));
  assert.equal(old.getText(), "after");
  assert.equal(added.getText(), "new text");
  console.log("VS Code integration passed: activated extension, valid panel script, blocked unapproved/stale edits, applied reviewed edit and addition.");
};

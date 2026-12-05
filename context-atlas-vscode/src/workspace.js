"use strict";

const fs = require("node:fs/promises");
const path = require("node:path");
const {validPath, hash} = require("./engine");
const limit = 48_000;
const deniedContent = /-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:AIza[\w-]{35}|gh[pousr]_[a-z0-9]{30,}|gsk_[a-z0-9]{25,}|AKIA[A-Z0-9]{16})\b/i;
const decoder = new TextDecoder("utf-8", {fatal: true, ignoreBOM: true});

function samePath(first, next) {
  return process.platform === "win32" ? first.toLowerCase() === next.toLowerCase() : first === next;
}

async function fileLocation(root, relative) {
  if (!validPath(relative)) throw Error("Invalid or sensitive file path.");
  const canonicalRoot = await fs.realpath(root);
  const segments = relative.split("/");
  let current = canonicalRoot;
  for (const [index, segment] of segments.entries()) {
    current = path.join(current, segment);
    let stat;
    try { stat = await fs.lstat(current); }
    catch (error) {
      if (error.code === "ENOENT" && index === segments.length - 1) return {absolute: current, exists: false};
      if (error.code === "ENOENT") throw Error("Create the parent folder before adding " + relative);
      throw error;
    }
    if (stat.isSymbolicLink() || !samePath(await fs.realpath(current), current)) throw Error("Linked paths are excluded.");
    if (index !== segments.length - 1 && !stat.isDirectory()) throw Error("A parent path is not a directory.");
    if (index === segments.length - 1 && (!stat.isFile() || stat.nlink !== 1 || stat.size > limit)) {
      throw Error("Select regular, single-link text files up to 48 KB.");
    }
  }
  return {absolute: current, exists: true};
}

function checkContents(text) {
  if (typeof text !== "string" || text.includes("\0") || Buffer.byteLength(text) > limit || deniedContent.test(text)) {
    throw Error("Non-text, oversized or credential-like content is excluded.");
  }
  return text;
}

async function readApproved(root, paths, editorBuffer = () => false) {
  const entries = [];
  let bytes = 0;
  for (const relative of paths) {
    const {absolute, exists} = await fileLocation(root, relative);
    if (editorBuffer(absolute)) throw Error("Save or close the unsaved buffer for " + relative);
    let text = null;
    if (exists) {
      const raw = await fs.readFile(absolute);
      text = checkContents(decoder.decode(raw));
      bytes += raw.length;
    }
    if (bytes > 240_000) throw Error("Select up to 240 KB of source text.");
    entries.push([relative, text]);
  }
  return Object.fromEntries(entries);
}

async function applyApproved(vscode, root, run) {
  if (!run.canApply) throw Error("Resolve all open findings before applying changes.");
  const dirty = absolute => vscode.workspace.textDocuments.some(doc =>
    doc.isDirty && doc.uri.scheme === "file" && samePath(doc.uri.fsPath, absolute));
  const paths = [...new Set(run.agents.flatMap(agent => Object.keys(agent.observed || {})))];
  const loaded = new Map();
  for (const item of run.accepted.values()) {
    checkContents(item.content);
    const {absolute} = await fileLocation(root, item.path);
    if (item.before !== null) loaded.set(item.path, await vscode.workspace.openTextDocument(vscode.Uri.file(absolute)));
  }
  const before = await readApproved(root, paths, dirty);
  const stale = run.stalePaths(before);
  if (stale.length) throw Error("Workspace changed after review. Start a new run for: " + stale.join(", "));
  const edits = new vscode.WorkspaceEdit();
  for (const item of run.accepted.values()) {
    const {absolute, exists} = await fileLocation(root, item.path);
    const uri = vscode.Uri.file(absolute);
    if (exists !== (item.before !== null) || dirty(absolute)) throw Error("Destination changed during approval.");
    if (!exists) {
      edits.createFile(uri, {overwrite: false, ignoreIfExists: false});
      edits.insert(uri, new vscode.Position(0, 0), item.content);
    } else {
      const doc = loaded.get(item.path);
      if (doc.isDirty || hash(doc.getText().replace(/^\uFEFF/u, "")) !== hash(item.before.replace(/^\uFEFF/u, ""))) {
        throw Error("Editor content changed during approval.");
      }
      edits.replace(uri, new vscode.Range(doc.positionAt(0), doc.positionAt(doc.getText().length)),
        item.content.replace(/^\uFEFF/u, ""));
    }
  }
  // Recheck clean buffers immediately before submitting the editor transaction.
  if ([...loaded.values()].some(doc => doc.isDirty)) throw Error("An editor changed during approval.");
  const applied = await vscode.workspace.applyEdit(edits);
  if (!applied) throw Error("VS Code could not apply every edit. Review open files before retrying.");
}

module.exports = {checkContents, fileLocation, readApproved, applyApproved, samePath};

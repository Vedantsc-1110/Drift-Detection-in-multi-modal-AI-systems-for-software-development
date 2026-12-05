"use strict";

const {spawnSync, execFileSync} = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");

const extension = path.join(__dirname, "..");
const local = fs.mkdtempSync(path.join(os.tmpdir(), "atlas-vscode-tests-"));
const args = ["--disable-gpu", "--skip-welcome", "--skip-release-notes", "--disable-extensions", "--disable-workspace-trust",
  "--user-data-dir=" + path.join(local, "user"), "--extensions-dir=" + path.join(local, "extensions"),
  "--extensionDevelopmentPath=" + extension, "--extensionTestsPath=" + path.join(extension, "test", "vscode.js"), local];
let executable = process.env.VSCODE_EXECUTABLE;
if (!executable && process.platform === "win32") {
  const code = execFileSync("where.exe", ["code.cmd"], {encoding: "utf8"}).trim().split(/\r?\n/)[0];
  executable = path.resolve(path.dirname(code), "..", "Code.exe");
}
const env = {...process.env, ATLAS_TEST_WORKSPACE: local};
delete env.ELECTRON_RUN_AS_NODE;
const result = spawnSync(executable || "code", args, {stdio: "inherit", timeout: 90_000, windowsHide: true, env});
if (result.error) throw result.error;
process.exit(result.status ?? 1);

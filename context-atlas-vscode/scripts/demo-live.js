"use strict";

const fs = require("node:fs/promises");
const path = require("node:path");
const os = require("node:os");
const {Run} = require("../src/engine");
const {Gemini} = require("../src/provider");
const {readApproved, checkContents} = require("../src/workspace");

async function main() {
  const key = process.env.GEMINI_API_KEY;
  const model = process.env.GEMINI_MODEL;
  if (!key || !model) throw Error("Set GEMINI_API_KEY and GEMINI_MODEL to run the opt-in live demo.");
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "atlas-live-demo-"));
  const files = {"policy.txt": "The retry delay is 10 seconds.", "retry.js": "function retryDelay() { return 0; }",
    "README.md": "Retry behavior is documented here."};
  for (const [file, content] of Object.entries(files)) await fs.writeFile(path.join(root, file), content);
  const gemini = new Gemini(key, model);
  await gemini.generate("probe", {});
  let baselineOutput;
  let affectedAgent;
  const provider = {model, async generate(kind, input, signal, onRetry) {
    const response = await gemini.generate(kind, input, signal, onRetry);
    if (kind === "work" && !baselineOutput && input.assignment.writes.includes("retry.js") &&
        input.approvedSourceData["policy.txt"]) {
      baselineOutput = response;
      affectedAgent = input.assignment.id;
      await fs.writeFile(path.join(root, "policy.txt"), "The retry delay is 15 seconds.");
    }
    return response;
  }};
  const run = new Run({prompt: "Create a retry behavior that follows the current value in policy.txt while preserving function retryDelay(). Configure two agents. One agent must own retry.js and read policy.txt. A separate agent must own README.md and describe where the setting comes from without specifying a number.",
    scope: {readable: Object.keys(files), writable: ["retry.js", "README.md"],
      contracts: [{path: "retry.js", text: "function retryDelay()"}]}, provider,
    readFiles: paths => readApproved(root, paths), checkDraft: checkContents});
  await run.prepare();
  await run.execute();
  const actual = run.accepted.get("retry.js")?.content;
  const prior = baselineOutput?.edits.find(edit => edit.path === "retry.js")?.content;
  const recovered = Boolean(prior && actual && prior !== actual && /\b15\b/.test(actual) &&
    run.prompts.some(prompt => prompt.agent === affectedAgent && prompt.request.correction.findings
      .some(finding => finding.code === "stale-input")));
  const report = {provider: "live Gemini", model, recovered, run: run.id, originalTask: run.prompt, initial: prior,
    revised: actual, correctiveRequests: run.prompts, events: run.events, review: run.semanticFindings};
  await fs.writeFile(path.join(root, "live-report.json"), JSON.stringify(report, null, 2));
  console.log("Live report: " + path.join(root, "live-report.json"));
  if (!recovered) throw Error("The live run did not demonstrate a corrected retry value.");
}

main().catch(error => {
  console.error(error.message);
  process.exitCode = 1;
});

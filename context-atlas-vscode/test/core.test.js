"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const {Run, validPath, severity, inspectPlan, sealCheckpoint, openCheckpoint} = require("../src/engine");
const {Gemini} = require("../src/provider");
const {fileLocation, readApproved} = require("../src/workspace");

const assignment = (id, file, dependsOn = [], reads = [file]) =>
  ({id, role: "Developer", task: "Update the approved target", steps: ["Original plan"], reads, writes: [file], dependsOn});
const scope = {readable: ["api.js", "docs.md", "test.js"], writable: ["api.js", "docs.md", "test.js"],
  contracts: [{path: "api.js", text: "function score(user)"}]};
const criteria = ["Preserve the score(user) API", "Return a score from 0 to 100"];
const plan = {criteria, agents: [assignment("developer", "api.js"), assignment("docs", "docs.md")]};
const fixed = "function score(user) { return 42; }";
const draft = (path, content, steps = ["Original plan"]) => ({summary: "proposed", steps, edits: [{path, content}]});

function fixture(work, {review = () => ({concerns: []}), proposed = plan, onCheckpoint, loadCheckpoint} = {}) {
  const files = {"api.js": "function score(user) { return 0; }", "docs.md": "Old docs", "test.js": "Old test"};
  const calls = [];
  const provider = {model: "fixture", async generate(kind, input, signal) {
    calls.push({kind, input});
    if (kind === "plan") return proposed;
    if (kind === "review") return review(input);
    return work(input, files, signal);
  }};
  const run = new Run({prompt: "Keep API and update scoring", scope, provider,
    readFiles: async paths => Object.fromEntries(paths.map(key => [key, files[key] ?? null])),
    saveCheckpoint: onCheckpoint, loadCheckpoint});
  return {run, calls, files};
}

test("approval gates execution and re-plan corrects the conflicting signature", async () => {
  const {run, calls} = fixture(({assignment, correction}) => {
    if (assignment.id === "docs") return draft("docs.md", "Score ranges from 0 to 100.");
    if (correction) {
      assert.equal(correction.action, "RE-PLAN");
      assert.ok(correction.findings.some(item => item.code === "protected-contract"));
      return draft("api.js", fixed, ["Preserve signature then update body"]);
    }
    return draft("api.js", "function score(user, region) { return 42; }");
  });
  await assert.rejects(run.execute(), /no approved plan/i);
  await run.prepare();
  assert.deepEqual(calls.map(item => item.kind), ["plan"]);
  await run.execute();
  assert.equal(run.accepted.get("api.js").content, fixed);
  assert.deepEqual(run.agents[0].steps, ["Preserve signature then update body"]);
  assert.equal(run.canApply, true);
  assert.equal(calls.filter(item => item.input.assignment?.id === "docs" && item.kind === "work").length, 1);
  assert.equal(run.prompts[0].request.originalTask, "Keep API and update scoring");
  assert.ok(!JSON.stringify(run.events).includes("return 42"));
});

test("a stale input triggers re-brief with the current file text", async () => {
  const {run} = fixture(({assignment, correction, approvedSourceData}, files) => {
    if (assignment.id === "docs") return draft("docs.md", "Updated docs");
    if (!correction) {
      files["api.js"] = "function score(user) { return 9; }";
      return draft("api.js", fixed);
    }
    assert.equal(correction.action, "RE-BRIEF");
    assert.match(approvedSourceData["api.js"], /return 9/);
    return draft("api.js", fixed);
  });
  await run.prepare();
  await run.execute();
  assert.equal(run.canApply, true);
  assert.equal(run.accepted.get("api.js").before, "function score(user) { return 9; }");
});

test("recovery restores a verified draft and terminates only the repeatedly conflicting agent", async () => {
  const proposed = {...plan, agents: [...plan.agents, assignment("tests", "test.js", ["developer"], ["api.js", "test.js"])]};
  const {run} = fixture(({assignment, correction}, files) => {
    if (assignment.id === "docs") return draft("docs.md", "Updated docs");
    if (!correction) files["api.js"] = "function score(user) { return 10; }";
    else if (correction.action === "ROLLBACK") assert.deepEqual(correction.reusableEdits, []);
    const next = draft("api.js", "function score(modified) {}");
    next.edits.push({...next.edits[0]});
    return next;
  }, {proposed});
  await run.prepare();
  await run.execute();
  assert.deepEqual(run.events.filter(event => event.type === "action").map(item => item.action),
    ["ROLLBACK", "ROLLBACK", "TERMINATE"]);
  assert.equal(run.agents.find(agent => agent.id === "docs").state, "accepted");
  assert.equal(run.agents.find(agent => agent.id === "tests").state, "blocked");
  assert.equal(run.canApply, false);
});

test("grounded intent concern changes the next prompt and unresolved final concerns block apply", async () => {
  const issue = {criterion: 1, path: "api.js", quote: "return 999", reason: "Out of range"};
  const {run} = fixture(({assignment, correction}) => assignment.id === "docs" ? draft("docs.md", "Updated docs") :
    draft("api.js", correction ? fixed : "function score(user) { return 999; }"), {
    review: input => ({concerns: input.assignment?.id === "developer" ? [issue] :
      input.assignment ? [] : [{...issue, quote: "unseen text"}]})
  });
  await run.prepare();
  await run.execute();
  assert.equal(run.prompts[0].action, "RE-BRIEF");
  assert.equal(run.prompts[0].request.correction.findings[0].quote, "return 999");
  assert.equal(run.accepted.get("api.js").content, fixed);
  assert.equal(run.semanticFindings[0].cited, false);
  assert.equal(run.canApply, false);
  run.resolve(1, "Verified this output stays within range.");
  assert.equal(run.canApply, true);
});

test("cancellation ignores a late agent response", async () => {
  const {run} = fixture(() => {
    run.stop();
    return draft("api.js", fixed);
  });
  await run.prepare();
  await assert.rejects(run.execute(), /abort/i);
  assert.equal(run.state, "cancelled");
  assert.equal(run.accepted.size, 0);
});

test("combined review updates the responsible agent and its dependent work", async () => {
  const proposed = {...plan, agents: [plan.agents[0],
    assignment("docs", "docs.md", ["developer"], ["api.js", "docs.md"]), assignment("tests", "test.js")]};
  const issue = {criterion: 1, path: "api.js", quote: "return 777", reason: "Exceeds the approved maximum"};
  const {run, calls} = fixture(({assignment, correction, approvedSourceData}) => {
    if (assignment.id === "developer") return draft("api.js", correction ? fixed : "function score(user) { return 777; }");
    if (assignment.id === "docs") return draft("docs.md", /return 777/.test(approvedSourceData["api.js"]) ? "777" : "42");
    return draft("test.js", "Independent test");
  }, {proposed, review: input => ({concerns: !input.assignment && input.proposals
    .some(item => item.path === "api.js" && item.content.includes("return 777")) ? [issue] : []})});
  await run.prepare();
  await run.execute();
  assert.equal(run.accepted.get("docs.md").content, "42");
  assert.equal(run.canApply, true);
  assert.deepEqual(run.prompts.map(item => item.agent), ["developer", "docs"]);
  assert.equal(calls.filter(item => item.kind === "work" && item.input.assignment.id === "tests").length, 1);
});

test("corrupted saved checkpoint stops the affected agent", async () => {
  const {run} = fixture(({assignment}) => assignment.id === "docs" ? draft("docs.md", "Updated docs") :
    draft("api.js", "function score(different) {}"), {
    loadCheckpoint: async (_agent, record) => ({...record, payload: "{}"})
  });
  await run.prepare();
  await run.execute();
  assert.equal(run.agents[0].state, "terminated");
  assert.equal(run.agents[1].state, "accepted");
  assert.ok(run.events.some(item => item.action === "TERMINATE" && item.reason === "unverified_checkpoint"));
});

test("plan graph must name producer dependencies, and checkpoint corruption is rejected", () => {
  assert.throws(() => inspectPlan({criteria, agents: [assignment("dev", "api.js"),
    assignment("docs", "docs.md", [], ["docs.md", "api.js"])]}, scope), /missing a dependency/);
  const record = sealCheckpoint({edits: []});
  assert.deepEqual(openCheckpoint(record), {edits: []});
  assert.throws(() => openCheckpoint({...record, payload: "{}"}), /integrity/);
  assert.equal(severity([{code: "semantic-review"}]).action, "REVIEW");
  assert.equal(severity([{code: "protected-contract"}]).lower, .80);
});

test("workspace discovery plans from the inventory and reads only the plan's files", async () => {
  const readable = ["src/api.js", ...Array.from({length: 100}, (_, number) => "other/" + number + ".md")];
  const planned = {criteria, agents: [
    assignment("developer", "src/api.js"),
    assignment("docs", "docs.md", ["developer"], ["src/api.js"])
  ]};
  const reads = [];
  const run = new Run({prompt: "Update this project", scope: {discover: true, readable, writable: [], contracts: []},
    readFiles: async paths => {
      reads.push(paths);
      return Object.fromEntries(paths.map(path => [path, path === "src/api.js" ? "original" : null]));
    },
    provider: {async generate(kind, input) {
      if (kind === "plan") {
        assert.deepEqual(input.readable, readable);
        assert.equal(input.discover, true);
        return planned;
      }
      if (kind === "review") return {concerns: []};
      const target = input.assignment.writes[0];
      return draft(target, target === "docs.md" ? input.approvedSourceData["src/api.js"] : "updated");
    }}});
  await run.prepare();
  assert.deepEqual(reads, []);
  assert.deepEqual(run.paths, ["src/api.js", "docs.md"]);
  await run.execute();
  assert.equal(run.accepted.get("docs.md").content, "updated");
  assert.ok(reads.flat().every(path => run.paths.includes(path)));
  assert.throws(() => inspectPlan({criteria, agents: [assignment("bad", "../outside.js")]},
    {discover: true, readable, writable: []}), /scope/);
});

test("file scope rejects traversal, reserved paths, unsaved buffers and likely credentials", async () => {
  for (const unsafe of ["../a", ".env", "a/.git/config", "NUL.txt", "test.js.", "a/secret.pem", "x\\y", "/absolute"]) {
    assert.equal(validPath(unsafe), false, unsafe);
  }
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "atlas-files-"));
  await fs.writeFile(path.join(root, "code.js"), "const score = 42;");
  await fs.writeFile(path.join(root, "keys.js"), "-----BEGIN PRIVATE KEY-----");
  assert.deepEqual(await readApproved(root, ["code.js", "new.js"]), {"code.js": "const score = 42;", "new.js": null});
  await assert.rejects(readApproved(root, ["code.js"], () => true), /unsaved/);
  await assert.rejects(readApproved(root, ["keys.js"]), /credential/);
  await assert.rejects(fileLocation(root, "missing/new.js"), /parent folder/);
});

test("Gemini validates responses and transmits the key only in a header", async () => {
  const requests = [];
  const client = new Gemini("unit-test-key", "gemini-example", async (url, options) => {
    requests.push({url, options});
    if (requests.length === 1) return Response.json({}, {status: 429, headers: {"retry-after": "0"}});
    return Response.json({candidates: [{finishReason: "STOP", content: {parts: [{text: '{"ready":true}'}]}}]});
  });
  const retries = [];
  assert.deepEqual(await client.generate("probe", {}, undefined, (...args) => retries.push(args)), {ready: true});
  assert.deepEqual(retries, [[429, 1]]);
  assert.ok(requests.every(item => item.options.headers["x-goog-api-key"] === "unit-test-key" &&
    !item.url.includes("unit-test-key") && !item.options.body.includes("unit-test-key")));
  const bad = new Gemini("test", "gemini-example", async () => Response.json({candidates: [{finishReason: "STOP",
    content: {parts: [{text: '{"ready":true,"extra":true}'}]}}]}));
  await assert.rejects(bad.generate("probe", {}), /Unexpected fields/);
});

test("Gemini filters specialized models and identifies a listed model that returns 404", async () => {
  const calls = [];
  const client = new Gemini("private-key", "gemini-retired", async url => {
    calls.push(url);
    if (url.includes("pageSize")) return Response.json({models: [
      {name: "models/gemini-retired", supportedGenerationMethods: ["generateContent"]},
      {name: "models/gemini-text", supportedGenerationMethods: ["generateContent"]},
      {name: "models/gemini-text-image-preview", supportedGenerationMethods: ["generateContent"]}
    ]});
    if (url.includes("gemini-retired")) return Response.json({error: {message: "private-key"}}, {status: 404});
    return Response.json({candidates: [{finishReason: "STOP", content: {parts: [{text: '{"ready":true}'}]}}]});
  });
  assert.deepEqual(await client.models(), ["gemini-retired", "gemini-text"]);
  await assert.rejects(client.generate("probe", {}), error => error.status === 404 &&
    /gemini-retired.*Choose another Gemini model/.test(error.message) && !error.message.includes("private-key"));
  client.model = "gemini-text";
  assert.deepEqual(await client.generate("probe", {}), {ready: true});
  assert.equal(calls.length, 3);
  const missingEndpoint = new Gemini("private-key", undefined, async () => new Response("", {status: 404}));
  await assert.rejects(missingEndpoint.models(), /list models.*endpoint/);
});

test("Gemini stops retrying confirmed daily limits and reports the provider's long cooldown", async () => {
  let calls = 0;
  const client = new Gemini("key", "gemini-text", async () => {
    calls++;
    return Response.json({error: {details: [{
      "@type": "type.googleapis.com/google.rpc.QuotaFailure",
      violations: [{quotaId: "GenerateRequestsPerDayPerProjectPerModel", quotaValue: "20"}]
    }]}}, {status: 429});
  });
  await assert.rejects(client.generate("probe", {}), /429.*daily or zero-quota limit/);
  assert.equal(calls, 1);
  client.transport = async () => Response.json({error: {details: [{
    "@type": "type.googleapis.com/google.rpc.RetryInfo", retryDelay: "61.1s"
  }]}}, {status: 429});
  await assert.rejects(client.generate("probe", {}), /429.*wait of 62 seconds/);
  client.transport = async () => ++calls === 2
    ? Response.json({error: {details: [{"@type": "type.googleapis.com/google.rpc.RetryInfo", retryDelay: "0s"}]}}, {status: 429})
    : Response.json({candidates: [{finishReason: "STOP", content: {parts: [{text: '{"ready":true}'}]}}]});
  assert.deepEqual(await client.generate("probe", {}), {ready: true});
  assert.equal(calls, 3);
});

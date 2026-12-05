"use strict";

const {createHash, randomUUID} = require("node:crypto");
const {schemas, validate} = require("./provider");

const hash = content => content === null ? null : createHash("sha256").update(content).digest("hex");
const weights = {criticality: .15, breakage: .35, directness: .20, assumption: .10, constraint: .10, conflicting: .10};
const round = value => Math.round(value * 1e9) / 1e9;
const actionFor = score => score < .60 ? "RE-BRIEF" : score < .85 ? "RE-PLAN" : "ROLLBACK";
const byPath = entries => Object.fromEntries(entries);
const requests = {
  "RE-BRIEF": "Keep your current plan. Replace invalid assumptions with the current file evidence and correct the affected output.",
  "RE-PLAN": "Revise the steps affected by the conflict. Keep valid work and state the new checks in your steps.",
  ROLLBACK: "Resume from the restored verified draft and rebuild the affected output using the current evidence."
};

function validPath(path) {
  return typeof path === "string" && path.length <= 220 && path.split("/").every(part =>
    /^[a-z0-9_. -]+$/i.test(part) && !/[. ]$/.test(part) &&
    !/^(?:\.git|\.env(?:\..*)?|\.npmrc|\.netrc|\.ssh|\.aws|node_modules|credentials(?:\..*)?|secrets?(?:\..*)?)$/i.test(part) &&
    !/^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(part)) &&
    !/\.(?:pem|key|pfx|p12)$/i.test(path);
}

function inspectPlan(plan, scope) {
  validate(plan, schemas.plan);
  if (!plan.criteria.length || !plan.criteria.every(text => text.trim() && text.length <= 1200) || !plan.agents.length) {
    throw Error("The plan must contain agents and concrete acceptance criteria.");
  }
  const ids = new Set(plan.agents.map(agent => agent.id));
  const readable = new Set(scope.readable);
  const writable = new Set(scope.writable);
  const owners = new Map();
  if (ids.size !== plan.agents.length) throw Error("Agent IDs must be unique.");
  for (const agent of plan.agents) {
    if (!/^[a-z][a-z0-9-]{0,39}$/.test(agent.id) || !agent.role.trim() || !agent.task.trim() ||
        !agent.steps.length || !agent.steps.every(step => step.trim()) ||
        [agent.reads, agent.writes, agent.dependsOn].some(items => new Set(items).size !== items.length)) {
      throw Error("Invalid agent assignment.");
    }
    if (agent.reads.some(path => !validPath(path) || (!scope.discover && !readable.has(path) && !writable.has(path))) ||
        agent.writes.some(path => !validPath(path) || (!scope.discover && !writable.has(path))) ||
        agent.dependsOn.some(id => !ids.has(id) || id === agent.id)) throw Error("The plan exceeded the approved scope.");
    if (agent.writes.some(path => readable.has(path) && !agent.reads.includes(path))) {
      throw Error("Agents must read the approved baseline of their existing targets.");
    }
    for (const path of agent.writes) {
      if (owners.has(path)) throw Error("The plan gives more than one agent ownership of " + path);
      owners.set(path, agent.id);
    }
  }
  const completed = new Set();
  while (completed.size < ids.size) {
    const ready = plan.agents.filter(agent => !completed.has(agent.id) && agent.dependsOn.every(id => completed.has(id)));
    if (!ready.length) throw Error("Agent dependencies contain a cycle.");
    ready.forEach(agent => completed.add(agent.id));
  }
  for (const agent of plan.agents) {
    const dependencies = new Set(agent.dependsOn);
    for (const id of dependencies) {
      plan.agents.find(peer => peer.id === id).dependsOn.forEach(parent => dependencies.add(parent));
    }
    for (const path of agent.reads) {
      const owner = owners.get(path);
      if (owner && owner !== agent.id && !dependencies.has(owner)) throw Error("The plan is missing a dependency for " + path);
      if (!owner && !readable.has(path)) throw Error("An agent reads a file with no baseline or assigned writer.");
    }
  }
  return plan;
}

function plannedPaths(plan, contracts) {
  const paths = [...new Set([...plan.agents.flatMap(agent => [...agent.reads, ...agent.writes]),
    ...contracts.map(rule => rule.path)])];
  if (paths.length > 32) throw Error("The plan needs more than 32 files. Ask for a smaller change.");
  if (new Set(paths.map(path => path.toLowerCase())).size !== paths.length) {
    throw Error("The plan contains conflicting file names that differ only in case.");
  }
  return paths;
}

function severity(findings) {
  if (!findings.length) return {lower: 0, upper: 0, factors: {}, action: "CONTINUE"};
  const codes = new Set(findings.map(item => item.code));
  const known = [...codes].some(code => code !== "semantic-review");
  const factors = {
    criticality: codes.has("protected-contract") ? 1 : .5,
    breakage: codes.has("protected-contract") ? 1 : 0,
    directness: 1,
    assumption: codes.has("stale-input") || codes.has("graph-context-changed") ? 1 : 0,
    constraint: codes.has("protected-contract") || codes.has("out-of-scope") ? 1 : 0,
    conflicting: codes.has("duplicate-edit") || codes.has("peer-conflict") ? 1 : 0
  };
  const lower = known ? round(Object.keys(weights).reduce((sum, key) => sum + factors[key] * weights[key], 0)) : 0;
  const upper = codes.has("semantic-review") ? 1 : lower;
  return {lower, upper, factors: known ? factors : {}, weights, action: lower !== upper ? "REVIEW" : actionFor(lower)};
}

function sealCheckpoint(state) {
  const payload = JSON.stringify(state);
  return {payload, digest: hash(payload)};
}

function openCheckpoint(checkpoint) {
  if (!checkpoint || hash(checkpoint.payload) !== checkpoint.digest) throw Error("Checkpoint integrity verification failed.");
  return JSON.parse(checkpoint.payload);
}

function normalizeScope(scope) {
  const paths = [...new Set([...scope.readable, ...scope.writable])];
  const maximum = scope.discover ? 5000 : 32;
  if (paths.length > maximum || paths.some(path => !validPath(path)) ||
      new Set(paths.map(path => path.toLowerCase())).size !== paths.length) throw Error("The file inventory exceeds the permitted scope.");
  if (scope.contracts.length > 12 || scope.contracts.some(rule =>
    !scope.readable.includes(rule.path) || !rule.text.trim() || rule.text.length > 500)) {
    throw Error("Protected signatures must use an approved existing file and nonempty exact text.");
  }
  return scope;
}

class Run {
  constructor({prompt, scope, provider, readFiles, journal = () => {}, saveCheckpoint = async () => {},
    loadCheckpoint = async (_agent, checkpoint) => checkpoint, checkDraft = () => {}, website = null}) {
    this.id = randomUUID();
    this.prompt = prompt;
    this.scope = normalizeScope(scope);
    this.provider = provider;
    this.readFiles = readFiles;
    this.journal = journal;
    this.saveCheckpoint = saveCheckpoint;
    this.loadCheckpoint = loadCheckpoint;
    this.checkDraft = checkDraft;
    this.website = website;
    this.controller = new AbortController();
    this.events = [];
    this.prompts = [];
    this.state = "created";
    this.accepted = new Map();
    this.agents = [];
    this.semanticFindings = [];
  }

  event(type, detail = {}) {
    const record = {run: this.id, seq: this.events.length + 1, at: new Date().toISOString(), type, ...detail};
    this.journal(record);
    this.events.push(record);
  }

  async request(kind, input) {
    const signal = this.controller.signal;
    signal.throwIfAborted();
    const response = await this.provider.generate(kind, input, signal,
      (status, attempt) => this.event("provider_retry", {kind, status, attempt}));
    signal.throwIfAborted();
    return validate(response, schemas[kind]);
  }

  async prepare() {
    if (this.state !== "created") throw Error("This run has already been prepared.");
    if (!this.prompt.trim() || this.prompt.length > 12_000) throw Error("Enter an original task of up to 12,000 characters.");
    this.state = "planning";
    this.event("planning_started", {model: this.provider.model, files: this.scope.readable.length});
    const graph = await this.graphContext([]);
    this.plan = inspectPlan(await this.request("plan", {originalTask: this.prompt,
      graphVersion: graph?.version,
      readable: this.scope.readable, writable: this.scope.writable, discover: Boolean(this.scope.discover),
      inventoryTruncated: Boolean(this.scope.inventoryTruncated),
      protectedFiles: [...new Set(this.scope.contracts.map(rule => rule.path))]}), this.scope);
    this.paths = plannedPaths(this.plan, this.scope.contracts);
    this.agents = this.plan.agents.map(item => ({...item, state: "queued", repairs: 0}));
    this.state = "awaiting_approval";
    this.event("plan_ready", {agents: this.agents.map(agent => agent.id)});
    return this.plan;
  }

  stop() {
    this.controller.abort();
    this.state = "cancelled";
    this.event("cancelled");
  }

  async snapshot(paths) {
    const current = await this.readFiles(paths);
    this.controller.signal.throwIfAborted();
    return current;
  }

  async graphContext(paths) {
    return this.website ? this.website.graph(paths, this.controller.signal) : null;
  }

  graphSignature(graph) {
    return graph && hash(JSON.stringify([graph.facts, graph.truncated]));
  }

  async validateGraph() {
    if (!this.website) return;
    for (const agent of this.agents.filter(item => item.state === "accepted")) {
      const latest = await this.graphContext(agent.graphPaths);
      if (this.graphSignature(latest) !== agent.graphSignature) {
        const findings = [{code: "graph-context-changed", path: "(project context graph)"}];
        this.stale.push("(project context graph)");
        this.event("graph_context_changed", {agent: agent.id, graph_version: latest.version});
        this.event("conflict", {agent: agent.id, findings, severity: severity(findings), graph_version: latest.version});
        throw Error("The project's graph facts changed after review. Draft a new plan before applying.");
      }
    }
  }

  async checkpoint(agent, content) {
    const record = sealCheckpoint(content);
    await this.saveCheckpoint(agent.id, record);
    agent.checkpoint = record;
    this.event("checkpoint", {agent: agent.id, digest: record.digest});
  }

  async work(agent) {
    agent.state = "running";
    this.event("agent_started", {agent: agent.id});
    if (!agent.checkpoint) await this.checkpoint(agent, {steps: agent.steps, edits: []});
    const paths = [...new Set([...agent.reads, ...agent.writes])];
    let correction = agent.pendingCorrection || null;
    agent.pendingCorrection = null;
    let offeredSemanticRepair = Boolean(correction);
    while (true) {
      const input = await this.snapshot(paths);
      const graph = await this.graphContext(paths);
      if (graph) this.event("graph_context_loaded", {agent: agent.id, graph_version: graph.version,
        factCount: graph.facts.length});
      const facts = byPath([...paths].map(path => [path, this.accepted.get(path)?.content ?? input[path]]));
      const observed = byPath(paths.map(path => [path, hash(input[path])]));
      const request = {originalTask: this.prompt, criteria: this.plan.criteria,
        assignment: {id: agent.id, role: agent.role, task: agent.task, steps: agent.steps, writes: agent.writes},
        approvedSourceData: facts, websiteGraphContext: graph,
        protectedSignatures: this.scope.contracts.filter(rule => paths.includes(rule.path)),
        correction};
      if (correction) {
        this.prompts.push({agent: agent.id, action: correction.action, request});
        this.event("corrective_prompt_sent", {agent: agent.id, action: correction.action, attempt: agent.repairs});
      }
      const draft = await this.request("work", request);
      if (correction) this.event("corrective_response_received", {agent: agent.id, action: correction.action});
      draft.edits.forEach(edit => this.checkDraft(edit.content));
      const current = await this.snapshot(paths);
      const findings = paths.filter(path => observed[path] !== hash(current[path]))
        .map(path => ({code: "stale-input", path}));
      const seen = new Set();
      for (const edit of draft.edits) {
        if (!validPath(edit.path) || !agent.writes.includes(edit.path)) {
          findings.push({code: "out-of-scope", path: validPath(edit.path) ? edit.path : "(invalid path)"});
          continue;
        }
        if (seen.has(edit.path)) findings.push({code: "duplicate-edit", path: edit.path});
        if (this.accepted.has(edit.path)) findings.push({code: "peer-conflict", path: edit.path});
        if (this.scope.contracts.some(rule => rule.path === edit.path && !edit.content.includes(rule.text))) {
          findings.push({code: "protected-contract", path: edit.path});
        }
        seen.add(edit.path);
      }
      if (!findings.length && !offeredSemanticRepair && agent.repairs < 2 && draft.edits.length) {
        const review = await this.request("review", {originalTask: this.prompt, criteria: this.plan.criteria,
          assignment: request.assignment, proposals: draft.edits, websiteGraphContext: graph});
        const cited = review.concerns.filter(item => this.plan.criteria[item.criterion] && item.quote.trim() &&
          draft.edits.some(edit => edit.path === item.path && edit.content.includes(item.quote)));
        if (cited.length) {
          offeredSemanticRepair = true;
          agent.repairs++;
          const evidence = cited.map(({criterion, path}) => ({code: "semantic-review", criterion, path}));
          this.event("conflict", {agent: agent.id, findings: evidence, severity: severity(evidence)});
          this.event("action", {agent: agent.id, action: "RE-BRIEF", reason: "unconfirmed_intent_concern"});
          correction = {action: "RE-BRIEF", instruction: "Address the cited concerns without changing the agreed plan. Verify the concern against the original task.",
            findings: cited, reusableEdits: draft.edits.filter(edit => !cited.some(item => item.path === edit.path)),
            restoredSteps: agent.steps, checks: ["Satisfy the cited acceptance criteria and keep valid work."]};
          continue;
        }
      }
      if (!findings.length) {
        const latest = await this.snapshot(paths);
        for (const path of paths.filter(path => hash(current[path]) !== hash(latest[path]))) {
          findings.push({code: "stale-input", path});
        }
        const latestGraph = await this.graphContext(paths);
        if (this.graphSignature(graph) !== this.graphSignature(latestGraph)) {
          findings.push({code: "graph-context-changed", path: "(project context graph)",
            previous: graph.version, next: latestGraph.version});
          this.event("graph_context_changed", {agent: agent.id, graph_version: latestGraph.version});
        }
      }
      if (!findings.length) {
        if (correction?.action === "RE-PLAN" && (!draft.steps.length || JSON.stringify(draft.steps) === JSON.stringify(agent.steps))) {
          findings.push({code: "out-of-scope", path: "(plan revision missing)"});
        } else {
          const steps = correction?.action === "RE-BRIEF" || !draft.steps.length ? agent.steps : draft.steps;
          await this.checkpoint(agent, {steps, edits: draft.edits, observed});
          this.controller.signal.throwIfAborted();
          for (const edit of draft.edits) this.accepted.set(edit.path, {...edit, agent: agent.id, before: input[edit.path]});
          agent.steps = steps;
          agent.observed = observed;
          agent.graphPaths = paths;
          agent.graphSignature = this.graphSignature(graph);
          agent.state = "accepted";
          this.event("agent_accepted", {agent: agent.id, paths: draft.edits.map(edit => edit.path), severity: severity([])});
          return;
        }
      }
      const assessment = severity(findings);
      this.event("conflict", {agent: agent.id, findings, severity: assessment});
      if (agent.repairs >= 2) {
        agent.state = "terminated";
        this.event("action", {agent: agent.id, action: "TERMINATE", reason: "repair_budget_exhausted"});
        return;
      }
      const action = assessment.action;
      let retained;
      try {
        const saved = await this.loadCheckpoint(agent.id, agent.checkpoint);
        if (saved.digest !== agent.checkpoint.digest) throw Error("Unexpected checkpoint digest.");
        retained = openCheckpoint(saved);
      } catch {
        agent.state = "terminated";
        this.event("action", {agent: agent.id, action: "TERMINATE", reason: "unverified_checkpoint"});
        return;
      }
      if (action !== "ROLLBACK") {
        const invalid = new Set(findings.some(item => item.code === "graph-context-changed")
          ? agent.writes : findings.map(item => item.path));
        const reusable = draft.edits.filter(edit => agent.writes.includes(edit.path) && !invalid.has(edit.path));
        retained = {...retained, edits: [...retained.edits.filter(edit => !reusable.some(item => item.path === edit.path)), ...reusable]};
        await this.checkpoint(agent, retained);
      }
      agent.repairs++;
      this.event("action", {agent: agent.id, action, checkpoint: agent.checkpoint.digest});
      correction = {action, instruction: requests[action], findings, reusableEdits: retained.edits, restoredSteps: retained.steps,
        checks: ["Respect approved file ownership.", "Use the current source data.", "Keep protected signatures intact.", "Satisfy the original acceptance criteria."]};
    }
  }

  async execute({shareAssignments = false} = {}) {
    if (this.state !== "awaiting_approval") throw Error("There is no approved plan to run.");
    this.state = "running";
    const baseline = await this.snapshot(this.paths);
    for (const rule of this.scope.contracts) {
      if (!baseline[rule.path]?.includes(rule.text)) throw Error("A protected signature was absent from " + rule.path);
    }
    this.event("plan_approved", shareAssignments ? {
      assignments: this.agents.map(({id, role, task, dependsOn, reads, writes}) =>
        ({id, role, task, dependencies: dependsOn, read_count: reads.length, write_count: writes.length}))
    } : {});
    await this.runQueuedAgents();
    let result = await this.reviewTeam();
    if (this.reopenForTeamConcern(result.concerns)) {
      await this.runQueuedAgents();
      result = await this.reviewTeam();
    }
    const current = await this.snapshot(Object.keys(baseline));
    this.stale = this.stalePaths(current);
    if (this.stale.length) this.event("stale_baseline", {paths: this.stale});
    this.semanticFindings = result.concerns.map((item, index) => ({
      ...item, id: index + 1, cited: this.cited(item), resolution: null
    }));
    for (const item of this.semanticFindings) {
      this.event("review_required", {finding: item.id, criterion: item.criterion, agent: this.accepted.get(item.path)?.agent,
        path: this.accepted.has(item.path) ? item.path : undefined, cited: item.cited,
        severity: severity([{code: "semantic-review"}])});
    }
    this.state = "review";
    this.event("review_ready", {files: this.accepted.size, reviewItems: this.semanticFindings.length});
    return this;
  }

  async runQueuedAgents() {
    while (this.agents.some(agent => agent.state === "queued")) {
      this.controller.signal.throwIfAborted();
      for (const agent of this.agents.filter(item => item.state === "queued")) {
        if (agent.dependsOn.some(id => ["terminated", "blocked", "failed"].includes(this.agents.find(item => item.id === id).state))) {
          agent.state = "blocked";
          this.event("agent_blocked", {agent: agent.id, reason: "dependency_failed"});
        }
      }
      const ready = this.agents.filter(agent => agent.state === "queued" && agent.dependsOn.every(
        id => this.agents.find(item => item.id === id).state === "accepted")).slice(0, 2);
      if (!ready.length) {
        if (this.agents.some(agent => agent.state === "queued")) continue;
        break;
      }
      await Promise.all(ready.map(async agent => {
        try { await this.work(agent); }
        catch (error) {
          if (this.controller.signal.aborted) { agent.state = "cancelled"; return; }
          agent.state = "failed";
          this.event("agent_failed", {agent: agent.id, reason: "provider_or_storage_failure"});
          agent.error = error.message;
        }
      }));
    }
    this.controller.signal.throwIfAborted();
  }

  reviewTeam() {
    return this.request("review", {originalTask: this.prompt, criteria: this.plan.criteria,
      proposals: [...this.accepted.values()]});
  }

  cited(item) {
    return Boolean(this.plan.criteria[item.criterion] && item.quote.trim() &&
      this.accepted.get(item.path)?.content.includes(item.quote));
  }

  reopenForTeamConcern(concerns) {
    const issue = concerns.find(item => this.cited(item) &&
      this.agents.find(agent => agent.id === this.accepted.get(item.path).agent).repairs < 2);
    if (!issue || this.agents.some(agent => agent.state !== "accepted")) return false;
    const owner = this.agents.find(agent => agent.id === this.accepted.get(issue.path).agent);
    const affected = new Set([owner.id]);
    for (const _ of this.agents) {
      for (const agent of this.agents) {
        if (agent.dependsOn.some(id => affected.has(id))) affected.add(agent.id);
      }
    }
    const evidence = [{code: "semantic-review", criterion: issue.criterion, path: issue.path}];
    this.event("conflict", {agent: owner.id, findings: evidence, severity: severity(evidence)});
    this.event("action", {agent: owner.id, action: "RE-BRIEF", reason: "unconfirmed_team_intent_concern"});
    const drafts = [...this.accepted.values()];
    owner.repairs++;
    for (const agent of this.agents.filter(item => affected.has(item.id))) {
      agent.pendingCorrection = {action: "RE-BRIEF",
        instruction: agent === owner ? "Check the combined review concern against the original task and amend your draft if needed." :
          "Check whether the revised upstream proposal changes your own work. Keep valid work and update affected output.",
        findings: [issue], restoredSteps: agent.steps,
        reusableEdits: drafts.filter(edit => edit.agent === agent.id && edit.path !== issue.path)
          .map(({path, content}) => ({path, content})),
        checks: ["Use the current upstream artifact.", "Satisfy the original acceptance criteria."]};
      agent.state = "queued";
      delete agent.observed;
    }
    for (const item of drafts.filter(edit => affected.has(edit.agent))) this.accepted.delete(item.path);
    return true;
  }

  stalePaths(current) {
    return [...new Set(this.agents.flatMap(agent => Object.entries(agent.observed || {})
      .filter(([path, digest]) => hash(current[path]) !== digest).map(([path]) => path)))];
  }

  resolve(id, reason) {
    const item = this.semanticFindings.find(row => row.id === id);
    if (!item || this.state !== "review" || !reason.trim()) throw Error("A review finding and resolution are required.");
    item.resolution = reason.trim();
    this.event("review_resolved", {finding: id, by: "user"});
  }

  get canApply() {
    return this.state === "review" && this.accepted.size > 0 && !this.stale.length && this.manualTests !== "Failed" &&
      this.agents.every(agent => agent.state === "accepted") &&
      this.semanticFindings.every(item => item.resolution);
  }
}

module.exports = {Run, hash, validPath, inspectPlan, severity, sealCheckpoint, openCheckpoint};

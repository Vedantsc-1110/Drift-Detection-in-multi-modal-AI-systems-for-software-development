"use strict";

const {checkContents} = require("./workspace");

const pairedEvents = new Set([
  "planning_started", "plan_ready", "plan_approved", "planning_failed", "plan_files_unavailable",
  "agent_started", "agent_accepted", "agent_failed", "agent_blocked", "conflict", "action", "cancelled",
  "review_required", "review_resolved", "review_ready", "run_failed", "changes_applied", "apply_failed", "corrective_prompt_sent",
  "corrective_response_received", "graph_context_loaded", "graph_context_changed"
]);

function decodeConnection(value) {
  try {
    if (!/^atlas1:[A-Za-z0-9_-]{1,768}$/.test(value)) throw Error();
    const {base, token} = JSON.parse(Buffer.from(value.slice(7), "base64url").toString("utf8"));
    const url = new URL(base);
    if (url.protocol !== "http:" || !["127.0.0.1", "localhost"].includes(url.hostname) ||
        !url.port || url.username || url.password || url.search || url.hash ||
        !/^\/(?:projects\/[0-9a-f]{32})?$/.test(url.pathname) ||
        !/^[A-Za-z0-9_-]{43}$/.test(token)) throw Error();
    return {base: url.origin + (url.pathname === "/" ? "" : url.pathname), token};
  } catch {
    throw Error("Paste a connection code from the local Context Atlas website.");
  }
}

function telemetry(event) {
  if (!pairedEvents.has(event.type)) return null;
  const payload = {run: event.run, seq: event.seq, type: event.type};
  if (event.at) payload.client_time = event.at;
  if (event.agent) payload.agent = event.agent;
  if (event.agents) payload.agents = event.agents;
  if (event.action) payload.action = event.action;
  if (event.graph_version) payload.graph_version = event.graph_version;
  if (typeof event.model === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/.test(event.model)) payload.model = event.model;
  if (typeof event.factCount === "number") payload.fact_count = event.factCount;
  if (typeof event.files === "number") payload.file_count = event.files;
  else if (Array.isArray(event.paths) && ["agent_accepted", "changes_applied"].includes(event.type)) {
    payload.file_count = event.paths.length;
  }
  if (typeof event.attempt === "number") payload.attempt = event.attempt;
  if (typeof event.reviewItems === "number") payload.review_count = event.reviewItems;
  if (event.type === "plan_approved" && event.assignments) {
    payload.assignments = event.assignments.map(({id, role, task, dependencies, read_count, write_count}) =>
      ({id, role: publicText(role, 120), task: publicText(task, 420), dependencies, read_count, write_count}));
  }
  if (event.severity) payload.severity = {lower: event.severity.lower, upper: event.severity.upper};
  if (event.findings) payload.findings = [...new Set(event.findings.map(item => item.code))].slice(0, 12);
  return payload;
}

function publicText(value, limit) {
  try { return checkContents(value).replace(/\s+/g, " ").trim().slice(0, limit) || undefined; }
  catch { return undefined; }
}

class WebsiteBridge {
  constructor(connection, onStatus = () => {}, transport = fetch) {
    this.connection = connection;
    this.onStatus = onStatus;
    this.transport = transport;
    this.pending = [];
  }

  async post(path, body, signal) {
    if (this.closed) throw Object.assign(Error("The website connection for this run was closed. Draft a new plan."), {status: 409});
    const timeout = AbortSignal.timeout(8000);
    const response = await this.transport(this.connection.base + "/workbench/extension/" + path, {
      method: "POST", redirect: "error", signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
      headers: {"content-type": "application/json", Authorization: "Bearer " + this.connection.token},
      body: JSON.stringify(body)
    });
    if (!response.ok) {
      const message = response.status === 401 ? "Website pairing expired. Copy a new connection code from the website." :
        "The paired Context Atlas workspace is unavailable (HTTP " + response.status + ").";
      throw Object.assign(Error(message), {status: response.status});
    }
    return response.json();
  }

  async graph(paths, signal) {
    try {
      const graph = await this.post("context", {paths}, signal);
      this.onStatus("Connected · graph " + graph.version);
      return graph;
    } catch (error) {
      signal?.throwIfAborted();
      const message = error.status ? error.message : "Could not reach the paired Context Atlas website.";
      if (!this.closed) this.onStatus(message);
      throw Error(message);
    }
  }

  enqueue(event) {
    const selected = telemetry(event);
    if (!selected || this.closed) return;
    this.pending.push(selected);
    if (this.pending.length > 400) {
      this.onStatus("Website feed is behind. Older events remain in the local extension log.");
      this.pending.splice(0, this.pending.length - 400);
    }
    this.schedule(250);
  }

  schedule(wait) {
    if (this.closed || this.timer || this.flushing || !this.pending.length) return;
    this.timer = setTimeout(() => {
      this.timer = undefined;
      void this.flush();
    }, wait);
  }

  async flush() {
    this.flushing = true;
    let wait = 250;
    const batch = this.pending.slice(0, 30);
    try {
      await this.post("events", {events: batch});
      const delivered = new Set(batch);
      this.pending = this.pending.filter(event => !delivered.has(event));
    } catch (error) {
      wait = error.status === 401 ? 30_000 : 3500;
      if (!this.closed) this.onStatus(error.status === 401 ? error.message : "Website feed disconnected. Retrying queued events.");
    } finally {
      this.flushing = false;
      this.schedule(wait);
    }
  }

  close() {
    this.closed = true;
    clearTimeout(this.timer);
  }
}

module.exports = {decodeConnection, telemetry, WebsiteBridge};

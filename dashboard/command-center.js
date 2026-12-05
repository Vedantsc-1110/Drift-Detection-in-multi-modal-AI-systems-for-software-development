import {compactGraph, family, localName, mountGraph, neighborhood, relationshipName, words} from "./command-graph.js";

const NAV = [
  ["Workspace", [["overview", "Overview", "grid"], ["import", "Import project", "branch"], ["sources", "Source Explorer", "file"],
    ["extraction", "Extraction Studio", "layers"], ["graph", "Knowledge Graph", "graph"]]],
  ["Operations", [["agents", "Agent Monitoring", "users"], ["drift", "Drift Detection", "pulse"],
    ["impact", "Impact Analysis", "route"], ["remediation", "Remediation Center", "shield"],
    ["events", "Event Timeline", "clock"], ["extension", "Extension Analytics", "chart"]]],
  ["Research", [["evaluation", "Evaluation", "chart"]]]
];
const ICONS = {
  grid: "M3 3h7v7H3zm11 0h7v7h-7zM3 14h7v7H3zm11 0h7v7h-7z",
  file: "M6 3h8l4 4v14H6zM14 3v5h4M9 12h6M9 16h6",
  layers: "m12 3 9 5-9 5-9-5zm-9 9 9 5 9-5M3 16l9 5 9-5",
  graph: "M5 16 12 5l7 11-14 0zm0 0v3m14-3v3M12 5v-2",
  users: "M8 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zm-6 8v-2a4 4 0 0 1 4-4h4a4 4 0 0 1 4 4v2m2-15a3 3 0 0 1 0 6m1 3a4 4 0 0 1 5 4v2",
  pulse: "M2 12h5l3-7 4 14 3-7h5",
  route: "M5 5h10a4 4 0 0 1 0 8H9a3 3 0 0 0 0 6h10m-2-2 2 2-2 2",
  shield: "M12 3 4 6v6c0 4 3 7 8 9 5-2 8-5 8-9V6zM8 12l3 3 5-6",
  clock: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zm0-14v5l3 2",
  chart: "M3 3v18h18M8 16v-4m4 4V5m4 11V9m4 7v-6",
  arrow: "M5 12h14m-5-5 5 5-5 5",
  branch: "M6 4v13m12-9v3a5 5 0 0 1-5 5H6m0 1v3m12-15v3"
};
const $ = id => document.getElementById(id);
const ws = $("workspace");
const workspaceBase = location.pathname.match(/^(\/projects\/[0-9a-f]{32})(?:\/|$)/)?.[1] || "";
let controllers = [];
let activeRoute;
let stream;
let streamTimer;
let shared;
let extensionRefresh;
let inspectorSelection = 0;

const h = (tag, cls, ...children) => {
  const element = document.createElement(tag);
  if (cls) element.className = cls;
  element.append(...children.flat().filter(child => child !== null && child !== undefined && child !== false));
  return element;
};
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(svg.namespaceURI, "path");
  path.setAttribute("d", ICONS[name] || ICONS.file);
  svg.append(path);
  return svg;
}
const fmt = value => value === undefined || value === null || value === "" ? "—" : String(value);
const number = value => value == null || value === "" ? "—" : Number(value).toLocaleString();
const pct = value => value == null || value === "" ? "—" : (Number(value) * 100).toLocaleString(undefined, {maximumFractionDigits: 1}) + "%";
const titleCase = value => {
  const text = words(value);
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : "—";
};
const showTime = value => value ? new Date(value).toLocaleString(undefined, {dateStyle: "medium", timeStyle: "short"}) : "No recorded time";
const tinyVersion = value => value?.startsWith("git-") ? value.slice(0, 12) : fmt(value);
const query = (path, params = {}) => {
  const values = new URLSearchParams(Object.entries(params).filter(([, value]) => value !== "" && value != null));
  return path + (values.size ? "?" + values.toString() : "");
};
const link = (text, view, params, primary = false) => {
  const a = h("a", primary ? "button primary" : "button", text, icon("arrow"));
  a.href = query("#" + view, params);
  return a;
};
const button = (text, action, cls = "button") => {
  const b = h("button", cls, text);
  b.type = "button";
  b.addEventListener("click", action);
  return b;
};
const tag = (text, tone = "") => h("span", "tag " + tone, text);
const empty = text => h("p", "empty", text);
const busy = text => {
  const p = h("p", "loading", text);
  p.setAttribute("role", "status");
  return p;
};
const error = (message, retry) => h("div", "empty", h("p", "error", message),
  retry && button("Retry", retry, "button spaced"));
const heading = (title, description, eyebrow) => h("div", "title",
  eyebrow && h("p", "eyebrow", eyebrow), h("h1", "", title), h("p", "", description));
const panel = (title, description, body, action) => h("section", "panel",
  h("header", "panel-header", h("div", "", h("h2", "", title), description && h("p", "", description)), action),
  body && h("div", "panel-body", body));
const display = value => Array.isArray(value) ? (
  value.length ? h("div", "chiplist", value.map(item => tag(typeof item === "object" ? JSON.stringify(item) : words(item)))) : "—"
) : typeof value === "object" && value !== null ? JSON.stringify(value) : fmt(value);
const facts = pairs => h("dl", "facts", pairs.flatMap(([label, value]) =>
  [h("dt", "", label), h("dd", "", value instanceof Node ? value : display(value))]));
const raw = (label, value) => h("details", "", h("summary", "", label),
  h("pre", "", typeof value === "string" ? value : JSON.stringify(value, null, 2)));
const row = (label, hint, action, glyph = "file", end = "›") => button(
  [h("span", "row-glyph", icon(glyph)), h("span", "row-main", h("span", "row-title", label),
    hint && h("span", "row-sub", hint)), h("span", "row-tail", end)], action, "row");
const rows = (items, render, fallback) => items.length ? h("ul", "row-list",
  items.map(item => h("li", "", render(item)))) : empty(fallback);
const metric = (label, value, description, glyph, view, tone = "") => {
  const item = h(view ? "a" : "div", "metric", h("span", "metric-label", label, icon(glyph)),
    h("strong", tone, value), h("small", "", description));
  if (view) item.href = "#" + view;
  return item;
};
function field(label, control, grow = false) {
  return h("label", "field" + (grow ? " grow" : ""), label, control);
}
function input(placeholder, value = "") {
  const node = h("input");
  node.type = "search";
  node.placeholder = placeholder;
  node.maxLength = 250;
  node.value = value;
  return node;
}
function select(options, selected) {
  const node = h("select");
  options.forEach(([value, label]) => node.add(new Option(label, value)));
  if (selected != null && options.some(([value]) => String(value) === String(selected))) node.value = selected;
  return node;
}
function form(children, submitted, label = "Apply filters") {
  const submit = h("button", "button primary", label);
  submit.type = "submit";
  const node = h("form", "toolbar", children, submit);
  node.addEventListener("submit", event => { event.preventDefault(); submitted(); });
  return node;
}
async function read(path, params, {shared = false, ...options} = {}) {
  const response = await fetch(query((shared ? "" : workspaceBase) + path, params), {
    ...options, headers: {Accept: "application/json", ...options.headers}
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : "Request returned " + response.status);
  }
  return response.json();
}
function ready() {
  shared ||= Promise.all([read("/graph/summary"), read("/context/overview")]).then(([summary, overview]) => {
    const mode = summary.mode === "demo" ? [overview.stream_available ? "Git demonstration" : "Fixture demo", "warn"] :
      summary.mode === "github" ? ["GitHub workspace", "good"] :
        overview.stream_available ? ["Recorded workspace", "good"] : ["Local graph", "info"];
    $("workspace-mode").textContent = mode[0];
    $("workspace-mode").className = "status-pill " + mode[1];
    if (overview.stream_available && !stream && "EventSource" in window) {
      stream = new EventSource(workspaceBase + "/context/stream?after=" + overview.latest_event_id);
      stream.onopen = () => { $("workspace-mode").title = "Event feed connected"; };
      stream.onerror = () => { $("workspace-mode").title = "Event feed reconnecting"; };
      stream.onmessage = () => {
        shared = null;
        clearTimeout(streamTimer);
        streamTimer = setTimeout(() => {
          if (["overview", "events"].includes(activeRoute) && !$("inspector").open) render(false);
          if (activeRoute === "extension") extensionRefresh?.();
        }, 600);
      };
    }
    return {summary, overview};
  }).catch(problem => {
    shared = null;
    $("workspace-mode").textContent = "Store unavailable";
    $("workspace-mode").className = "status-pill critical";
    throw problem;
  });
  return shared;
}
function graphOptions(summary, versions = []) {
  const options = new Map([["", "Current context"]]);
  for (const graph of summary.graphs) options.set(graph.id, graphName(graph.id));
  for (const item of versions) options.set(item.graph, "Version " + tinyVersion(item.version));
  return [...options];
}
const graphLabels = {
  urn_ofbiz_structural: "OFBiz structure", urn_ofbiz_semantic: "OFBiz semantics",
  urn_airflow: "Airflow workflows", urn_cicd: "CI/CD",
  urn_document_semantic: "Enterprise documents", urn_cuad: "CUAD contracts",
  urn_edgar: "SEC filings", urn_bridges: "Cross-source links", urn_ground_truth: "Current version"
};
function graphName(id) {
  return graphLabels[id?.replace(":", "_")] || (id?.startsWith("urn:truth-version:") ?
    "Version " + tinyVersion(id.slice("urn:truth-version:".length)) : titleCase(id));
}
const legend = () => h("div", "legend", [["code", "Code & data"], ["workflow", "Workflows"],
  ["business", "Business & documents"], ["agent", "Agents"]].map(([kind, label]) =>
  h("span", "", h("i", "dot " + kind), label)));
const navTo = (view, params) => { window.location.hash = query(view, params); };
function safeGraph(root, container, data, options) {
  if (!root.isConnected) return null;
  const instance = mountGraph(container, data, options);
  if (instance) controllers.push(instance);
  return instance;
}

function inspect(title, load) {
  const selection = ++inspectorSelection;
  const dialog = $("inspector");
  $("inspector-name").textContent = title;
  $("inspector-body").replaceChildren(busy("Loading recorded evidence…"));
  if (!dialog.open) dialog.showModal();
  Promise.resolve().then(load).then(content => {
    if (selection === inspectorSelection && dialog.open) $("inspector-body").replaceChildren(content);
  }).catch(problem => {
    if (selection === inspectorSelection && dialog.open) {
      $("inspector-body").replaceChildren(error(problem.message, () => inspect(title, load)));
    }
  });
}
function showNode(id, graph = "", label = "") {
  inspect(label || words(id), async () => {
    const [node, witnesses] = await Promise.all([
      read("/node", {uri: id, graph}).catch(() => null),
      read("/assertions", {subject: id, graph})
    ]);
    const actions = h("div", "actionline",
      link("Find in graph", "graph", {focus: id, graph}),
      workspaceBase && node && link("Track as agent dependency", "agents", {dependency: id}),
      node?.source && link("Open source", "sources", {source: node.source, graph}));
    const witnessActions = rows(witnesses.assertions, w => row(
      w.relationshipLabel || words(w.predicate), [w.source, w.location].filter(Boolean).join(" · "),
      () => showWitness(w), "file"), "No statement-level witnesses are available in this graph.");
    return h("div", "stack", h("p", "meta", id), node && facts([
      ["Entity type", words(node.class)], ["Extraction method", node.ft],
      ["Recorded confidence", node.confidence != null ? pct(node.confidence) : "Unrecorded"],
      ["Source", node.source], ["Source location", node.location || node.line], ["Graph", graphName(node.graph)]
    ]), actions, h("h3", "", "Statement witnesses"), witnessActions);
  });
}
function showWitness(w) {
  inspect(w.relationshipLabel || words(w.predicate), () => h("div", "stack",
    h("p", "", "This record identifies the extractor, source and location that support a stored statement."),
    facts([["Object", w.object], ["Support type", w.supportType], ["Bridge status", w.bridgeStatus],
      ["Confidence", pct(w.confidence)], ["Original confidence", pct(w.originalConfidence)],
      ["Extraction method", w.factType], ["Model", w.modelId], ["Source", w.source],
      ["Location", w.location || w.xpath || w.section], ["Page", w.page], ["Line", w.line],
      ["Timestamp", w.time], ["Source hash", w.sourceHash], ["Extractor", w.extractor], ["Partition", graphName(w.partition)]]),
    w.source && link("Open source", "sources", {source: w.source, graph: w.partition})));
}
function showEdge(edge) {
  inspect(relationshipName(edge), async () => {
    const result = edge.predicate ? await read("/assertions", {subject: edge.from, object: edge.to,
      graph: edge.graph, predicate: edge.predicate}) : {assertions: []};
    return h("div", "stack", facts([["From", edge.from], ["To", edge.to],
      ["Relationship", edge.predicate], ["Graph", edge.graph && graphName(edge.graph)]]),
    edge.note && h("p", "", edge.note),
    h("div", "actionline", button("Inspect source entity", () => showNode(edge.from, edge.graph)),
      button("Inspect target entity", () => showNode(edge.to, edge.graph))),
    rows(result.assertions, item => row(item.relationshipLabel || words(item.predicate), item.location, () => showWitness(item)),
      "There is no statement-level witness in this graph for this edge."));
  });
}
const openNode = node => showNode(node.id, node.graph, node.label);
const showEvent = id => inspect("Event #" + id, async () => {
  const item = await read("/context/events/" + encodeURIComponent(id));
  return h("div", "stack", h("h3", "", titleCase(item.event)),
    facts([["Recorded at", showTime(item.timestamp)], ["Event ID", item.id],
      ["Commit", item.detail?.commit_sha], ["Agent", item.detail?.agent]]),
    item.event === "assessment" && link("Open assessment", "drift", {event: item.id}),
    raw("Recorded event payload", item.detail));
});
const eventRow = item => row(titleCase(item.event), showTime(item.timestamp) + (item.agent ? " · " + item.agent : ""),
  () => showEvent(item.id), "clock");

async function overviewView(root) {
  const [{summary, overview}, {versions}, {assessments}, {events}] = await Promise.all([
    ready(), read("/context/versions", {limit: 6}), read("/context/drift", {limit: 4}),
    read("/context/events", {limit: 4, details: false})]);
  if (!root.isConnected) return;
  const current = overview.version;
  const versionTitle = current ? tinyVersion(current.version) : "Unversioned";
  const currentAssessment = assessments.find(item => item.version === current?.version);
  const latest = currentAssessment || assessments[0];
  const visual = h("div", "graph compact", busy("Loading graph preview…"));
  visual.setAttribute("aria-label", "Interactive preview of the knowledge graph");
  const graphNote = h("p", "meta");
  const graphPanel = panel("Connected context", "Explore what your code, workflows, and business rules depend on.", null,
    link("Open graph", "graph"));
  graphPanel.append(visual, h("div", "compact-foot", legend(), graphNote));
  const affected = new Set(overview.active_agents);
  const agents = rows(overview.agents.slice(0, 4), profile => row(profile.name,
    [profile.role, affected.has(profile.agent_id) ? "Affected by latest assessment" : profile.checkpoint ?
      "Checkpoint " + tinyVersion(profile.checkpoint.version) : "No checkpoint"].filter(Boolean).join(" · "),
    () => navTo("agents", {id: profile.agent_id}), "users"),
  "Connect a versioned store to see registered agents and checkpoints.");
  const tracking = !summary.liveMonitoring;
  const activityRows = events.slice().reverse();
  const activity = activityRows.length ? rows(activityRows, eventRow, "") :
    h("div", "stack", empty(summary.mode === "demo" ?
      "This fixture workspace contains graph evidence. It has no recorded agent activity." :
      "No activity has been recorded in this workspace yet."),
      summary.graphs.length ? rows(summary.graphs.slice(0, 3), item => row(graphName(item.id),
        number(item.triples) + " stored subject–relationship–value records", () => navTo("graph", {graph: item.id}),
        "layers"), "") : null);
  root.replaceChildren(
    h("section", "hero", heading("Context Drift Command Center",
      "AI agents can keep working from outdated code or requirements when a teammate makes a change. Trace what changed, who is affected, and how to recover.",
      summary.mode === "github" ? summary.source : null),
    h("div", "actionline", link("Import GitHub repo", "import", {}, !summary.graphs.length),
      link("Inspect knowledge graph", "graph", {}, Boolean(summary.graphs.length)))),
    h("div", "metrics",
      metric("Context version", versionTitle, current ? "The published context agents can work from." : "No published version linked to this graph.", "branch", "drift", "info"),
      metric("Graph entities", number(overview.statistics.entities), "Identified code, workflow, and business objects.", "graph", "graph"),
      metric("Registered agents", tracking ? "—" : number(overview.agent_count), "Profiles registered for context tracking.", "users", "agents"),
      metric("Affected agents", tracking || !currentAssessment ? "—" : number(overview.active_drift),
        "Agents flagged on their current checkpoint.", "pulse", "impact", overview.active_drift > 0 ? "warn" : "")),
    h("div", "grid", h("div", "stack", graphPanel,
      panel("Latest assessment", "Recorded recommended actions and the evidence behind them.",
        latest ? rows(latest.agents, result => row(
          result.agent + " · " + (result.assessment === "indeterminate" ? "Decision deferred" : fmt(result.remediation)),
          result.categories?.join(", ") || titleCase(result.assessment),
          () => navTo("remediation", {event: latest.id, agent: result.agent}), "shield"), "No agent verdicts.")
          : empty("No drift assessment is available for this workspace."), link("Drift history", "drift"))),
      h("div", "stack",
      panel("Recent activity", "Events written to the local journal.", activity, link("Timeline", "events")),
      panel("Agent status", "Registered profiles and current checkpoint state.", agents, link("View agents", "agents")),
      panel("Context and extraction", "A context version records the graph available at a point in time.",
        h("div", "stack", facts([["Relationships", number(overview.statistics.relationships)],
          ["Named graphs", number(summary.graphs.length)],
          ["Latest extraction", overview.latest_extraction && titleCase(overview.latest_extraction.event)]]),
        overview.latest_extraction && button("Inspect latest extraction event", () => showEvent(overview.latest_extraction.id)),
        rows(versions.slice(0, 3), version => row(tinyVersion(version.version), showTime(version.created_at),
          () => navTo("graph", {graph: version.graph}), "branch"), "No version history recorded."))))));
  read("/graph/nodes").then(graph => {
    if (!visual.isConnected) return;
    const subset = compactGraph(graph);
    visual.replaceChildren();
    safeGraph(root, visual, subset, {compact: true, onNode: openNode, onEdge: showEdge});
    graphNote.textContent = subset.nodes.length ?
      "Preview · " + subset.nodes.length + " entities and " + subset.edges.length + " relationships. Select either to inspect its evidence." : "";
  }).catch(problem => { if (visual.isConnected) visual.replaceChildren(error(problem.message)); });
}


async function sourcesView(root, params) {
  const [{summary}, {versions}] = await Promise.all([ready(), read("/context/versions")]);
  const search = input("Path, file name, or source URL", params.get("search") || "");
  const selectedGraph = select(graphOptions(summary, versions), params.get("graph"));
  const list = h("div", "stack", busy("Indexing sources in the selected graph…"));
  const detail = h("div", "stack", empty("Choose a source to see its linked entities and available content."));
  let active = 0;
  async function open(source) {
    const selected = ++active;
    detail.replaceChildren(busy("Reading source evidence…"));
    try {
      const item = await read("/workbench/source", {source, graph: selectedGraph.value});
      if (!root.isConnected || selected !== active) return;
      const contents = item.working_copy ? h("div", "",
        h("h3", "", "Working-copy preview"),
        h("p", "", item.working_copy.truncated ?
          "First 48 KB of the configured local file. Check recorded hashes for historical evidence." :
          "Current local file. A historical graph may refer to a different revision."),
        h("pre", "", item.working_copy.text)) :
        item.document_download ? h("p", "", "Open the registered PDF or DOCX using the local document download.") :
          empty("Full source content is unavailable. Local previews require a configured source root and a matching file.");
      const download = item.document_download ? h("a", "button", "Download local document") : null;
      if (download) download.href = query(workspaceBase + "/workbench/document", {source, graph: selectedGraph.value});
      detail.replaceChildren(h("h3", "", fileLabel(item.source)), h("p", "meta", item.source), contents,
        ...(download ? [download] : []),
        item.excerpt && h("div", "", h("h3", "", "Recorded excerpt"), h("pre", "", item.excerpt)),
        h("h3", "", "Linked entities" + (item.truncated ? " · First 40 records" : "")),
        rows(item.subjects, entity => row(entity.label || localName(entity.subject), graphName(entity.g),
          () => showNode(entity.subject, entity.g, entity.label), "graph"), "No linked entities in scope."));
    } catch (problem) {
      if (root.isConnected && selected === active) detail.replaceChildren(error(problem.message, () => open(source)));
    }
  }
  const offset = Number(params.get("offset") || 0);
  const queryParams = {search: search.value, graph: selectedGraph.value};
  root.replaceChildren(heading("Source Explorer", "Browse the files and documents cited by the selected graph. Inspect what each source contributes."),
    form([field("Find a source", search, true), field("Context graph", selectedGraph)],
      () => navTo("sources", {search: search.value, graph: selectedGraph.value}), "Find sources"),
    h("div", "grid rail-grid", panel("Indexed artifacts", "Only paths and URLs recorded in this graph.", list),
      panel("Source evidence", "Local previews and stored excerpts have separate labels.", detail)));
  read("/workbench/sources", {...queryParams, offset}).then(result => {
    if (!root.isConnected) return;
    list.replaceChildren(rows(result.sources, item => row(fileLabel(item.source), sourceKind(item.source) + " · " + item.source,
      () => navTo("sources", {...queryParams, offset, source: item.source}), "file"), "No sources match these filters."),
      h("div", "actionline",
        offset > 0 && link("Previous", "sources", {...queryParams, offset: Math.max(0, offset - 40)}),
        result.next_offset !== null && link("Next", "sources", {...queryParams, offset: result.next_offset})));
  }).catch(problem => { if (list.isConnected) list.replaceChildren(error(problem.message, () => render(false))); });
  if (params.get("source")) open(params.get("source"));
}
function fileLabel(uri) {
  const label = String(uri).split(/[/?#]/).filter(Boolean).pop() || String(uri);
  try { return decodeURIComponent(label); } catch { return label; }
}
function sourceKind(uri) {
  const lower = uri.toLowerCase();
  if (/sec\.gov|edgar/.test(lower)) return "SEC filing";
  if (lower.includes("cuad")) return "Contract corpus";
  if (/\.(java|groovy)$/.test(lower)) return "Source code";
  if (lower.endsWith(".xml")) return "XML definition";
  if (/\.(yaml|yml)$/.test(lower)) return "Workflow configuration";
  if (lower.endsWith(".py")) return lower.includes("dag") ? "Airflow workflow" : "Python source";
  if (/\.(pdf|docx|md|txt)$/.test(lower)) return "Document";
  return uri.startsWith("http") ? "External artifact" : "Indexed artifact";
}
const METHODS = [["both", "Both methods"], ["deterministic", "Structural · deterministic"],
  ["probabilistic", "Semantic · model-assisted"]];
const BANDS = [["all", "Any confidence"], ["medium", "60% or higher"], ["high", "85% or higher"]];

async function extractionView(root, params) {
  const [{summary}, {versions}] = await Promise.all([ready(), read("/context/versions")]);
  const graph = select(graphOptions(summary, versions), params.get("graph"));
  const method = select(METHODS, params.get("method"));
  const term = input("Entity, service, clause, or concept", params.get("search") || "");
  const band = select(BANDS, params.get("confidence"));
  const data = await read("/graph/nodes", {graph: graph.value, factType: method.value,
    search: term.value, confidence: band.value});
  if (!root.isConnected) return;
  const partitions = summary.graphs.map(item => row(graphName(item.id), number(item.triples) + " RDF statements",
    () => navTo("extraction", {graph: item.id, method: method.value}), "layers"));
  root.replaceChildren(heading("Extraction Studio", "See how the system converts sources into structured facts and business meaning."),
    h("div", "grid equal",
      panel("Structural extraction", "Parsers read explicit definitions in code, XML and workflow files.",
        link("Browse structural entities", "extraction", {method: "deterministic"})),
      panel("Model-assisted extraction", "Models suggest semantic claims. Inspect source support and distinguish a score from validation.",
        link("Browse semantic entities", "extraction", {method: "probabilistic"}))),
    form([field("Search", term, true), field("Method", method), field("Minimum confidence", band), field("Context graph", graph)],
      () => navTo("extraction", {method: method.value, search: term.value, graph: graph.value, confidence: band.value})),
    h("div", "grid", h("div", "stack", panel("Extracted entities", data.truncated ?
      "This is a bounded result. Apply more specific filters to see additional entities." :
      "Select an entity to inspect its confidence and source witnesses.",
      entityTable(data.nodes)),
      panel("Visible relationships", data.edges.length > 25 ?
        "First 25 relationships in this result. Narrow the filters to inspect a smaller set." :
        "Connections between entities included in this result. Select a relationship for source evidence.",
        rows(data.edges.slice(0, 25), edge => row(relationshipName(edge),
          words(edge.from) + " → " + words(edge.to), () => showEdge(edge), "route"),
        "No relationships connect the visible entities."))),
      panel("Named graph partitions", "Each partition groups records by source or version. Triple counts include stored evidence.", h("div",
        "row-list", partitions.length ? partitions : empty("No named partitions loaded.")))));
}
function entityTable(nodes) {
  if (!nodes.length) return empty("No entities matched these filters.");
  const table = h("table", "", h("thead", "", h("tr", "", ["Entity", "Type", "Method", "Confidence"].map(k => h("th", "", k)))),
    h("tbody", "", nodes.map(node => h("tr", "", h("td", "", button(node.label, () => openNode(node))),
      h("td", "", words(node.class)), h("td", "", titleCase(node.factType)),
      h("td", "", pct(node.confidence))))));
  return h("div", "table-wrap", table);
}

async function graphView(root, params) {
  const [{summary}, {versions}] = await Promise.all([ready(), read("/context/versions")]);
  const scopes = graphOptions(summary, versions);
  const initialScope = params.get("graph");
  if (initialScope && !scopes.some(([value]) => value === initialScope)) scopes.push([initialScope, graphName(initialScope)]);
  const graph = select(scopes, initialScope);
  const method = select(METHODS, params.get("method"));
  const band = select(BANDS, params.get("confidence"));
  const term = input("Search entity names", params.get("search") || "");
  const sourceFilter = input("Filter by source path", params.get("source") || "");
  const payload = await read("/graph/nodes", {graph: graph.value, factType: method.value,
    confidence: band.value, search: term.value, source: sourceFilter.value});
  if (!root.isConnected) return;
  const viewport = h("div", "graph spacious");
  viewport.setAttribute("role", "region");
  viewport.setAttribute("aria-label", "Interactive knowledge graph");
  const shown = h("p", "meta");
  const edgeNote = h("p", "empty");
  edgeNote.hidden = true;
  const directory = h("div", "stack");
  let current = payload;
  let network;
  let labels = true;
  let showIsolated = false;
  const renderGraph = data => {
    network?.destroy();
    controllers = controllers.filter(item => item !== network);
    viewport.replaceChildren();
    current = data;
    const linked = new Set(data.edges.flatMap(edge => [edge.from, edge.to]));
    const isolated = linked.size ? data.nodes.length - linked.size : 0;
    const visible = !showIsolated && isolated ? data.nodes.filter(node => linked.has(node.id)) : data.nodes;
    const hidden = data.nodes.length - visible.length;
    isolatedButton.disabled = isolated === 0;
    shown.textContent = number(visible.length) + " visible entities · " + number(data.edges.length) + " relationships" +
      (hidden ? " · " + number(hidden) + " isolated entities hidden" : "") +
      (data.truncated ? " · Bounded view" : "");
    edgeNote.hidden = !data.nodes.length || Boolean(data.edges.length);
    edgeNote.textContent = data.truncated ?
      "No relationships connect the entities in this bounded view. Search for a specific file or focus its neighborhood." :
      "No extracted relationship connects the entities shown here. Try broadening the filters or focusing a file’s neighborhood.";
    network = safeGraph(root, viewport, {...data, nodes: visible}, {onNode: openNode, onEdge: showEdge, labels});
    directory.replaceChildren(entityTable(data.nodes));
  };
  let focusSequence = 0;
  const labelButton = button("Relationship labels", () => {
    labels = !labels;
    labelButton.setAttribute("aria-pressed", String(labels));
    renderGraph(current);
  });
  labelButton.setAttribute("aria-pressed", String(labels));
  const isolatedButton = button("Show isolated nodes", () => {
    showIsolated = !showIsolated;
    isolatedButton.setAttribute("aria-pressed", String(showIsolated));
    renderGraph(current);
  });
  isolatedButton.setAttribute("aria-pressed", "false");
  const camera = h("div", "graph-tools",
    button("Zoom in", () => network?.zoom(1.25)), button("Zoom out", () => network?.zoom(.8)),
    button("Fit graph", () => network?.fit()), labelButton, isolatedButton,
    button("Reset focus", () => { focusSequence++; renderGraph(payload); }));
  const nodes = select([["", "Choose an entity"], ...payload.nodes.map(node => [node.id, node.label])], params.get("focus"));
  const searchScoped = Boolean(term.value || sourceFilter.value || method.value !== "both" || band.value !== "all");
  async function focusGraph(id) {
    if (!id) return;
    const sequence = ++focusSequence;
    if (searchScoped) { renderGraph(neighborhood(payload, id)); return; }
    shown.textContent = "Finding directly connected neighbors…";
    try {
      const result = await read("/workbench/neighborhood", {uri: id, graph: graph.value});
      if (!root.isConnected || sequence !== focusSequence) return;
      renderGraph(result);
      if (result.nodes.some(node => node.id === id)) network?.focus(id);
    } catch (problem) {
      if (root.isConnected && sequence === focusSequence) shown.textContent = problem.message;
    }
  }
  camera.append(field("Focus on related neighbors", nodes),
    button("Focus neighborhood", () => focusGraph(nodes.value)));
  const content = h("div", "stack", camera, viewport, shown, edgeNote, legend(),
    rawDirectory("Entity directory", directory));
  root.replaceChildren(heading("Knowledge Graph", "Entities are things the system knows about. Arrows show recorded relationships. Drag to explore or use the entity directory."),
    panel("Graph workspace", "Connected groups are spread into columns. Isolated entities remain in the directory.",
      h("div", "", form([field("Search", term, true), field("Graph", graph), field("Method", method),
        field("Confidence", band), field("Source", sourceFilter)],
        () => navTo("graph", {graph: graph.value, method: method.value, confidence: band.value,
          search: term.value, source: sourceFilter.value})), content)));
  renderGraph(current);
  const focus = params.get("focus");
  if (focus) focusGraph(focus);
}
function rawDirectory(label, body, open = false) {
  const details = h("details", "", h("summary", "", label), body);
  details.open = open;
  return details;
}


function refs(values, graph) {
  if (!values?.length) return "—";
  return h("div", "chiplist", values.map(value => {
    if (typeof value === "string" && /^https?:|^urn:/.test(value)) {
      return button(words(value), () => showNode(value, graph));
    }
    return tag(fmt(value));
  }));
}
function postWorkspace(path, body) {
  return read(path, {}, {method: "POST", ...(body && {
    headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)
  })});
}
function importTracking(overview, params) {
  const status = h("p", "meta");
  status.setAttribute("role", "status");
  const agent = input("e.g. docs-agent");
  const name = input("e.g. Documentation assistant");
  const role = input("e.g. Document the checkout service");
  const dependency = input("Paste the entity URI", params.get("dependency") || "");
  dependency.maxLength = 2048;
  [agent, name, role, dependency].forEach(control => { control.required = true; });
  const registration = form([
    field("Agent ID", agent), field("Agent name", name), field("Role or task", role),
    field("Dependency entity URI", dependency, true)
  ], async () => {
    const submit = registration.querySelector("button");
    submit.disabled = true;
    status.textContent = "Recording the agent’s baseline…";
    try {
      const record = await postWorkspace("/workbench/tracked-agents", {
        agent_id: agent.value.trim(), name: name.value.trim(), role: role.value.trim(),
        dependency: dependency.value.trim(), baseline: overview.version.version
      });
      shared = null;
      navTo("agents", {id: record.agent_id});
    } catch (problem) { status.textContent = problem.message; }
    finally { submit.disabled = false; }
  }, "Register agent and save baseline");
  const updates = button("Check GitHub for changes", async () => {
    updates.disabled = true;
    status.textContent = "Fetching the default branch and assessing registered agents…";
    try {
      const result = await postWorkspace("/workbench/check-project-updates");
      status.replaceChildren(result.duplicate ? "This commit was already checked. " : "Finished checking the latest commit. ",
        link("Review remediation", "remediation"));
      shared = null;
    } catch (problem) { status.textContent = problem.message; }
    finally { updates.disabled = false; }
  });
  return panel("Track agents in this import",
    "Pick an entity from Knowledge Graph that your external agent uses, then save a baseline before checking for changes.",
    h("div", "stack", registration, h("div", "actionline", updates), status));
}
async function agentsView(root, params) {
  const {overview, summary} = await ready();
  if (!root.isConnected) return;
  const id = params.get("id") || overview.agents[0]?.agent_id;
  const detail = h("div", "stack", id ? busy("Loading agent profile…") :
    empty("No registered agents. Open a versioned context store to track agent tasks and checkpoints."));
  root.replaceChildren(heading("Agent Monitoring", "See what each agent was working on and which version of the context it was using."),
    h("div", "grid rail-grid", panel("Registered agents", "Select an agent to inspect its context.",
      rows(overview.agents, item => row(item.name, item.role, () => navTo("agents", {id: item.agent_id}), "users"),
        "No agents are registered.")),
    panel("Agent context", "A checkpoint records the context available to the agent at a point in time.", detail)),
    summary.mode === "github" && overview.version && importTracking(overview, params));
  if (!id) return;
  try {
    const [response, history] = await Promise.all([read("/context/agents/" + encodeURIComponent(id)),
      read("/context/agents/" + encodeURIComponent(id) + "/snapshots")]);
    if (!detail.isConnected) return;
    const item = response.agent;
    const cp = item.checkpoint;
    const scope = cp?.graph || "";
    detail.replaceChildren(h("h3", "", item.name),
      h("div", "actionline", link("View impact analysis", "impact", {agent: id})),
      facts([["Agent ID", item.agent_id], ["Role", item.role], ["Project", words(item.project)],
        ["Assigned task", refs([item.task].filter(Boolean), scope)], ["Pinned version", cp?.version],
        ["Checkpoint coverage", cp ? (cp.complete ? "Marked complete" : "Partial") : "No checkpoint"],
        ["Dependencies", refs(item.dependencies, scope)], ["Assumptions", refs(item.assumptions, scope)],
        ["Constraints", refs(item.constraints, scope)], ["Referenced entities", refs(item.entities, scope)],
        ["Services", refs(item.services, scope)], ["Documents", refs(item.documents, scope)],
        ["Specifications", refs(item.specifications, scope)]]), h("h3", "", "Checkpoints"),
      rows(history.snapshots, snapshot => row(tinyVersion(snapshot.version), showTime(snapshot.created_at),
        () => showSnapshot(id, snapshot), "branch"), "No checkpoints recorded."),
      h("h3", "", "Assessment history"),
      rows(response.history, event => row(titleCase(event.agents[0]?.assessment), showTime(event.timestamp),
        () => navTo("drift", {event: event.id, agent: id}), "pulse"), "No assessments recorded."));
  } catch (problem) { if (detail.isConnected) detail.replaceChildren(error(problem.message, () => render(false))); }
}
function showSnapshot(agent, item) {
  inspect("Agent checkpoint", async () => {
    const sequence = item.graph.split("_").pop();
    const snapshot = await read("/context/agents/" + encodeURIComponent(agent) + "/snapshots/" + sequence, {limit: 25});
    return h("div", "stack", facts([["Agent", agent], ["Version", snapshot.metadata.version],
      ["Stored graph statements", number(snapshot.total_triples)], ["Captured", showTime(snapshot.metadata.created_at)],
      ["Covered resources", number(snapshot.metadata.coverage?.length)], ["Missing resources", number(snapshot.metadata.missing?.length)]]),
    link("Browse checkpoint graph", "graph", {graph: item.graph}),
    raw("First 25 stored facts", snapshot.facts.map(fact => fact.n3).join("\n")));
  });
}
const CATEGORY_GUIDE = [["Code drift", "Code or service contracts changed."],
  ["Specification drift", "Requirements or policies changed."],
  ["Environment drift", "A dependency or runtime environment changed."],
  ["Coordination drift", "Parallel work may conflict."],
  ["Intent drift", "A proposed change may violate a constraint."]];
function severityTone(value) {
  return /critical|high/i.test(value || "") ? "critical" : /affected|medium|defer/i.test(value || "") ? "warn" :
    /unaffected|low|succeeded|continue/i.test(value || "") ? "good" : "";
}
function factRow(result) {
  const subject = result.subject?.value;
  return row(words(result.predicate?.value), result.n3, () => inspect("Recorded fact", () => h("div", "stack",
    h("pre", "", result.n3), subject && button("Inspect entity", () => showNode(subject)))), "file");
}
function changesView(changes, limit = 12) {
  const sections = [];
  if (changes.modifications?.length) sections.push(h("section", "",
    h("h3", "", "Changed values"), ...changes.modifications.slice(0, limit).map(item =>
      h("div", "spaced", h("div", "split-diff",
        h("div", "", tag("Before", "critical"), h("pre", "", item.old.n3)),
        h("div", "", tag("After", "good"), h("pre", "", item.new.n3))),
      item.new.subject?.value && button("Inspect changed entity", () => showNode(item.new.subject.value))))));
  for (const [key, title] of [["additions", "Added facts"], ["removals", "Removed facts"]]) {
    const list = changes[key] || [];
    if (list.length) sections.push(h("section", "", h("h3", "", title),
      rows(list.slice(0, limit), factRow, "")));
  }
  return sections.length ? h("div", "stack", sections) : empty("No changed facts were recorded for this comparison.");
}
async function versionCompare(root, params) {
  const {versions} = await read("/context/versions");
  const body = h("div", "stack");
  if (versions.length < 2) {
    body.append(empty("At least two immutable versions are required for a before-and-after comparison."));
    return body;
  }
  const options = versions.map(item => [item.version, tinyVersion(item.version)]);
  const old = select(options, params.get("previous") || versions[1].version);
  const latest = select(options, params.get("latest") || versions[0].version);
  const result = h("div", "stack");
  let sequence = 0;
  async function compare() {
    const active = ++sequence;
    if (old.value === latest.value) {
      result.replaceChildren(empty("Choose two different context versions."));
      return;
    }
    result.replaceChildren(busy("Comparing stored facts…"));
    try {
      const changes = await read("/context/compare", {previous: old.value, latest: latest.value, limit: 12});
      if (!root.isConnected || active !== sequence) return;
      result.replaceChildren(facts([["Added facts", number(changes.counts.additions)],
        ["Removed facts", number(changes.counts.removals)], ["Changed values", number(changes.counts.modifications)]]),
      changesView(changes));
    } catch (problem) { if (root.isConnected && active === sequence) result.replaceChildren(error(problem.message, compare)); }
  }
  body.append(form([field("Before version", old), field("After version", latest)], compare, "Compare versions"), result);
  if (params.get("previous") && params.get("latest")) compare();
  return body;
}
async function baselineImpact(detail, requestedAgent) {
  try {
    const {overview, summary} = await ready();
    const id = requestedAgent || overview.agents[0]?.agent_id;
    const {agent} = id ? await read("/context/agents/" + encodeURIComponent(id)) : {};
    if (!detail.isConnected) return;
    if (!agent) {
      detail.replaceChildren(empty("Register an agent and save a checkpoint to start tracking its dependencies."),
        link("Open Agent Monitoring", "agents"));
      return;
    }
    const checkpoint = agent.checkpoint;
    const choice = select(overview.agents.map(item => [item.agent_id, item.name]), id);
    choice.addEventListener("change", () => navTo("impact", {agent: choice.value}));
    const scope = checkpoint?.graph || "";
    detail.replaceChildren(field("Agent", choice),
      h("h3", "", "Tracked dependency baseline"),
      empty("No change assessment has been recorded for this agent. This view shows the context being tracked."),
      facts([["Baseline version", checkpoint?.version], ["Referenced entities", refs(agent.entities, scope)],
        ["Dependencies", refs(agent.dependencies, scope)], ["Services", refs(agent.services, scope)],
        ["Documents", refs(agent.documents, scope)], ["Specifications", refs(agent.specifications, scope)]]),
      h("div", "actionline",
        checkpoint && link("Explore baseline graph", "graph", {graph: scope}),
        link(summary.mode === "github" ? "Go to Agent Monitoring to check for changes" : "Open agent profile",
          "agents", {id})));
  } catch (problem) { if (detail.isConnected) detail.replaceChildren(error(problem.message, () => render(false))); }
}
async function assessmentPage(root, params, mode) {
  const agent = params.get("agent");
  const data = await read("/context/drift", {limit: 30, before: params.get("before"),
    agent: mode === "impact" ? agent : null});
  if (!root.isConnected) return;
  const selection = params.get("event") || data.assessments[0]?.id;
  const headingConfig = {
    drift: ["Drift Detection", "Compare stored context to see which facts changed and whether an agent’s assumptions still hold."],
    impact: ["Impact Analysis", "Follow recorded dependency paths from agents to changed knowledge. A path explains why an agent may be affected."],
    remediation: ["Remediation Center", "Review what the system recommends, why it recommends it, and whether the agent received or applied the patch."]
  };
  const detail = h("div", "stack", selection ? busy("Loading recorded assessment…") : mode === "impact" ?
    busy("Loading tracked dependencies…") :
    empty("No assessments are recorded. Connect a versioned workspace and run an assessment to populate this view."));
  const assessList = rows(data.assessments, item => {
    const affected = item.agents.filter(agent => agent.assessment === "affected").length;
    return row("Assessment #" + item.id, showTime(item.timestamp) + " · " + affected + " affected",
      () => navTo(mode, {event: item.id, before: params.get("before"), agent}), "pulse");
  }, "No recorded assessments.");
  const left = panel("Assessments", "Each entry compares one published context with saved agent checkpoints.",
    h("div", "", assessList, h("div", "actionline",
      params.get("before") && link("Latest", mode, {agent}),
      data.assessments.length === 30 && link("Older", mode, {before: data.assessments.at(-1).id, agent}))));
  root.replaceChildren(heading(...headingConfig[mode]),
    h("div", "grid rail-grid", left, panel(mode === "impact" ? "Dependency paths" :
      mode === "remediation" ? "Recorded action" : "Assessment evidence",
    "Select an agent to inspect their individual outcome.", detail)));
  if (mode === "drift") {
    const comparison = h("div", "stack", busy("Loading published versions…"));
    root.append(h("div", "grid equal",
      panel("Compare context versions", "Browse added, removed, and modified RDF facts between published versions.", comparison),
      panel("What can drift?", "The assessment can report these categories when supported by evidence.", facts(CATEGORY_GUIDE))));
    versionCompare(root, params).then(view => { if (comparison.isConnected) comparison.replaceChildren(view); })
      .catch(problem => { if (comparison.isConnected) comparison.replaceChildren(error(problem.message)); });
  }
  if (!selection) {
    if (mode === "impact") await baselineImpact(detail, agent);
    return;
  }
  try {
    const event = await read("/context/drift/" + encodeURIComponent(selection));
    if (!root.isConnected) return;
    const entries = Object.entries(event.detail.agents);
    const preferred = entries.find(([, item]) => item.assessment === "affected") || entries[0];
    const chosen = entries.some(([id]) => id === params.get("agent")) ? params.get("agent") : preferred?.[0];
    const result = event.detail.agents[chosen];
    const header = h("div", "stack", h("h3", "", "Assessment #" + event.id),
      h("p", "meta", showTime(event.timestamp) + " · Version " + tinyVersion(event.detail.ground_truth?.version)),
      h("div", "actionline", entries.map(([id, item]) => {
        const choice = button(id + " · " + titleCase(item.assessment),
          () => navTo(mode, {event: event.id, agent: id, before: params.get("before")}));
        choice.setAttribute("aria-pressed", String(id === chosen));
        return choice;
      })));
    detail.replaceChildren(header);
    if (!result) { detail.append(empty("No agents were evaluated in this assessment.")); return; }
    if (mode === "impact") detail.append(impactView(root, event, chosen, result));
    if (mode === "drift") detail.append(
      h("div", "chiplist", tag(titleCase(result.assessment), severityTone(result.assessment)),
        result.categories.map(category => tag(category, "info"))),
      facts([["Severity", tag(fmt(result.path_severity), severityTone(result.path_severity))],
        ["Checkpoint version", result.checkpoint?.version], ["Recommendation", result.remediation]]),
      h("div", "actionline", link("Follow dependencies", "impact", {event: event.id, agent: chosen}),
        link("Review remediation", "remediation", {event: event.id, agent: chosen})),
      h("h3", "", "Before and after"), changesView(result.changes || {}),
      h("h3", "", "Recorded findings"), rows(result.findings || [], item => row(item.message || item.category,
        item.category, () => showFinding(item), "pulse"), "No findings were recorded."));
    if (mode === "remediation") {
      const remediation = await read("/context/drift/" + event.id + "/agents/" + encodeURIComponent(chosen) + "/remediation");
      if (detail.isConnected) detail.append(remediationView(event, chosen, result, remediation));
    }
  } catch (problem) { if (detail.isConnected) detail.replaceChildren(error(problem.message, () => render(false))); }
}
function showFinding(item, graph) {
  inspect(item.category || "Impact evidence", () => h("div", "stack",
    h("p", "", item.message || "Recorded change evidence."),
    facts([["Dependency steps", item.impact?.dependency_hops], ["Severity", item.impact?.severity],
      ["Change", item.change], ["Traversal evidence", item.impact?.weak ? "Weak link" : item.impact ? "Typed path" : "Unavailable"]]),
    item.statement?.subject?.value && button("Inspect changed entity", () => showNode(item.statement.subject.value,
      graph || item.source_graphs?.[0])),
    raw("Source witnesses and recorded path", item)));
}
function impactView(root, event, chosen, verdict) {
  const graph = event.detail.ground_truth?.version_graph;
  const findings = (verdict.findings || []).filter(item => item.impact?.path?.length);
  const container = h("div", "graph");
  const pathList = h("div", "stack");
  const selectPath = select([["all", "All recorded paths"], ...findings.map((item, i) =>
    [String(i), item.category + " · " + (i + 1)])], "all");
  const view = h("div", "stack",
    h("p", "", "Arrows follow the direction of the recorded relationship. A path can traverse an incoming link when the assessment records that direction."),
    link("Review remediation", "remediation", {event: event.id, agent: chosen}));
  if (!findings.length) {
    view.append(empty("No traversable impact path is recorded for this agent. Review the assessment for direct changes or uncertainty."),
      link("Read assessment", "drift", {event: event.id, agent: chosen}));
    return view;
  }
  view.append(field("Dependency path", selectPath), container, legend(), pathList);
  container.setAttribute("aria-label", "Recorded interactive dependency paths");
  let camera;
  function draw() {
    if (!container.isConnected) return;
    const selected = selectPath.value === "all" ? findings : [findings[Number(selectPath.value)]];
    const nodes = new Map();
    const edges = new Map();
    for (const finding of selected) {
      for (const step of finding.impact.path) {
        const from = step.subject?.value, to = step.object?.value, predicate = step.predicate?.value;
        if (!from || !to || step.object?.kind !== "iri") continue;
        for (const id of [from, to]) {
          if (!nodes.has(id)) nodes.set(id, {id, label: words(id), class: id.includes("/Agent/") ? "Agent" : "",
            graph: graph || ""});
        }
        edges.set(JSON.stringify([from, predicate, to]), {from, to, predicate, graph,
          note: "Traversal direction in this finding: " + fmt(step.direction)});
      }
    }
    camera?.destroy();
    controllers = controllers.filter(item => item !== camera);
    container.replaceChildren();
    camera = safeGraph(root, container, {nodes: [...nodes.values()], edges: [...edges.values()]},
      {compact: nodes.size < 18, onNode: openNode, onEdge: showEdge});
    pathList.replaceChildren(rows(selected, item => row(item.message || item.category,
      number(item.impact.dependency_hops) + " dependency steps recorded", () => showFinding(item, graph), "route"),
      "No path in this selection."));
  }
  selectPath.addEventListener("change", draw);
  requestAnimationFrame(draw);
  return view;
}
const ACTION_HELP = {
  "CONTINUE": "The recorded change does not require this agent to stop or discard its plan.",
  "REFRESH": "Update the relevant context while keeping the current plan.",
  "RE-BRIEF": "Review changed assumptions or constraints before continuing.",
  "RE-PLAN": "Revise the affected plan using the new context and keep reusable work.",
  "ROLLBACK": "Restore the agent’s verified checkpoint and validate against the current context.",
  "RESTART": "Start the affected agent again if targeted recovery is unavailable."
};
function promptPreview(prompt) {
  const preview = h("textarea", "remediation-prompt");
  preview.readOnly = true;
  preview.rows = 9;
  preview.value = prompt;
  const status = h("p", "meta");
  status.setAttribute("role", "status");
  const copy = button("Copy prompt", async () => {
    try {
      await navigator.clipboard.writeText(preview.value);
      status.textContent = "Prompt copied.";
    } catch (_) {
      preview.focus();
      preview.select();
      status.textContent = "Clipboard access is unavailable. Copy the selected text manually.";
    }
  });
  return h("section", "stack", h("h3", "", "Suggested agent prompt"),
    h("p", "", "Review this prompt, then paste it into the separate AI session working on this task."),
    field("Prompt preview", preview), h("div", "actionline", copy, status));
}
function remediationView(event, agent, verdict, result) {
  const patch = result.patch;
  const status = result.status || {};
  const action = result.decision_status === "deferred" ? "Decision deferred" : fmt(result.action);
  return h("div", "stack", h("div", "chiplist", tag(action, severityTone(action)),
    verdict.path_severity && tag(verdict.path_severity, severityTone(verdict.path_severity))),
    h("p", "", ACTION_HELP[action] || result.decision?.reason || "Inspect the recorded evidence and decision details."),
    facts([["Severity score", verdict.severity?.score == null ? "Unavailable" : pct(verdict.severity.score)],
      ["Score meaning", "A weighted estimate of how disruptive this change could be."],
      ["Previous version", patch?.previous_context_version], ["New version", patch?.new_context_version],
      ["Delivery", status.patch_delivery?.status || (patch ? "No receipt recorded" : "No patch")],
      ["Acknowledgment", status.agent_acknowledgement ? "Acknowledged" : (patch ? "No acknowledgment recorded" : "No patch")],
      ["Execution", result.execution?.state || "No execution recorded"],
      ["Execution error", result.execution?.error], ["Patch ID", patch?.patch_id]]),
    patch?.required_next_step && h("p", "", patch.required_next_step),
    result.prompt && promptPreview(result.prompt),
    h("div", "actionline", link("See dependency paths", "impact", {event: event.id, agent})),
    verdict.severity?.contributions && raw("Weighted severity factors", verdict.severity.contributions),
    verdict.severity_bounds && raw("Severity bounds from uncertain facts", verdict.severity_bounds),
    patch && raw("Version-linked context patch", patch), result.decision && raw("Decision evidence", result.decision));
}

const EVENT_STAGES = [
  ["Source change", "branch", "git_change worktree_observed commit_ignored"],
  ["Extraction", "layers", "extraction_completed"],
  ["Validation & publication", "shield", "validation_passed validation_failed version_published publication_timing ground_truth_published specification_published ancestor_rejected"],
  ["Drift assessment", "pulse", "assessment assessment_timing severity_decision"],
  ["Remediation", "route", "agent_notification patch_generated patch_delivery patch_acknowledged agent_acknowledgement acknowledgement_failed resume_request notification_timing"]
].map(([title, glyph, types]) => ({title, glyph, types: new Set(types.split(" "))}));

const eventStage = kind => EVENT_STAGES.findIndex(stage => stage.types.has(kind) || (
  stage.title === "Remediation" && kind.startsWith("remediation_")));
const FLOW_MILESTONES = new Set(["git_change", "extraction_completed", "validation_passed",
  "version_published", "ground_truth_published", "assessment", "remediation_recommended",
  "patch_generated", "patch_delivery", "patch_acknowledged", "agent_acknowledgement", "remediation_succeeded"]);

function eventFlow(events) {
  const stages = EVENT_STAGES.map(() => []);
  const other = [];
  for (const item of events) {
    const stage = eventStage(item.event);
    (stage === -1 ? other : stages[stage]).push(item);
  }
  const eventButton = item => {
    const agent = item.agent && (item.agent.includes("/") ? localName(item.agent) : item.agent);
    const failure = /failed|rejected/.test(item.event);
    const control = button([
      h("span", "flow-event-title" + (failure ? " critical" : ""), titleCase(item.event)),
      h("span", "flow-event-meta", "#" + item.id, agent && " · Agent " + agent),
      h("span", "flow-event-meta", showTime(item.timestamp))
    ], () => showEvent(item.id), "flow-event");
    return control;
  };
  const eventList = items => h("ul", "flow-records", items.map(item => h("li", "", eventButton(item))));
  const flow = h("ol", "event-flow", EVENT_STAGES.map((stage, index) => {
    const records = stages[index];
    const priority = item => /failed|rejected|ignored/.test(item.event) ? 0 : FLOW_MILESTONES.has(item.event) ? 1 : 2;
    const visible = [...records].sort((a, b) => priority(a) - priority(b));
    return h("li", "flow-stage",
      h("div", "flow-stage-head", h("span", "flow-glyph", icon(stage.glyph)),
        h("h3", "", stage.title), h("span", "flow-count", number(records.length))),
      records.length ? eventList(visible.slice(0, 3)) : h("p", "flow-empty", "No matching events"),
      visible.length > 3 && rawDirectory("Show " + number(visible.length - 3) + " more", eventList(visible.slice(3))));
  }));
  return h("div", "stack", flow, other.length > 0 && h("section", "flow-other",
    h("h3", "", "Other journal activity"),
    h("p", "meta", "Setup, checkpoints, or events spanning multiple stages."),
    eventList(other.slice(0, 4)),
    other.length > 4 && rawDirectory("Show " + number(other.length - 4) + " more", eventList(other.slice(4)))));
}

async function eventView(root, params) {
  const result = await read("/context/events", {limit: 30, before: params.get("before"), details: false});
  if (!root.isConnected) return;
  const events = result.events.slice().reverse();
  const filter = select([["", "All event types"], ...[...new Set(events.map(item => item.event))].map(key => [key, titleCase(key)])], params.get("type"));
  let view = params.get("view") === "list" ? "list" : "flow";
  const log = h("div", "stack");
  const note = h("p", "meta");
  const paging = h("div", "actionline");
  const toggle = h("div", "actionline");
  toggle.setAttribute("role", "group");
  toggle.setAttribute("aria-label", "Timeline view");
  const modes = [["flow", "Flow chart"], ["list", "Chronological list"]].map(([key, label]) => {
    const control = button(label, () => { view = key; applyView(); });
    toggle.append(control);
    return [key, control];
  });
  function applyView() {
    params.set("view", view);
    if (filter.value) params.set("type", filter.value);
    else params.delete("type");
    history.replaceState(null, "", "#events?" + params.toString());
    displayLog();
  }
  function displayLog() {
    for (const [key, control] of modes) control.setAttribute("aria-pressed", String(view === key));
    const matching = events.filter(item => !filter.value || item.event === filter.value);
    note.textContent = view === "flow" ?
      "Arrows show the usual workflow. Each stage groups events from this page, which may contain several runs." :
      "Newest events first. Event IDs show the exact recorded order.";
    log.replaceChildren(matching.length && view === "flow" ? eventFlow(matching) :
      rows(matching, eventRow, "No matching events on this page. Check the filters or open a workspace with a recorded journal."));
    paging.replaceChildren(...[
      params.get("before") && link("Latest events", "events", {view}),
      result.next_before && link("Older events", "events", {before: result.next_before, view})
    ].filter(Boolean));
  }
  filter.addEventListener("change", applyView);
  root.replaceChildren(heading("Event Timeline", "The audit journal records what happened and when. Select an entry to inspect its original details."),
    panel("Recorded events", "Filters apply to the current page.", h("div", "stack",
      h("div", "timeline-controls", toggle, field("Event type", filter)), note, log, paging)));
  displayLog();
}


async function evaluationView(root) {
  const evidence = await read("/workbench/evaluation");
  if (!root.isConnected) return;
  const tests = evidence.test_runs.clean_final;
  const ofbiz = evidence.ofbiz;
  const hybrid = evidence.cuad.methods?.hybrid;
  const strict = evidence.bridges.strict_verified;
  const local = evidence.timing.filter(item => item.stage === "local_drift").sort((a, b) => Number(a.workload) - Number(b.workload));
  const maxTime = Math.max(1, ...local.map(item => item.median_ms));
  const chart = h("div", "stack", local.map(item => {
    const bar = h("progress", "latency");
    bar.max = maxTime;
    bar.value = item.median_ms;
    bar.setAttribute("aria-label", item.workload + " stored facts, median runtime");
    return h("div", "latency-row", h("span", "", number(item.workload) + " facts"),
      bar, h("strong", "", number(Math.round(item.median_ms)) + " ms"),
      h("small", "", "95th percentile " + number(Math.round(item.p95_ms)) + " ms · " + item.n + " runs"));
  }));
  const reviewRow = (title, reason) => h("div", "", h("h3", "", title), h("p", "", reason));
  root.replaceChildren(heading("Evaluation", "Read published checks and benchmarks for this research prototype. These results describe the recorded experiments.", "Offline evidence"),
    h("div", "metrics",
      metric("Clean-suite passes", number(tests?.passed), "Tests that passed in the recorded Windows run.", "shield"),
      metric("OFBiz inventory coverage", pct(ofbiz.inventory.coverage.value), "Reference declarations found in the scored XML and Java scope.", "layers"),
      metric("CUAD excerpt accuracy", pct(hybrid?.semantic_accuracy), "Correct governing-law excerpt selections on the sampled task.", "file"),
      metric("Verified query answers", number(strict.query_accuracy.hits) + " / " + number(strict.query_accuracy.n),
        "Predefined questions answered under strict evidence rules.", "graph", "", "warn")),
    h("div", "grid",
      panel("Drift detection latency", "Median is the typical middle time. The 95th percentile shows how long slower runs took.", chart),
      panel("Acceptance test record", "Recorded test run tied to commit " + evidence.acceptance_commit.slice(0, 8) + ".", tests ?
        h("div", "stack", facts([["Passed", number(tests.passed)], ["Skipped", number(tests.skipped)],
          ["Failures", number(tests.failed)], ["Errors", number(tests.errors)],
          ["Wall time", number(Math.round(tests.duration_seconds)) + " s"]]),
        raw("Skipped and failing test details", tests.issues)) : empty("No clean-suite run was included."))),
    h("div", "grid equal",
      panel("Benchmarked extraction", "Cold run on Order, Accounting, and Party modules using real OFBiz source.",
        h("div", "stack", facts([["Graph statements", number(ofbiz.triples)], ["Elapsed time", number(Math.round(ofbiz.wall_seconds)) + " s"],
          ["Peak process memory", number(Math.round(ofbiz.peak_bytes / 1048576)) + " MiB"],
          ["Reference declarations", number(ofbiz.inventory.coverage.n)],
          ["Repeatable verdicts", evidence.determinism.verdicts.identical ?
            evidence.determinism.verdicts.runs + " identical runs" : "Hashes differ"]]),
        raw("Inventory limitations", ofbiz.limitations))),
      panel("Research limitations", "Use the measured scope when interpreting results.", h("div", "stack",
        reviewRow("Open-ended business claims", evidence.semantic_review.reason),
        reviewRow("Real cross-source bridges", evidence.bridge_review.reason),
        reviewRow("SEC filings", evidence.edgar.reason),
        reviewRow("Three-agent live run", "The published live demonstration uses one model-driven agent and two observer profiles."),
        reviewRow("Strict graph validation", strict.validation.shacl_conforms ? "The strict reference fixture passed SHACL." :
          "The strict reference fixture failed SHACL graph constraints.")))));
}

const EXTENSION_MILESTONES = {
  planning_started: "Planning started", plan_ready: "Agent assignments proposed", plan_approved: "Plan approved",
  planning_failed: "Planning failed", plan_files_unavailable: "Planned files unavailable",
  agent_started: "Agent started work", agent_accepted: "Draft accepted after checks", agent_failed: "Agent could not finish",
  agent_blocked: "Agent paused for a failed dependency", conflict: "Drift found", cancelled: "Run cancelled",
  review_required: "Human review requested", review_resolved: "Review concern resolved", review_ready: "Draft ready for review",
  run_failed: "Run failed", changes_applied: "Reviewed edits applied", apply_failed: "Apply blocked",
  corrective_prompt_sent: "Corrective prompt sent", corrective_response_received: "Revised draft received",
  graph_context_loaded: "Graph facts supplied to agent", graph_context_changed: "Relevant graph facts changed"
};
const EXTENSION_ACTIONS = {
  "RE-BRIEF": "Re-brief requested", "RE-PLAN": "Re-plan requested", ROLLBACK: "Draft rolled back",
  TERMINATE: "Agent terminated"
};
const EXTENSION_FINDINGS = {
  "stale-input": "Source changed while the agent was working",
  "graph-context-changed": "Relevant context graph facts changed",
  "out-of-scope": "Proposed change exceeded the assignment",
  "duplicate-edit": "The draft edited the same file twice",
  "peer-conflict": "The draft conflicted with another agent’s work",
  "protected-contract": "A protected signature would change",
  "semantic-review": "The review found a possible mismatch with the task"
};
const EXTENSION_STAGES = [
  ["Planning and context", "branch", new Set(["planning_started", "plan_ready", "plan_approved",
    "planning_failed", "plan_files_unavailable", "agent_started", "graph_context_loaded"])],
  ["Drift and recovery", "route", new Set(["conflict", "action", "graph_context_changed",
    "corrective_prompt_sent", "corrective_response_received", "agent_blocked"])],
  ["Review and outcome", "shield", new Set(["agent_accepted", "agent_failed", "review_required", "review_resolved",
    "review_ready", "changes_applied", "run_failed", "cancelled", "apply_failed"])]
];

function extensionTitle(detail) {
  return (detail.type === "action" && EXTENSION_ACTIONS[detail.action]) || EXTENSION_MILESTONES[detail.type] || titleCase(detail.type);
}

function extensionSeverity(score) {
  if (!score) return "Not assessed";
  return score.lower === score.upper ? pct(score.upper) : pct(score.lower) + "–" + pct(score.upper);
}

function extensionEvent(item) {
  const detail = item.detail;
  const findings = (detail.findings || []).map(code => EXTENSION_FINDINGS[code] || words(code));
  const note = [detail.agent, ...findings, detail.severity ? extensionSeverity(detail.severity) + " severity" : "",
    detail.fact_count != null ? number(detail.fact_count) + " graph facts" : "", showTime(detail.client_time || item.timestamp)]
    .filter(Boolean).join(" · ");
  return row(extensionTitle(detail), note, () => inspect(extensionTitle(detail), () => h("div", "stack",
    facts([["Agent", detail.agent || "Run-wide"], ["Action", detail.action], ["Severity",
      detail.severity ? extensionSeverity(detail.severity) : null], ["Graph version", detail.graph_version],
      ["Graph facts supplied", detail.fact_count], ["Recovery attempt", detail.attempt],
      ["From VS Code", showTime(detail.client_time)], ["Recorded by website", showTime(item.timestamp)]]),
    findings.length ? h("ul", "", findings.map(finding => h("li", "", finding))) : null,
    raw("Audit event", item))));
}

function extensionTimeline(events, agent, expanded) {
  const ordered = events.filter(item => !agent || item.detail.agent === agent).sort((a, b) => a.detail.seq - b.detail.seq);
  if (!ordered.length) return empty("No milestones recorded for this selection.");
  return h("div", "extension-timeline", EXTENSION_STAGES.map(([title, glyph, types]) => {
    const items = ordered.filter(item => types.has(item.detail.type));
    if (!items.length) return null;
    const older = items.length > 5 ? rawDirectory("Show earlier " + title.toLowerCase() + " milestones",
      rows(items.slice(0, -5), extensionEvent, ""), expanded.has(title)) : null;
    if (older) older.addEventListener("toggle", () => older.open ? expanded.add(title) : expanded.delete(title));
    return h("section", "extension-stage", h("div", "extension-stage-heading", icon(glyph), h("h3", "", title),
      tag(number(items.length))), older, rows(items.slice(-5), extensionEvent, ""));
  }));
}

function recoveryChips(actions) {
  const counts = {};
  for (const {action} of actions) if (action) counts[action] = (counts[action] || 0) + 1;
  return Object.keys(counts).length ? h("div", "chiplist", Object.entries(counts).map(([action, count]) =>
    tag((EXTENSION_ACTIONS[action] || "Recovery action") + " · " + count, action === "TERMINATE" ? "critical" : "warn"))) : null;
}

function extensionAgentCard(name, state, detail, selectAgent) {
  const assignment = detail.assignment;
  return h("article", "extension-agent", h("div", "extension-agent-heading", h("h3", "", name),
    tag(titleCase(state), {started: "info", recovering: "warn", accepted: "good", terminated: "critical", failed: "critical"}[state])),
    assignment?.role && h("p", "meta", assignment.role),
    h("p", "extension-task", assignment?.task || "Assignment text was not shared."),
    h("div", "extension-agent-scores",
      h("div", "", h("p", "meta", "Latest severity"), h("strong", "", extensionSeverity(detail.severity))),
      h("div", "", h("p", "meta", "Highest observed"), h("strong", "", extensionSeverity(detail.peak_severity)))),
    facts([["Depends on", assignment?.dependencies?.length ? assignment.dependencies.join(", ") : assignment ? "None" : null],
      ["Planned reads", assignment?.read_count], ["Planned edits", assignment?.write_count],
      ["Proposed files", detail.proposed_files],
      ["Graph facts supplied", detail.fact_count], ["Last activity", detail.last_activity ? showTime(detail.last_activity) : null]]),
    recoveryChips(detail.actions || []),
    h("div", "actionline", button("View " + name + " timeline", () => selectAgent(name))));
}

async function extensionView(root) {
  const {overview} = await ready();
  if (!root.isConnected) return;
  const analytics = h("div", "stack", busy("Loading recent extension activity…"));
  const codeBox = h("div", "stack");
  const pairStatus = h("p", "meta");
  pairStatus.setAttribute("role", "status");
  const pair = button("Create VS Code connection code", async () => {
    pair.disabled = true;
    try {
      const response = await read("/workbench/extension/pair", {}, {method: "POST"});
      const code = "atlas1:" + btoa(JSON.stringify({base: location.origin + workspaceBase, token: response.token}))
        .replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
      const control = h("input", "mono");
      control.readOnly = true;
      control.value = code;
      const copy = button("Copy connection code", async () => {
        try {
          await navigator.clipboard.writeText(control.value);
          pairStatus.textContent = "Copied. In VS Code, click Add website connection, paste the code, and press Enter.";
        } catch {
          control.focus();
          control.select();
          pairStatus.textContent = "Copy the selected text, then paste it into Context Atlas Agents in VS Code.";
        }
      });
      codeBox.replaceChildren(field("Connection code", control, true), copy);
      pairStatus.textContent = "This code connects VS Code to this workspace. Treat it as private.";
    } catch (problem) { pairStatus.textContent = problem.message; }
    finally { pair.disabled = false; }
  });
  root.replaceChildren(heading("Extension Analytics", "Watch the agents that Context Atlas creates in VS Code and see how they respond to drift."),
    panel("Connect VS Code", "Open the matching project in VS Code. The extension can use relevant facts from this workspace's graph.",
      overview.version ? h("div", "stack", pair, pairStatus, codeBox) :
        h("div", "stack", empty("Import a project or open a versioned context store to connect the extension."),
          link("Import project", "import"))),
    panel("Live extension activity", "Inspect agent assignments, scores, and decisions from paired VS Code sessions in this workspace.", analytics));
  let sequence = 0;
  let selectedRun = "";
  let selectedAgent = "";
  let current;
  const expanded = new Set();
  const runChooser = select([["", "Follow latest run"]], "");
  const agentChooser = select([["", "All agents"]], "");
  const timeline = h("div", "stack");
  runChooser.addEventListener("change", () => {
    selectedRun = runChooser.value;
    selectedAgent = "";
    expanded.clear();
    refresh();
  });
  agentChooser.addEventListener("change", () => selectAgent(agentChooser.value));

  function selectAgent(agent) {
    selectedAgent = agent;
    agentChooser.value = agent;
    drawTimeline();
    timeline.scrollIntoView({block: "nearest"});
  }

  function drawTimeline() {
    timeline.replaceChildren(extensionTimeline(current.events, selectedAgent, expanded));
  }

  function renderActivity(data) {
    const run = data.run;
    if (!run) {
      analytics.replaceChildren(empty("No extension activity recorded. Pair VS Code and start an agent run."));
      return;
    }
    if (current?.run?.id !== run.id) {
      selectedAgent = "";
      expanded.clear();
    }
    current = data;
    const agents = Object.entries(run.agents);
    if (!Object.hasOwn(run.agents, selectedAgent)) selectedAgent = "";
    const choices = [["", "Follow latest run"], ...data.runs.map(item => [item.id,
      item.id.slice(0, 8) + " · " + showTime(item.started_at || item.last_seen)])];
    if (selectedRun && !choices.some(([id]) => id === selectedRun)) choices.push([selectedRun, selectedRun.slice(0, 8)]);
    runChooser.replaceChildren(...choices.map(([value, label]) => new Option(label, value)));
    runChooser.value = selectedRun;
    agentChooser.replaceChildren(new Option("All agents", ""), ...agents.map(([name]) => new Option(name, name)));
    agentChooser.value = selectedAgent;
    const recoveries = Object.values(run.agent_details).flatMap(item => item.actions || []);
    analytics.replaceChildren(h("div", "toolbar", field("Run", runChooser)),
      h("div", "metrics",
        metric("Agents", number(agents.length), "Agents reported for this run.", "users"),
        metric("Running agents", number(agents.filter(([, state]) => ["started", "recovering"].includes(state)).length),
          "Agents working or recovering from drift.", "pulse"),
        metric("Drift findings", number(run.conflicts), "Recorded conflicts, including findings that require review.", "route"),
        metric("Recovery actions", number(run.actions), "Re-briefs, re-plans, rollbacks, and terminations.", "shield")),
      recoveryChips(recoveries),
      facts([["Run ID", run.id], ["Run status", extensionTitle({type: run.state})], ["Gemini model", run.model],
        ["Graph version", run.graph_version], ["Files inventoried", run.inventory_files], ["Files proposed", run.proposed_files],
        ["Review items", run.review_items], ["Files applied", run.applied_files], ["Last event", showTime(run.last_seen)]]),
      h("h3", "", "Agents and assignments"),
      h("p", "meta", "Latest severity reflects the last recorded check. A range means the evidence did not support a single score."),
      agents.length ? h("div", "extension-agent-grid", agents.map(([name, state]) =>
        extensionAgentCard(name, state, run.agent_details[name] || {}, selectAgent))) :
        empty("The plan has not reported any agents yet."),
      h("div", "stack", h("div", "extension-agent-heading", h("h3", "", "Agent timeline"), field("Filter timeline by agent", agentChooser)),
        h("p", "meta", "Milestones are grouped by stage. Select an event to see its evidence and timestamp."), timeline));
    drawTimeline();
  }

  async function refresh() {
    if (!root.isConnected) return;
    const requested = ++sequence;
    try {
      const data = await read("/workbench/extension/activity", {run: selectedRun});
      if (!root.isConnected || requested !== sequence) return;
      renderActivity(data);
    } catch (problem) {
      if (root.isConnected && requested === sequence) analytics.replaceChildren(error(problem.message, refresh));
    }
  }
  extensionRefresh = refresh;
  await refresh();
}
const IMPORT_STAGES = {
  queued: "Waiting to start",
  fetching: "Fetching the default GitHub branch",
  extracting: "Extracting and validating the knowledge graph",
  ready: "Knowledge graph ready",
  failed: "Import failed"
};

function importView(root) {
  const url = h("input");
  url.type = "url";
  url.placeholder = "https://github.com/owner/repository";
  url.maxLength = 300;
  url.required = true;
  const submit = h("button", "button primary", "Generate knowledge graph", icon("arrow"));
  submit.type = "submit";
  const inputForm = h("form", "toolbar import-form", field("Public GitHub repository URL", url, true), submit);
  const status = h("div", "stack");
  status.setAttribute("aria-live", "polite");
  const limitsNote = h("p", "meta");
  const history = h("div", "stack", busy("Reading saved imports…"));
  root.replaceChildren(
    heading("Import a GitHub project", "Fetch the latest commit on a public repository’s default branch and build a separate context graph."),
    h("div", "grid", panel("Repository", "Indexes committed files and extracts deeper structure where supported. The import reads source code without running it.",
      h("div", "stack", inputForm, limitsNote, status)),
    panel("Recent imports", "Reopen completed graphs or check an import in progress.", history)));

  function showStatus(job) {
    const statusText = IMPORT_STAGES[job.status] || job.status;
    status.replaceChildren(job.status === "failed" ? error(job.error || statusText) :
      h("div", "stack", tag(statusText, job.status === "ready" ? "good" : "info"),
        h("p", "", job.repo),
        job.files != null && h("p", "meta", number(job.files) + " regular files fetched"),
        job.sources_processed != null && h("p", "meta", number(job.sources_processed) + " files indexed")));
  }
  async function follow(job, openWhenReady) {
    try {
      while (root.isConnected) {
        showStatus(job);
        if (job.status === "ready") {
          if (openWhenReady) {
            location.assign(job.workspace + "#graph");
          } else status.append(workspaceLink(job));
          return;
        }
        if (job.status === "failed") return;
        await new Promise(resolve => setTimeout(resolve, 850));
        if (root.isConnected) job = await read("/workbench/imports/" + job.id, {}, {shared: true});
      }
    } finally {
      submit.disabled = false;
    }
  }
  function workspaceLink(job) {
    const anchor = h("a", "button", "Open graph", icon("arrow"));
    anchor.href = job.workspace + "#graph";
    return anchor;
  }
  async function refreshHistory() {
    try {
      const result = await read("/workbench/imports", {}, {shared: true});
      if (!root.isConnected) return;
      if (result.limits) {
        const {max_files, max_total_mib, max_file_mib} = result.limits;
        limitsNote.textContent = "Import limits · " + number(max_files) + " entries · " +
          number(max_total_mib) + " MiB total · " + number(max_file_mib) + " MiB per file";
      }
      history.replaceChildren(rows(result.imports, job => row(job.repo,
        (IMPORT_STAGES[job.status] || job.status) + " · " + showTime(job.created_at),
        () => {
          if (job.status === "ready") location.assign(job.workspace + "#graph");
          else follow(job, false).catch(problem => status.replaceChildren(error(problem.message)));
        }, "branch"), "No repositories have been imported."));
    } catch (problem) {
      if (root.isConnected) history.replaceChildren(error(problem.message, refreshHistory));
    }
  }
  inputForm.addEventListener("submit", async event => {
    event.preventDefault();
    submit.disabled = true;
    status.replaceChildren(busy("Submitting repository…"));
    try {
      const job = await read("/workbench/imports", {}, {shared: true, method: "POST",
        headers: {"Content-Type": "application/json"}, body: JSON.stringify({url: url.value})});
      await follow(job, true);
      if (root.isConnected) refreshHistory();
    } catch (problem) {
      if (root.isConnected) status.replaceChildren(error(problem.message));
    } finally { submit.disabled = false; }
  });
  refreshHistory();
}
const VIEWS = {overview: overviewView, import: importView, sources: sourcesView, extraction: extractionView, graph: graphView,
  agents: agentsView, drift: (root, params) => assessmentPage(root, params, "drift"),
  impact: (root, params) => assessmentPage(root, params, "impact"),
  remediation: (root, params) => assessmentPage(root, params, "remediation"), events: eventView,
  evaluation: evaluationView, extension: extensionView};
function navigation() {
  const nav = $("navigation");
  for (const [group, sections] of NAV) {
    nav.append(h("p", "nav-group", group));
    for (const [id, label, glyph] of sections) {
      const a = h("a", "nav-link", icon(glyph), h("span", "nav-text", label));
      a.href = "#" + id;
      a.dataset.view = id;
      a.setAttribute("aria-label", label);
      a.title = label;
      nav.append(a);
    }
  }
}
function render(moveFocus) {
  const [requested, rawParams = ""] = window.location.hash.slice(1).split("?");
  if (requested === "workspace") { ws.focus(); return; }
  const name = Object.hasOwn(VIEWS, requested) ? requested : "overview";
  const params = new URLSearchParams(rawParams);
  const navigationChanged = name !== activeRoute;
  activeRoute = name;
  if (moveFocus && $("inspector").open) $("inspector").close();
  for (const controller of controllers) controller.destroy();
  controllers = [];
  const root = h("div", "page", busy("Loading workspace…"));
  ws.replaceChildren(root);
  for (const link of $("navigation").querySelectorAll("a")) {
    if (link.dataset.view === name) {
      link.setAttribute("aria-current", "page");
      $("location").textContent = link.title;
    } else link.removeAttribute("aria-current");
  }
  if (moveFocus && navigationChanged) ws.focus();
  Promise.resolve(VIEWS[name](root, params)).catch(problem => {
    if (root.isConnected) root.replaceChildren(error(problem.message, () => render(false)));
  });
}
const small = matchMedia("(max-width: 720px)");
const shell = document.querySelector(".shell");
function updateNavigation() {
  $("sidebar").inert = small.matches && !shell.classList.contains("mobile-open");
  $("nav-toggle").setAttribute("aria-expanded", String(small.matches ?
    shell.classList.contains("mobile-open") : !shell.classList.contains("collapsed")));
}
$("nav-toggle").addEventListener("click", () => {
  shell.classList.toggle(small.matches ? "mobile-open" : "collapsed");
  updateNavigation();
});
$("navigation").addEventListener("click", () => {
  shell.classList.remove("mobile-open");
  updateNavigation();
});
$("refresh").addEventListener("click", () => { shared = null; render(false); });
small.addEventListener("change", updateNavigation);
$("inspector").addEventListener("click", event => {
  if (event.target === $("inspector")) $("inspector").close();
});
window.addEventListener("hashchange", () => render(true));
window.addEventListener("pagehide", () => stream?.close());
navigation();
if (workspaceBase) $("classic-link").href = workspaceBase + "/dashboard";
updateNavigation();
ready().catch(() => {});
render(false);

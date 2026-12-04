"use strict";

(() => {
  let controller, stream, timer, cursor = 0, selectedAgent, selectedDrift, selectedEvent, selectedSnapshot;
  let older, timeline = [], versionList = [], initialized = false, compareRequest = 0;
  const detailControllers = new Map();
  const lists = new Map();
  const pendingEvents = new Set();
  const scope = location.pathname.match(/^(\/projects\/[0-9a-f]{32})(?:\/|$)/)?.[1] || "";
  const base = scope + "/context";
  const params = values => new URLSearchParams(values);
  const url = value => encodeURIComponent(value);
  const readableEvent = value => String(value || "").replaceAll("_", " ");
  const stamp = value => {
    if (!value) return "Unavailable";
    const date = new Date(value);
    return Number.isNaN(date.valueOf()) ? String(value) : date.toLocaleString();
  };
  const visibleValue = value => value === null || value === undefined || value === "" ? "Unavailable" : String(value);
  const status = (message, retry = false) => {
    $("streamStatus").textContent = message;
    $("monitorRetry").hidden = !retry;
  };
  function button(label, action, pressed) {
    const item = element("button", label);
    item.type = "button";
    if (pressed !== undefined) item.setAttribute("aria-pressed", String(pressed));
    item.addEventListener("click", action);
    return item;
  }
  function listing(id, values, render, empty) {
    const list = $(id);
    const signature = JSON.stringify([values, empty]);
    if (signature === lists.get(id)) return;
    lists.set(id, signature);
    const active = list.contains(document.activeElement) ? document.activeElement.textContent : null;
    const rows = values.map(value => {
      const row = element("li");
      row.append(render(value)); return row;
    });
    list.replaceChildren(...(rows.length ? rows : [element("li", empty)]));
    if (active) [...list.querySelectorAll("button")].find(item => item.textContent === active)?.focus({preventScroll: true});
  }
  function selectIn(list, clicked) {
    for (const item of $(list).querySelectorAll("button[aria-pressed]")) {
      item.setAttribute("aria-pressed", String(item === clicked));
    }
  }
  function facts(panel, title, pairs) {
    panel.append(element("h4", title));
    const dl = element("dl");
    for (const [key, value] of pairs) dl.append(element("dt", key), element("dd", visibleValue(value)));
    panel.append(dl);
  }
  function raw(panel, label, value) {
    const detail = element("details");
    detail.append(element("summary", label), element("pre", typeof value === "string" ? value : JSON.stringify(value, null, 2)));
    panel.append(detail);
    return detail;
  }
  async function read(path, signal) {
    return getJSON(path, signal ? AbortSignal.any([signal, AbortSignal.timeout(10000)]) : AbortSignal.timeout(10000));
  }
  async function show(id, path, render) {
    detailControllers.get(id)?.abort();
    const request = new AbortController();
    detailControllers.set(id, request);
    const panel = $(id);
    panel.setAttribute("aria-busy", "true");
    panel.replaceChildren(element("p", "Loading…"));
    try {
      const result = await read(path, request.signal);
      if (detailControllers.get(id) !== request) return;
      panel.replaceChildren();
      render(panel, result);
    } catch (_) {
      if (detailControllers.get(id) !== request) return;
      panel.replaceChildren(element("p", "Could not load these details."), button("Retry", () => show(id, path, render)));
    } finally {
      if (detailControllers.get(id) === request) panel.setAttribute("aria-busy", "false");
    }
  }
  function showGraph(graph) {
    const select = $("graphFilter");
    if (![...select.options].some(item => item.value === graph)) select.add(new Option(graph, graph));
    select.value = graph;
    select.dispatchEvent(new Event("change", {bubbles: true}));
    $("explorer").scrollIntoView({block: "start"});
  }

  function showAgent(key, clicked) {
    if (key !== selectedAgent) selectedSnapshot = null;
    selectedAgent = key;
    if (clicked) selectIn("agentList", clicked);
    show("agentDetails", `${base}/agents/${url(key)}`, (panel, response) => {
      const profile = response.agent;
      const checkpoint = profile.checkpoint;
      facts(panel, profile.name, [
        ["Role", profile.role], ["Assigned task", localName(profile.task)], ["Context version", checkpoint?.version],
        ["Snapshot created", stamp(checkpoint?.created_at)],
        ["Snapshot completeness", checkpoint ? (checkpoint.complete ? "Complete" : "Incomplete") : "No checkpoint"]
      ]);
      if (checkpoint) {
        const label = element("label", "Agent snapshot ");
        const select = element("select");
        select.setAttribute("aria-label", "Agent snapshot");
        label.append(select); panel.append(label);
        const content = element("div"); panel.append(content);
        const load = async graph => {
          const active = graph.split("_").pop();
          selectedSnapshot = graph;
          content.replaceChildren(element("p", "Loading checkpoint…"));
          try {
            const snapshot = await read(`${base}/agents/${url(key)}/snapshots/${url(active)}?limit=25`);
            if (!content.isConnected || key !== selectedAgent || graph !== selectedSnapshot) return;
            const meta = snapshot.metadata;
            content.replaceChildren();
            facts(content, "Checkpoint", [["Version", meta.version], ["Created", stamp(meta.created_at)],
              ["Completeness", meta.complete ? "Complete" : "Incomplete"], ["RDF facts", snapshot.total_triples],
              ["Covered resources", meta.coverage?.length], ["Missing resources", meta.missing?.length]]);
            content.append(button("View snapshot in graph", () => showGraph(graph)));
            raw(content, "Stored facts and available provenance (preview)", snapshot.facts.map(item => item.n3).join("\n") || "No stored facts.");
          } catch (_) {
            if (content.isConnected && graph === selectedSnapshot) {
              content.replaceChildren(element("p", "Could not load this checkpoint."), button("Retry checkpoint", () => load(graph)));
            }
          }
        };
        read(`${base}/agents/${url(key)}/snapshots`).then(({snapshots}) => {
          if (!content.isConnected || key !== selectedAgent) return;
          for (const item of snapshots) select.add(new Option(`${item.version} · ${stamp(item.created_at)}`, item.graph));
          select.value = snapshots.some(item => item.graph === selectedSnapshot) ? selectedSnapshot : checkpoint.graph;
          select.addEventListener("change", () => load(select.value));
          load(select.value);
        }).catch(() => {
          if (content.isConnected) content.replaceChildren(element("p", "Could not list checkpoints."));
        });
      }
      panel.append(element("h4", "Recent drift history"));
      if (!response.history.length) panel.append(element("p", "No assessments recorded for this agent."));
      for (const item of response.history) {
        const outcome = item.agents[0];
        panel.append(button(`${stamp(item.timestamp)} · ${outcome.categories.join(", ") || outcome.assessment}`,
          () => showDrift(item.id, key)));
      }
    });
  }

  function showRemediation(event, key) {
    show("remediationDetails", `${base}/drift/${event}/agents/${url(key)}/remediation`, (panel, result) => {
      const patch = result.patch;
      facts(panel, key, [["Recommended action", result.decision_status === "deferred" ? "Deferred" : result.action],
        ["Previous version", patch?.previous_context_version], ["New version", patch?.new_context_version],
        ["Delivery", result.status.patch_delivery?.status || (patch ? "No receipt recorded" : "No patch")],
        ["Acknowledgement", result.status.agent_acknowledgement ? "Acknowledged" : (patch ? "Pending" : "Not required")],
        ["Resume request", result.status.resume_request?.status],
        ["Execution", result.execution?.state || (patch ? "No execution recorded" : null)],
        ["Execution error", result.execution?.error]]);
      if (!patch) {
        panel.append(element("p", result.decision?.reason || "No context patch was generated."));
        return;
      }
      panel.append(element("p", patch.required_next_step || "Review the recorded recommendation."));
      raw(panel, "Impact evidence", patch.evidence || patch.impact_explanation || []);
      raw(panel, "Context patch (JSON)", patch);
    });
  }
  function showDrift(event, key, clicked) {
    selectedDrift = {event, key};
    if (clicked) selectIn("driftList", clicked);
    showRemediation(event, key);
    show("driftDetails", `${base}/drift/${event}`, (panel, row) => {
      const entry = row.detail.agents[key];
      if (!entry) {
        panel.append(element("p", "This agent is absent from the assessment."));
        return;
      }
      const categories = entry.categories.join(", ") || entry.assessment;
      facts(panel, categories, [["Agent", key], ["Event time", stamp(row.timestamp)], ["Severity", entry.path_severity],
        ["Heuristic score", entry.severity?.score], ["Context version", row.detail.ground_truth.version]]);
      const summary = entry.findings || [];
      if (!summary.length) panel.append(element("p", entry.assessment === "indeterminate" ?
        "There is insufficient evidence to confirm drift." : "No confirmed drift in this comparison."));
      for (const finding of summary.slice(0, 6)) panel.append(element("p", finding.message));
      raw(panel, "Changed facts", entry.changes || {});
      raw(panel, "Impact explanation and source evidence", summary);
      if (entry.severity) raw(panel, "Severity factors", entry.severity);
      if (entry.severity_bounds) raw(panel, "Severity bounds", entry.severity_bounds);
    });
  }
  function showEvent(id, clicked) {
    selectedEvent = id;
    if (clicked) selectIn("eventList", clicked);
    show("eventDetails", `${base}/events/${id}`, (panel, event) => {
      facts(panel, readableEvent(event.event), [["Time", stamp(event.timestamp)], ["Event ID", event.id]]);
      raw(panel, "Recorded event", event.detail);
    });
  }
  function renderTimeline() {
    listing("eventList", timeline, row => button(`${stamp(row.timestamp)} · ${readableEvent(row.event)}${row.agent ? ` · ${row.agent}` : ""}`,
      click => showEvent(row.id, click.currentTarget), selectedEvent === row.id), "No audit events recorded.");
    $("olderEvents").hidden = !older;
  }
  function renderVersions(items) {
    const matched = items.map(item => item.version).join("|");
    if (versionList.map(item => item.version).join("|") === matched && initialized) return;
    versionList = items;
    for (const id of ["versionPrevious", "versionNew"]) {
      const select = $(id);
      const old = select.value;
      select.replaceChildren();
      for (const item of items) select.add(new Option(item.version, item.version));
      if (items.some(item => item.version === old)) select.value = old;
      else if (id === "versionPrevious" && items.length > 1) select.selectedIndex = 1;
    }
    $("compareVersions").disabled = items.length < 2;
    $("viewVersionGraph").disabled = !items.length;
    $("versionDiff").replaceChildren(element("p", items.length < 2 ?
      "Two published versions are required for comparison." : "Choose two versions to compare their facts."));
  }
  function connect(after) {
    if (stream) return;
    cursor = after;
    stream = new EventSource(`${base}/stream?after=${after}`);
    stream.onopen = () => status("Connected to the recorded event stream.");
    stream.onerror = () => {
      status("Event stream interrupted. Reconnecting…", true);
      scheduleRefresh();
    };
    stream.onmessage = message => {
      cursor = Math.max(cursor, Number(message.lastEventId) || 0);
      pendingEvents.add(JSON.parse(message.data).event);
      // A burst of publication and delivery events should refresh the view once.
      scheduleRefresh();
    };
  }
  function scheduleRefresh() {
    clearTimeout(timer);
    timer = setTimeout(refresh, 250);
  }
  let lastVersion;
  async function refresh() {
    controller?.abort();
    const request = new AbortController();
    controller = request;
    try {
      const [overview, versions, drift, events] = await Promise.all([
        read(base + "/overview", request.signal), read(base + "/versions", request.signal),
        read(base + "/drift", request.signal), read(base + "/events?details=false", request.signal)
      ]);
      if (controller !== request) return;
      const version = overview.version?.version;
      for (const [id, value] of Object.entries({
        totalEntities: overview.statistics.entities, totalRelationships: overview.statistics.relationships,
        monitorVersion: version || "Unversioned", monitorAgents: overview.agent_count,
        monitorActive: overview.active_drift,
        monitorExtraction: overview.latest_extraction ? readableEvent(overview.latest_extraction.event) : "No extraction recorded"
      })) $(id).textContent = value;
      $("monitorVersion").title = version || "";
      listing("agentList", overview.agents, item => button(`${item.name} · ${item.role}`,
        click => showAgent(item.agent_id, click.currentTarget), selectedAgent === item.agent_id), "No agents registered.");
      const cards = drift.assessments.flatMap(item => item.agents.filter(agent => agent.assessment !== "unaffected")
        .map(agent => ({...agent, id: item.id, timestamp: item.timestamp})));
      listing("driftList", cards, item => button(`${item.agent} · ${item.categories.join(", ") || item.assessment} · ${stamp(item.timestamp)}`,
        click => showDrift(item.id, item.agent, click.currentTarget),
        selectedDrift?.event === item.id && selectedDrift?.key === item.agent), "No affected or indeterminate agents in recent assessments.");
      const ids = new Set(events.events.map(item => item.id));
      const retained = timeline.filter(item => !ids.has(item.id) && item.id < (events.events[0]?.id || 0));
      timeline = [...events.events].reverse().concat(retained);
      if (!retained.length) older = events.next_before;
      renderTimeline();
      renderVersions(versions.versions);
      if (initialized && version !== lastVersion && (!$("graphFilter").value || $("graphFilter").value === "urn:ground_truth")) {
        loadGraph(false, true);
      }
      lastVersion = version;
      if (selectedDrift && [...pendingEvents].some(kind => ["agent_notification", "patch_delivery", "agent_acknowledgement", "patch_acknowledged", "resume_request"].includes(kind))) {
        showRemediation(selectedDrift.event, selectedDrift.key);
      }
      if (selectedAgent && overview.agents.some(item => item.agent_id === selectedAgent) &&
          [...pendingEvents].some(kind => ["assessment", "checkpoint_created", "agent_registered"].includes(kind))) {
        // Refresh the selected profile and history without changing the chosen snapshot.
        showAgent(selectedAgent);
      }
      pendingEvents.clear();
      if (!overview.stream_available) status("Graph-only store. No event stream is configured.");
      else if (!stream) {
        const visible = events.events.at(-1)?.id || 0;
        connect(initialized ? cursor : Math.min(visible, overview.latest_event_id));
      }
      else if (stream.readyState === EventSource.OPEN) status("Connected to the recorded event stream.");
      initialized = true;
    } catch (_) {
      if (controller !== request) return;
      status("Monitoring data could not be refreshed. Any displayed results are from the previous load.", true);
      if (!initialized) {
        listing("agentList", [], null, "Agent data unavailable.");
        listing("driftList", [], null, "Assessments unavailable.");
        listing("eventList", [], null, "Event history unavailable.");
      }
    }
  }

  $("versionForm").addEventListener("submit", event => {
    event.preventDefault();
    const previous = $("versionPrevious").value, latest = $("versionNew").value;
    if (!previous || !latest || previous === latest) {
      $("versionDiff").replaceChildren(element("p", "Select two different context versions."));
      return;
    }
    const token = ++compareRequest;
    show("versionDiff", base + "/compare?" + params({previous, latest}), (panel, result) => {
      if (token !== compareRequest) return;
      facts(panel, "Comparison", [["Added facts", result.counts.additions], ["Removed facts", result.counts.removals],
        ["Modified facts", result.counts.modifications]]);
      raw(panel, "Fact differences (preview)", {additions: result.additions, removals: result.removals, modifications: result.modifications}).open = true;
    });
  });
  for (const id of ["versionPrevious", "versionNew"]) $(id).addEventListener("change", () => {
    compareRequest++;
    detailControllers.get("versionDiff")?.abort();
    $("versionDiff").removeAttribute("aria-busy");
    $("versionDiff").replaceChildren(element("p", "Compare the selected versions to view changes."));
  });
  $("viewVersionGraph").addEventListener("click", () => {
    const version = versionList.find(item => item.version === $("versionNew").value);
    if (version) showGraph(version.graph);
  });
  $("loadValidation").addEventListener("click", () => show("validationDetails", base + "/validation", (panel, result) => {
    facts(panel, result.report.conforms ? "Conforms" : "Validation violations", [["Scope", result.scope],
      ["Assertions", result.report.total_assertions], ["Invalid assertions", result.report.invalid_assertions],
      ["Missing provenance", result.report.missing_provenance], ["Graph checks", result.report.shacl_violations],
      ["SHACL violations", result.report.pyshacl?.violation_count]]);
    raw(panel, "Validation findings", {consistency: result.report.violations || [],
      shacl: result.report.pyshacl?.violations || [], project: result.report.project_shapes?.violations || []});
    raw(panel, "Validation by graph", result.report.graphs);
  }));
  $("olderEvents").addEventListener("click", async () => {
    const click = $("olderEvents");
    click.disabled = true;
    try {
      const data = await read(base + "/events?" + params({before: older, details: false}));
      timeline.push(...data.events.reverse());
      older = data.next_before;
      renderTimeline();
    } catch (_) {
      $("eventDetails").replaceChildren(element("p", "Older events could not be loaded. Try again."));
    } finally { click.disabled = false; }
  });
  $("monitorRetry").addEventListener("click", () => {
    stream?.close(); stream = null; refresh();
  });
  window.addEventListener("pagehide", () => { stream?.close(); stream = null; controller?.abort(); });
  window.addEventListener("pageshow", event => { if (event.persisted) refresh(); });
  refresh();
})();

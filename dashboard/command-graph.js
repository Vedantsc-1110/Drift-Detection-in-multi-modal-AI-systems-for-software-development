const PALETTE = {code: "#719fff", workflow: "#55dfad", business: "#beacff", agent: "#f2be69"};
export const localName = value => {
  const text = String(value ?? "");
  return text.split(/[/#]/).pop()?.split(":").pop() || text;
};
export const words = value => localName(value).replace(/([a-z])([A-Z])/g, "$1 $2").replace(/[_-]/g, " ");
export const relationshipName = edge => edge.displayLabel || words(edge.label || edge.predicate).toLowerCase();
export const family = klass => {
  if (/Agent|Checkpoint|Snapshot/i.test(klass)) return "agent";
  if (/Task|DAG|Workflow|Job|Step|Pipeline|Action/i.test(klass)) return "workflow";
  if (/Concept|Rule|Document|Policy|Contract|Clause|Company|Filing/i.test(klass)) return "business";
  return "code";
};

export function compactGraph(graph, limit = 17) {
  if (graph.nodes.length <= limit) return graph;
  const byId = new Map(graph.nodes.map(node => [node.id, node]));
  const neighbors = new Map(graph.nodes.map(node => [node.id, new Set()]));
  for (const edge of graph.edges) {
    neighbors.get(edge.from)?.add(edge.to);
    neighbors.get(edge.to)?.add(edge.from);
  }
  const ids = [...neighbors.keys()].sort((a, b) => neighbors.get(b).size - neighbors.get(a).size);
  const chosen = new Set();
  for (const id of ids) {
    if (chosen.size >= limit) break;
    chosen.add(id);
    for (const next of neighbors.get(id)) {
      if (chosen.size >= limit) break;
      if (byId.has(next)) chosen.add(next);
    }
  }
  return {nodes: [...chosen].map(id => byId.get(id)), edges: graph.edges.filter(
    edge => chosen.has(edge.from) && chosen.has(edge.to)), truncated: true};
}

function graphComponents(adjacency) {
  const remaining = new Set([...adjacency.keys()].sort());
  const groups = [];
  for (const start of remaining) {
    remaining.delete(start);
    const group = [start];
    for (const node of group) {
      for (const next of adjacency.get(node)) {
        if (remaining.delete(next)) group.push(next);
      }
    }
    groups.push(group);
  }
  return groups.sort((a, b) => b.length - a.length);
}

function placeLayers(layers, laneGap, rowGap) {
  const positions = new Map();
  layers.forEach((lane, column) => lane.forEach((id, row) => {
    positions.set(id, {x: column * laneGap, y: (row - (lane.length - 1) / 2) * rowGap});
  }));
  return positions;
}

export function countCrossings(edges, positions) {
  const linked = edges.filter(([a, b]) => a !== b && positions.has(a) && positions.has(b));
  const side = (a, b, p) => (b.x - a.x) * (p.y - a.y) - (b.y - a.y) * (p.x - a.x);
  let crossings = 0;
  linked.forEach(([a, b], index) => {
    const start = positions.get(a), end = positions.get(b);
    for (let i = index + 1; i < linked.length; i++) {
      const [c, d] = linked[i];
      if (a === c || a === d || b === c || b === d) continue;
      const otherStart = positions.get(c), otherEnd = positions.get(d);
      if (side(start, end, otherStart) * side(start, end, otherEnd) < 0 &&
          side(otherStart, otherEnd, start) * side(otherStart, otherEnd, end) < 0) crossings++;
    }
  });
  return crossings;
}

function connectedLayout(group, adjacency, laneGap, rowGap) {
  const degree = id => adjacency.get(id).size;
  const degreeOrder = [...group].sort((a, b) => degree(b) - degree(a) || a.localeCompare(b));
  const edgePairs = group.flatMap(id => [...adjacency.get(id)].filter(next => id < next).map(next => [id, next]));
  let best;
  for (const anchor of degreeOrder.slice(0, 4)) {
    const layers = [[anchor]];
    const ranks = new Map([[anchor, 0]]);
    const queue = [anchor];
    for (const id of queue) {
      const rank = ranks.get(id) + 1;
      for (const next of adjacency.get(id)) {
        if (ranks.has(next)) continue;
        ranks.set(next, rank);
        (layers[rank] ??= []).push(next);
        queue.push(next);
      }
    }
    const measure = () => {
      const points = placeLayers(layers, laneGap, rowGap);
      const rows = Math.max(...layers.map(lane => lane.length));
      const crossings = countCrossings(edgePairs, points);
      const area = (layers.length * laneGap) * (rows * rowGap);
      if (!best || crossings < best.crossings || (crossings === best.crossings && area < best.area)) {
        best = {points, crossings, area, width: (layers.length - 1) * laneGap, height: (rows - 1) * rowGap};
      }
    };
    measure();
    for (let sweep = 0; sweep < 6; sweep++) {
      const step = sweep % 2 === 0 ? 1 : -1;
      for (let rank = step > 0 ? 1 : layers.length - 2; layers[rank]; rank += step) {
        const previous = layers[rank - step];
        const slots = new Map(previous.map((id, i) => [id, i - (previous.length - 1) / 2]));
        const current = layers[rank];
        const scores = new Map(current.map((id, i) => {
          const neighbors = [...adjacency.get(id)].filter(next => slots.has(next));
          const average = neighbors.length ?
            neighbors.reduce((sum, next) => sum + slots.get(next), 0) / neighbors.length : i - (current.length - 1) / 2;
          return [id, average];
        }));
        current.sort((a, b) => scores.get(a) - scores.get(b));
      }
      measure();
    }
  }
  return best;
}

export function layoutGraph(data, {compact = false, aspect = 1.6} = {}) {
  const laneGap = compact ? 205 : 360;
  const rowGap = compact ? 54 : 78;
  const adjacency = new Map(data.nodes.map(node => [node.id, new Set()]));
  for (const {from, to} of data.edges) {
    if (from === to || !adjacency.has(from) || !adjacency.has(to)) continue;
    adjacency.get(from).add(to);
    adjacency.get(to).add(from);
  }
  const groups = graphComponents(adjacency);
  const connected = groups.filter(group => group.length > 1).map(group =>
    connectedLayout(group, adjacency, laneGap, rowGap));
  const height = Math.max(rowGap, ...connected.map(group => group.height));
  const width = Math.max(laneGap * 4, height * aspect + laneGap,
    ...connected.map(group => group.width + laneGap));
  const positions = new Map();
  let left = 0, top = 0, shelf = 0;
  for (const component of connected) {
    if (left && left + component.width > width) { top += shelf; left = 0; shelf = 0; }
    for (const [id, point] of component.points) {
      positions.set(id, {x: left + point.x, y: top + component.height / 2 + point.y});
    }
    left += component.width + laneGap * 1.35;
    shelf = Math.max(shelf, component.height + rowGap * 2);
  }
  const columns = Math.max(3, Math.floor(width / laneGap));
  groups.filter(group => group.length === 1).forEach(([id], index) => {
    positions.set(id, {x: index % columns * laneGap, y: top + shelf + Math.floor(index / columns) * rowGap});
  });
  return positions;
}

export function mountGraph(container, data, {onNode, onEdge, compact = false, labels = true} = {}) {
  if (!data.nodes.length || !globalThis.vis?.Network) {
    const message = document.createElement("p");
    message.className = "empty";
    message.textContent = data.nodes.length ? "Graph renderer unavailable. Use the entity directory." : "No graph entities in this view.";
    container.append(message);
    return null;
  }
  const records = new Map(data.nodes.map(node => [node.id, node]));
  const incident = new Map(data.nodes.map(node => [node.id, 0]));
  for (const edge of data.edges) {
    incident.set(edge.from, 1 + (incident.get(edge.from) ?? 0));
    incident.set(edge.to, 1 + (incident.get(edge.to) ?? 0));
  }
  const positions = layoutGraph(data, {compact, aspect: container.clientWidth / Math.max(1, container.clientHeight)});
  const center = data.nodes.reduce((best, node) => incident.get(node.id) > incident.get(best.id) ? node : best).id;
  const names = new Map(data.nodes.map(node => [node.id, String(node.label || localName(node.id)).split("/").at(-1)]));
  const frequencies = new Map();
  for (const name of names.values()) frequencies.set(name, (frequencies.get(name) || 0) + 1);
  const dataset = data.nodes.map(node => {
    const color = PALETTE[family(node.class)];
    const short = names.get(node.id);
    const label = frequencies.get(short) > 1 ? String(node.label || short).split("/").slice(-2).join("/") : short;
    return {id: node.id, label: label.length <= 31 ? label : label.slice(0, 28) + "…",
      shape: "dot", size: node.id === center ? 14 : 9,
      ...positions.get(node.id),
      color: {background: color, border: color, highlight: {background: "#fff", border: color}},
      borderWidth: 2, shapeProperties: {borderDashes: node.factType === "probabilistic"}};
  });
  const links = new Map(data.edges.map((edge, i) => [String(i), edge]));
  const bundles = new Map();
  const edges = [...links].map(([id, e]) => {
    const key = JSON.stringify([e.from, e.to].sort());
    const parallel = bundles.get(key) || 0;
    bundles.set(key, parallel + 1);
    const from = positions.get(e.from), to = positions.get(e.to);
    const sameLane = from && to && e.from !== e.to && from.x === to.x;
    const bends = sameLane || parallel > 0;
    const clockwise = (parallel % 2 === 0) === (e.from < e.to);
    const name = relationshipName(e);
    return {id, from: e.from, to: e.to,
      label: labels && (!compact || e.from === center) ? (name.length > 33 ? name.slice(0, 32) + "…" : name) : "",
      smooth: bends ? {enabled: true, type: clockwise ? "curvedCW" : "curvedCCW",
        roundness: Math.min(.65, .24 + .11 * Math.floor(parallel / 2))} : false};
  });
  const network = new vis.Network(container, {nodes: dataset, edges}, {
    layout: {improvedLayout: false},
    physics: false,
    nodes: {font: {face: "Segoe UI", color: "#deebff", size: 16, strokeWidth: 3, strokeColor: "#0b1526"},
      scaling: {label: {drawThreshold: 3}}},
    edges: {width: 1.25, smooth: false, color: {color: "#577594", highlight: "#55e2ed", hover: "#76c8d7"},
      arrows: {to: {enabled: true, scaleFactor: .48}},
      font: {face: "Segoe UI", size: 17, color: "#deebff", align: "middle", strokeWidth: 5, strokeColor: "#0b1526"},
      scaling: {label: {drawThreshold: 3}}},
    interaction: {hover: true, tooltipDelay: 250, hideEdgesOnDrag: dataset.length > 100}
  });
  network.on("click", ({nodes, edges}) => {
    if (nodes.length) onNode?.(records.get(nodes[0]));
    else if (edges.length) onEdge?.(links.get(String(edges[0])));
  });
  const edgeHint = document.createElement("div");
  edgeHint.className = "graph-edge-hint";
  edgeHint.hidden = true;
  container.append(edgeHint);
  network.on("hoverEdge", ({edge: id}) => {
    const edge = links.get(String(id));
    if (!edge) return;
    edgeHint.textContent = (records.get(edge.from)?.label || localName(edge.from)) + " → " +
      relationshipName(edge) + " → " +
      (records.get(edge.to)?.label || localName(edge.to));
    edgeHint.hidden = false;
  });
  network.on("blurEdge", () => { edgeHint.hidden = true; });
  const fit = () => network.fit({animation: false, maxZoomLevel: compact ? .85 : 1.2});
  const resize = new ResizeObserver(() => { if (container.isConnected && container.clientWidth > 0) fit(); });
  resize.observe(container);
  return {fit, zoom: factor => network.moveTo({scale: Math.max(.12, Math.min(3, network.getScale() * factor))}),
    focus: id => { network.selectNodes([id]); network.focus(id, {scale: Math.max(.75, network.getScale()), animation: false}); },
    destroy: () => { resize.disconnect(); network.destroy(); edgeHint.remove(); }};
}

export const neighborhood = (graph, id) => {
  const scope = new Set([id]);
  for (const edge of graph.edges) {
    if (edge.from === id) scope.add(edge.to);
    if (edge.to === id) scope.add(edge.from);
  }
  return {nodes: graph.nodes.filter(node => scope.has(node.id)),
    edges: graph.edges.filter(edge => scope.has(edge.from) && scope.has(edge.to))};
};

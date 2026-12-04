const PALETTE = {code: "#719fff", workflow: "#55dfad", business: "#beacff", agent: "#f2be69"};
export const localName = value => {
  const text = String(value ?? "");
  return text.split(/[/#]/).pop()?.split(":").pop() || text;
};
export const words = value => localName(value).replace(/([a-z])([A-Z])/g, "$1 $2").replace(/[_-]/g, " ");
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
  const sorted = [...data.nodes].sort((a, b) => incident.get(b.id) - incident.get(a.id));
  const center = sorted[0].id;
  const rings = sorted.length > 11 ? 2 : 1;
  const dataset = sorted.map((node, index) => {
    const color = PALETTE[family(node.class)];
    const label = String(node.label || localName(node.id));
    const inner = index <= (rings === 2 ? 6 : sorted.length - 1);
    const count = inner ? (rings === 2 ? 6 : Math.max(1, sorted.length - 1)) : sorted.length - 7;
    const angle = (index - (inner ? 1 : 7)) * (2 * Math.PI / Math.max(1, count)) + (inner ? -.7 : .1);
    const radius = node.id === center ? 0 : inner ? 156 : 267;
    return {id: node.id, label: label.length <= 31 ? label : label.slice(0, 28) + "…",
      shape: "dot", size: node.id === center ? 12 : 7,
      ...(compact ? {x: Math.cos(angle) * radius * 1.35, y: Math.sin(angle) * radius * .68} : {}),
      color: {background: color, border: color, highlight: {background: "#fff", border: color}},
      borderWidth: 2, shapeProperties: {borderDashes: node.factType === "probabilistic"}};
  });
  const links = new Map(data.edges.map((edge, i) => [String(i), edge]));
  const edges = [...links].map(([id, e]) => ({id, from: e.from, to: e.to,
    label: labels && (!compact || e.from === center) ? words(e.label || e.predicate) : ""}));
  const network = new vis.Network(container, {nodes: dataset, edges}, {
    layout: {randomSeed: 27, improvedLayout: !compact && dataset.length < 90},
    physics: false,
    nodes: {font: {face: "Segoe UI", color: "#deebff", size: 13, strokeWidth: 3, strokeColor: "#0b1526"}},
    edges: {width: 1.15, smooth: false, color: {color: "#42607c", highlight: "#55e2ed", hover: "#76c8d7"},
      arrows: {to: {enabled: true, scaleFactor: .48}},
      font: {face: "Segoe UI", size: 10, color: "#b0c4dd", align: "middle", strokeWidth: 4, strokeColor: "#0b1526"}},
    interaction: {hover: true, tooltipDelay: 250, hideEdgesOnDrag: dataset.length > 100}
  });
  network.on("click", ({nodes, edges}) => {
    if (nodes.length) onNode?.(records.get(nodes[0]));
    else if (edges.length) onEdge?.(links.get(String(edges[0])));
  });
  const fit = () => network.fit({animation: false, maxZoomLevel: compact ? .85 : 1.2});
  const resize = new ResizeObserver(() => { if (container.isConnected && container.clientWidth > 0) fit(); });
  resize.observe(container);
  return {fit, zoom: factor => network.moveTo({scale: Math.max(.12, Math.min(3, network.getScale() * factor))}),
    focus: id => { network.selectNodes([id]); network.focus(id, {scale: Math.max(.75, network.getScale()), animation: false}); },
    destroy: () => { resize.disconnect(); network.destroy(); }};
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

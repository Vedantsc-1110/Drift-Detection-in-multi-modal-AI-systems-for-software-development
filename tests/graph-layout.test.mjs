import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import test from "node:test";

const file = new URL("../dashboard/command-graph.js", import.meta.url);
const {countCrossings, layoutGraph} = await import("data:text/javascript;base64," +
  (await readFile(file)).toString("base64"));

const graph = (ids, pairs) => ({
  nodes: ids.map(id => ({id})), edges: pairs.map(([from, to]) => ({from, to}))
});

test("lays out components and isolated nodes on separated positions", () => {
  const data = graph(["a", "b", "c", "d", "e", "alone"], [["a", "b"], ["b", "c"], ["d", "e"]]);
  const points = layoutGraph(data);
  assert.equal(points.size, data.nodes.length);
  assert.deepEqual(layoutGraph(data), points);
  for (const [node, a] of points) {
    for (const [other, b] of points) {
      if (node !== other) assert.ok(Math.hypot(a.x - b.x, a.y - b.y) >= 78);
    }
  }
  assert.ok(points.get("alone").y > Math.max(...[...points].filter(([id]) => id !== "alone").map(([, p]) => p.y)));
});

test("reorders a crossed two-lane input", () => {
  const pairs = [["hub", "a"], ["hub", "b"], ["hub", "c"], ["a", "z"], ["b", "y"], ["c", "x"]];
  const initial = new Map([["hub", {x: 0, y: 1}],
    ["a", {x: 2, y: 0}], ["b", {x: 2, y: 1}], ["c", {x: 2, y: 2}],
    ["x", {x: 4, y: 0}], ["y", {x: 4, y: 1}], ["z", {x: 4, y: 2}]]);
  assert.equal(countCrossings(pairs, initial), 3);
  assert.equal(countCrossings(pairs, layoutGraph(graph([...initial.keys()], pairs))), 0);
});

test("handles cycles, parallel relationships, and self-loops", () => {
  const pairs = [["a", "b"], ["b", "a"], ["a", "b"], ["b", "c"], ["c", "a"], ["a", "a"]];
  const points = layoutGraph(graph(["a", "b", "c"], pairs));
  assert.equal(points.size, 3);
  assert.equal(new Set([...points.values()].map(point => JSON.stringify(point))).size, 3);
  assert.equal(countCrossings(pairs, points), 0);
});

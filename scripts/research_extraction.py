"""Source inventory and isolated resource measurements for the research runner."""

from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from time import perf_counter
from urllib.parse import unquote, urlsplit
import xml.etree.ElementTree as ET

from pyoxigraph import NamedNode, RdfFormat, Store

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from contextgraph.assertions import CTX
from contextgraph.benchmark_extraction import digest
from contextgraph.contract_pipeline import _source_paths, run
from contextgraph.evaluation_metrics import ratio

MODULES = ("order", "accounting", "party")
KINDS = {"Service": "service", "Entity": "entity", "ViewEntity": "view-entity", "JavaMethod": "method"}
STAMP = "2026-01-01T00:00:00Z"


def inventory(root, java="java"):
    rows = set()
    sources = {}
    diagnostics = []
    for module in MODULES:
        directory = root / "applications" / module
        if not directory.is_dir():
            raise ValueError(f"Missing OFBiz module: {directory}")
        groups = [
            ("service", sorted((directory / "servicedef").rglob("*.xml"))),
            ("entity", sorted((directory / "entitydef").rglob("*.xml"))),
            ("entity", list((root / "applications/datamodel/entitydef").glob(f"{module}-entitymodel.xml"))),
        ]
        for family, files in groups:
            for file in files:
                rel = file.relative_to(root).as_posix()
                sources[rel] = digest(file)
                xml = ET.parse(file).getroot()
                for child in xml:
                    tag = child.tag.rsplit("}", 1)[-1]
                    if (family == "service" and tag != "service") or (
                            family == "entity" and tag not in {"entity", "view-entity"}):
                        continue
                    name = child.get("name" if family == "service" else "entity-name")
                    if name:
                        rows.add((module, tag, rel, name))
    files = [p for module in MODULES for p in sorted((root / "applications" / module).rglob("*.java"))]
    for path in files:
        sources[path.relative_to(root).as_posix()] = digest(path)
    compiler = Path(__file__).with_name("ResearchJavaInventory.java")
    for offset in range(0, len(files), 45):
        read = subprocess.run([java, "-Dfile.encoding=UTF-8", str(compiler), str(root), *map(str, files[offset:offset+45])],
                              capture_output=True, encoding="utf-8", errors="replace", timeout=90)
        if read.returncode:
            raise ValueError(f"The reference Java parser emitted diagnostics: {read.stderr[:1000]}")
        for line in read.stderr.splitlines():
            if line.startswith("REFERENCE_ERROR\t"):
                _, file, number, code = line.split("\t")
                diagnostics.append({"file": Path(file).as_posix(), "line": int(number), "code": code})
        for line in read.stdout.splitlines():
            path, number, name = line.split("\t")
            rel = Path(path).as_posix()
            rows.add((rel.split("/")[1], "method", rel, name, int(number)))
    uncertain = {item["file"] for item in diagnostics}
    rows = {row for row in rows if row[2] not in uncertain}
    return rows, sources, diagnostics


def compare_sets(gold, predicted):
    hits = len(gold & predicted)
    return {"gold": len(gold), "predicted": len(predicted), "tp": hits,
            "fp": len(predicted - gold), "fn": len(gold - predicted),
            "coverage": ratio(hits, len(gold)), "precision": ratio(hits, len(predicted)),
            "recall": ratio(hits, len(gold)), "f1": ratio(2*hits, len(gold)+len(predicted)),
            "false_positives": sorted(predicted - gold), "false_negatives": sorted(gold - predicted)}


def extraction_inventory(root, ttl, workspace, gold, oracle_diagnostics=()):
    store = Store(str(workspace / "ofbiz-inventory-quads"))
    store.bulk_load(path=ttl, format=RdfFormat.TURTLE, to_graph=NamedNode("urn:ofbiz_structural"))
    prefix = f"PREFIX ctx: <{CTX}> PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>"
    query = prefix + """
      SELECT DISTINCT ?k ?src ?name ?line WHERE {
        GRAPH <urn:ofbiz_structural> {
          VALUES ?k { ctx:Service ctx:Entity ctx:ViewEntity ctx:JavaMethod }
          ?s a ?k ; rdfs:label ?name ; ctx:definedIn ?src .
          OPTIONAL { ?s ctx:atLine ?line FILTER(?k = ctx:JavaMethod) }
        }
      }"""
    rows, discovery = set(), set()
    # Count constructors outside the method denominator when the emitted name
    # matches the owning type, as Java scope here is ordinary declarations.
    constructors = {(row["node"].value, row["file"].value) for row in store.query(prefix + """
        SELECT ?node ?file WHERE { GRAPH <urn:ofbiz_structural> {
          ?owner ctx:hasMethod ?node ; rdfs:label ?ownerName .
          ?node rdfs:label ?name ; ctx:definedIn ?file .
          FILTER(REPLACE(STR(?ownerName), "^.*[.$]", "") = STR(?name))
        } }""")}
    method_query = prefix + """
      SELECT ?node ?src ?name ?line WHERE { GRAPH <urn:ofbiz_structural> {
        ?node a ctx:JavaMethod ; rdfs:label ?name ; ctx:definedIn ?src ; ctx:atLine ?line .
      } }"""
    method_rows = {(row["src"].value, row["name"].value, row["line"].value)
                   for row in store.query(method_query)
                   if (row["node"].value, row["src"].value) not in constructors}
    allowed = {row[2] for row in gold if row[1] != "method"}
    excluded = {row["file"] for row in oracle_diagnostics}
    for row in store.query(query):
        source = row["src"].value
        prefix = root.as_uri() + "/"
        rel = unquote(source[len(prefix):]) if source.lower().startswith(prefix.lower()) else (
            unquote(urlsplit(source).path).lstrip("/"))
        parts = rel.split("/")
        if len(parts) < 3 or parts[0] != "applications":
            continue
        module = Path(rel).stem.split("-entitymodel")[0] if parts[1] == "datamodel" else parts[1]
        if module not in MODULES:
            continue
        kind, name = KINDS[row["k"].value.rsplit("/", 1)[-1]], row["name"].value
        if kind == "method":
            if row["line"] is None or (source, name, row["line"].value) not in method_rows:
                continue
            if rel.endswith(".java") and rel not in excluded:
                rows.add((module, kind, rel, name, int(row["line"].value)))
            elif rel.endswith(".groovy"):
                discovery.add((module, rel, name, int(row["line"].value)))
        elif rel in allowed or (kind == "service" and "servicedef" in parts) or "entitydef" in parts:
            rows.add((module, kind, rel, name))
    stats = {module: {kind: compare_sets({r for r in gold if r[:2] == (module, kind)},
                                        {r for r in rows if r[:2] == (module, kind)})
                      for kind in KINDS.values()} for module in MODULES}
    return {"by_module": stats, "aggregate": compare_sets(gold, rows),
            "groovy_method_declarations_observed": len(discovery), "triples": len(store)}


def peak_bytes():
    if sys.platform == "win32":
        class Counters(ctypes.Structure):
            _fields_ = [("size", ctypes.c_ulong), ("faults", ctypes.c_ulong)] + [
                (name, ctypes.c_size_t) for name in ("peak", "working", "peak_paged", "paged",
                "peak_nonpaged", "nonpaged", "pagefile", "peak_pagefile")]
        counters = Counters()
        counters.size = ctypes.sizeof(counters)
        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        read = ctypes.windll.psapi.GetProcessMemoryInfo
        read.argtypes = (ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_ulong)
        if not read(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.size):
            raise ctypes.WinError()
        return counters.peak
    import resource
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return rss if sys.platform == "darwin" else rss * 1024


def worker(root, out, metrics):
    start = perf_counter()
    result = run(root, out, STAMP, bulk_chunk_size=500000)
    metrics.write_text(json.dumps({"wall_seconds": perf_counter()-start, "peak_bytes": peak_bytes(),
                                   **result}), encoding="utf-8")


def isolated(root, out, mode, timeout):
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{mode}.json"
    with (out / f"{mode}.log").open("wb") as log:
        process = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(root), str(out),
                                  str(target)], stdout=log, stderr=subprocess.STDOUT, timeout=timeout)
    if process.returncode:
        raise RuntimeError(f"Extraction worker exited {process.returncode}; see {out / (mode + '.log')}")
    raw = json.loads(target.read_text(encoding="utf-8"))
    return {key: raw[key] for key in ("wall_seconds", "peak_bytes", "counts", "outputs", "errors", "skipped",
                                     "warnings", "sources_selected", "parsed_files", "reused_files",
                                     "reused_outputs", "timings_seconds", "output_sha256")} | {"mode": mode}


def edit_service(root):
    candidate = next(iter(sorted(root.glob("applications/*/servicedef/*.xml"))))
    with candidate.open("ab") as stream:
        stream.write(b"\n<!-- Research benchmark incremental edit -->\n")


def scale(root, scratch, repeats, timeout):
    samples = []
    for per_module in (4, 16, 48):
        for repeat in range(repeats):
            holder = scratch / f"scale-{per_module}-{repeat}"
            source, output = holder / root.name, holder / "output"
            for module in MODULES:
                candidates = sorted((root / "applications" / module / "servicedef").glob("*.xml"))
                for file in candidates[:per_module]:
                    destination = source / file.relative_to(root)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(file, destination)
            for stage in ("cold", "warm", "incremental"):
                if stage == "incremental":
                    edit_service(source)
                row = isolated(source, output, stage, timeout)
                samples.append({**row, "per_module_cap": per_module, "repeat": repeat,
                                "bytes_per_second": sum(file.stat().st_size for file in source.rglob("*.xml"))
                                / row["wall_seconds"]})
    return samples


if __name__ == "__main__":
    worker(*map(Path, sys.argv[1:]))

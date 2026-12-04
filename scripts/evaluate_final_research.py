"""Run the Section 11 research experiments and export machine-readable results."""

from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import importlib.metadata
import json
import math
import os
from pathlib import Path
import platform
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
from rdflib import Graph

from contextgraph.benchmark_extraction import (
    bridge_benchmark, cuad_benchmark, digest, document_benchmark, edgar_benchmark, git_to_patch_benchmark,
    ofbiz_benchmark, workflow_benchmark,
)
from contextgraph.contract_pipeline import machine_spec, run
from contextgraph.evaluation_metrics import Timings, unavailable
from contextgraph.prob.router import Router

from research_drift import canonical_graph_hash, compare, local_latency
from research_extraction import STAMP, extraction_inventory, inventory, isolated, scale
from research_graph import predefined, replay_ablation, reviewed_bridges, reviewed_claims

DATA = ROOT / "evaluation" / "system"
IDS = ("ofbiz", "semantics", "ablation", "graph", "drift", "remediation", "scalability",
       "determinism", "incomplete_context")


def revision():
    def git(*args):
        return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True).strip()
    return {"commit": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))}


def version(name):
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def json_write(path, data):
    pending = path.with_suffix(path.suffix + ".tmp")
    pending.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    pending.replace(path)


def capture(name, operation, failures):
    print(f"Running {name}", flush=True)
    try:
        return operation()
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        failures[name] = error
        print(f"{name}: {error}", flush=True)
        return {"status": "error", "reason": error}


def disk_inventory(options, scratch):
    if options.ofbiz_root is None:
        return unavailable("Provide the real 24.09 Order, Accounting and Party source tree with --ofbiz-root.")
    source = options.ofbiz_root.resolve()
    artifact = options.fresh_ofbiz_output
    if artifact:
        manifest = json.loads((artifact / "contract-manifest.json").read_text(encoding="utf-8"))
        if Path(manifest["root"]).resolve() != source or manifest["reused_files"] or manifest["reused_outputs"]:
            raise ValueError("Supplied OFBiz output must be a fresh extraction from the supplied source")
        if digest(artifact / "ofbiz_structural.ttl") != manifest["output_sha256"]["ofbiz_structural.ttl"]:
            raise ValueError("Supplied OFBiz Turtle does not match its manifest")
        worker_metrics = artifact / "timed-cold.json"
        measurement = json.loads(worker_metrics.read_text(encoding="utf-8")) if worker_metrics.exists() else {}
        peak = int(options.cold_peak_bytes.read_text().strip()) if options.cold_peak_bytes else measurement.get("peak_bytes")
        if peak is not None and peak < 1:
            raise ValueError("Invalid cold extraction high-water mark")
        cold = {"wall_seconds": measurement.get("wall_seconds", manifest["timings_seconds"]["total"]), "peak_bytes": peak,
                "mode": "cold", "measurement": "fresh separate process with manifest wall clock and optional OS peak",
                **{key: manifest[key] for key in ("sources_selected", "parsed_files", "reused_files", "counts",
                                                  "skipped", "errors", "warnings", "outputs", "output_sha256")}}
    else:
        artifact = scratch / "ofbiz"
        cold = isolated(source, artifact, "cold", options.timeout)
        manifest = json.loads((artifact / "contract-manifest.json").read_text(encoding="utf-8"))
    gold, independent_sources, diagnostics = inventory(source, options.java)
    actual = extraction_inventory(source, artifact / "ofbiz_structural.ttl", scratch, gold, diagnostics)
    return {"origin": "real-apache-ofbiz", "source_tree": source.name,
            "independent_oracles": ["stdlib XML declaration scan", "JDK JavacTask parse-only ordinary methods"],
            "independent_sources_sha256": independent_sources, "independent_parser_diagnostics": diagnostics,
            "selected_source_sha256": {
                file["relpath"]: file["sha256"] for file in manifest["files"]},
            "oracle_limitations": ["Groovy methods and constructors lack an independent oracle.",
                                   "XML inventory is parser-diverse and has no second human review."],
            "cold": cold, **actual}


def graph_experiment(options, scratch, timings, failures):
    result = capture("predefined SPARQL and bridges", lambda: predefined(ROOT, scratch), failures)
    result["additional_bridge_controls"] = capture(
        "synthetic bridge positive and negative controls", lambda: bridge_benchmark(DATA), failures)
    result["sources"] = {
        "ofbiz_xml_sample": capture("OFBiz XML sample SHACL and provenance", lambda: ofbiz_benchmark(
            options.ofbiz_root, DATA / "ofbiz_sample.json", timings, 1), failures)
            if options.ofbiz_root else unavailable("Provide the real OFBiz source checkout."),
        "enterprise_documents": capture("documents", lambda: document_benchmark(
            ROOT / "dataset/enterprise-documents/manifest.yaml", timings, Router(None), 1), failures),
        "workflows": capture("Airflow and CI/CD", lambda: workflow_benchmark(
            DATA / "workflows", scratch, timings, 1), failures),
        "cuad": capture("CUAD", lambda: cuad_benchmark(options.cuad, options.cuad_count, options.seed, timings, 1,
                                                      shacl_count=options.cuad_shacl_count),
                        failures) if options.cuad else unavailable("Provide the original CUAD v1 file with --cuad."),
        "edgar": capture("SEC EDGAR", lambda: edgar_benchmark(
            ROOT, options.edgar_ttl, options.edgar_gold, timings)[1], failures)
            if options.edgar_ttl else unavailable("No verified SEC Turtle export supplied."),
    }
    result["independent_enterprise_bridge_review"] = capture("independent bridge review",
        lambda: reviewed_bridges(options.bridge_ttl, options.bridge_review), failures)
    return result


def graph_hashes(scratch, count):
    hashes = []
    for iteration in range(count):
        target = scratch / f"repeat-{iteration}"
        result = run(DATA / "workflows", target, STAMP)
        if result["errors"] or not result["parsed_files"]:
            raise ValueError("Expected a fresh successful deterministic run")
        hashes.append({name: canonical_graph_hash(Graph().parse(target / name, format="turtle"))
                       for name in sorted(result["outputs"])})
    return {"runs": hashes, "identical": all(row == hashes[0] for row in hashes)}


def flatten(rows, group, data):
    if isinstance(data, dict):
        if "value" in data and "status" in data:
            rows.append({"metric": group, "value": data["value"], "status": data["status"],
                         "n": data.get("n"), "hits": data.get("hits")})
        else:
            for key, value in data.items():
                flatten(rows, f"{group}.{key}" if group else key, value)
    elif isinstance(data, (int, float)) and type(data) is not bool:
        rows.append({"metric": group, "value": data, "status": "measured"})


def csv_write(path, rows, fields):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def timing_summary(raw):
    groups = defaultdict(list)
    for row in raw:
        if row["status"] == "measured":
            groups[row["stage"], row["workload"]].append(row["milliseconds"])
    return [{"stage": stage, "workload": workload, "n": len(values), "median_ms": median(values),
             "p95_ms": sorted(values)[math.ceil(.95 * len(values))-1], "maximum_ms": max(values)}
            for (stage, workload), values in sorted(groups.items())]


def write_outputs(out, data):
    from research_figures import figures

    json_write(out / "results.json", data)
    rows = []
    flatten(rows, "", data["experiments"])
    incomplete = data["experiments"].get("incomplete_context", {}).get("summaries", [])
    for item in incomplete:
        labels = (item["method"], item["level"], item["pattern"])
        prefix = "incomplete_context.{}.{}pct.{}".format(*labels)
        flatten(rows, prefix, {key: value for key, value in item.items()
                               if key not in {"method", "level", "pattern"}})
    csv_write(out / "metrics.csv", rows, ("metric", "value", "status", "n", "hits"))
    raw = data["timings"]
    csv_write(out / "latency.csv", timing_summary(raw),
              ("stage", "workload", "n", "median_ms", "p95_ms", "maximum_ms"))
    drift = data["experiments"].get("drift", {}).get("summaries", {})
    counts = [{"experiment": "drift", "method": method, **row["drift"]["counts"]} for method, row in drift.items()]
    counts.extend({"experiment": "incomplete_context", "method": row["method"], "missing": row["level"],
                   "pattern": row["pattern"], **row["counts"]} for row in incomplete)
    csv_write(out / "confusion_matrices.csv", counts,
              ("experiment", "method", "missing", "pattern", "tp", "fp", "fn", "tn",
               "abstained_positive", "abstained_negative"))
    csv_write(out / "precision_recall_f1.csv",
              [row for row in rows if row["metric"].endswith((".precision", ".recall", ".f1"))],
              ("metric", "value", "status", "n", "hits"))
    samples = data["experiments"].get("scalability", {}).get("extraction_samples", [])
    if isinstance(samples, list):
        csv_write(out / "scalability_samples.csv",
                  [{**row, "triples": sum(row["outputs"].values()), "error_count": len(row["errors"])}
                   for row in samples],
                  ("per_module_cap", "repeat", "mode", "sources_selected", "parsed_files", "reused_files",
                   "triples", "wall_seconds", "bytes_per_second", "peak_bytes", "error_count"))
    figures(out, data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--append-from", type=Path, action="append", default=[],
                        help="Combine a previous research run, with later bundles taking precedence")
    parser.add_argument("--merge-only", action="store_true", help="Regenerate exports from contributed run bundles")
    parser.add_argument("--git-latency", action="store_true", help="Measure Git-to-patch separately and attach it")
    for key in ("ofbiz-root", "fresh-ofbiz-output", "cold-peak-bytes", "cuad", "edgar-ttl", "edgar-gold",
                "cuad-live-results", "claim-pool", "claim-review", "incomplete-results", "live-repro-results",
                "bridge-ttl", "bridge-review", "model-manifest"):
        parser.add_argument("--" + key, type=Path)
    parser.add_argument("--java", default="java")
    parser.add_argument("--seed", type=int, default=20261204)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--hash-repeats", type=int, default=30)
    parser.add_argument("--cuad-count", type=int, default=25)
    parser.add_argument("--cuad-shacl-count", type=int, help="Limit SHACL to the first N sampled contracts")
    parser.add_argument("--timeout", type=int, default=1500)
    parser.add_argument("--only", choices=IDS, nargs="+", default=IDS)
    options = parser.parse_args()
    if min(options.repeats, options.hash_repeats, options.cuad_count, options.timeout) < 1:
        parser.error("counts and timeout must be positive")
    if options.claim_review and not options.claim_pool:
        parser.error("--claim-review requires --claim-pool")
    if options.cuad_shacl_count is not None and not 1 <= options.cuad_shacl_count <= options.cuad_count:
        parser.error("--cuad-shacl-count must be within [1, --cuad-count]")
    if options.merge_only and not options.append_from:
        parser.error("--merge-only requires --append-from")
    options.out.mkdir(parents=True, exist_ok=True)
    timings, failures, experiments = Timings(), {}, {}
    paths = [ROOT / "Context_Project_Proposal_Final.pdf", *DATA.glob("*.json"), *DATA.glob("*.ttl"),
             *Path(__file__).parent.glob("research_*"), Path(__file__),
             *ROOT.glob("src/contextgraph/**/*.py"), *ROOT.glob("ontology/*.ttl"),
             ROOT / "scripts/evaluate_incomplete_context.py", ROOT / "scripts/evaluate_probabilistic_extraction.py",
             ROOT / "scripts/evaluate_live_reproducibility.py", Path(__file__).with_name("ResearchJavaInventory.java")]
    for key in ("cuad", "edgar_ttl", "edgar_gold", "cuad_live_results", "claim_pool", "claim_review",
                "incomplete_results", "live_repro_results", "bridge_ttl", "bridge_review", "model_manifest"):
        if path := getattr(options, key):
            paths.append(path.resolve())
    metadata = {"revision": revision(), "hardware": machine_spec(), "python": platform.python_version(),
                "dependencies": {name: version(name) for name in
                                 ("rdflib", "pyoxigraph", "pyshacl", "lxml", "PyYAML", "reportlab",
                                  "tree-sitter", "tree-sitter-java", "dekobon-tree-sitter-groovy", "GitPython",
                                  "pypdf", "python-docx", "spacy", "en-core-web-sm", "httpx", "edgartools")},
                "input_sha256": {str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else path.name:
                                 digest(path) for path in sorted(set(paths)) if path.is_file()},
                "configuration": {key: [str(path) for path in value] if key == "append_from"
                                  else str(value) if isinstance(value, Path) else value
                                  for key, value in vars(options).items()}}
    if options.model_manifest:
        metadata["provider_model_manifest"] = json.loads(options.model_manifest.read_text(encoding="utf-8"))
    if options.merge_only:
        options.only = ()
    with TemporaryDirectory(prefix="final-research-") as workspace:
        scratch = Path(workspace)
        git_latency = (capture("Git-to-patch", lambda: git_to_patch_benchmark(scratch, timings, options.repeats),
                               failures) if options.git_latency else None)
        def execute(key, task):
            if key in options.only:
                experiments[key] = capture(key, task, failures)
                json_write(options.out / "partial.json", experiments)

        # Write partial evidence after each group so an interrupted long run remains inspectable.
        execute("ofbiz", lambda: disk_inventory(options, scratch))
        execute("semantics", lambda: {"reviewed_open_ended": reviewed_claims(
            options.claim_pool, options.claim_review, options.seed, options.out / "claims_for_review.json"),
            "cuad_expert_span_selection": load_live(options.cuad_live_results)})
        execute("ablation", lambda: {"controlled_replay": replay_ablation(DATA, timings),
                                     "cuad_expert_span_selection": load_live(options.cuad_live_results, methods_only=True)})
        execute("graph", lambda: graph_experiment(options, scratch, timings, failures))
        if {"drift", "remediation"} & set(options.only):
            evaluated = capture("drift and remediation policies", lambda: compare(DATA, timings), failures)
            for key in ("drift", "remediation"):
                if key in options.only:
                    experiments[key] = evaluated
        if experiments:
            json_write(options.out / "partial.json", experiments)
        local = None
        if {"scalability", "determinism"} & set(options.only):
            local = capture("local drift latency and verdict hashes",
                            lambda: local_latency(scratch, DATA, timings, options.repeats, options.hash_repeats), failures)
        def scalability():
            samples = capture("source size sweep", lambda: scale(
                options.ofbiz_root.resolve(), scratch, options.repeats, options.timeout), failures
                ) if options.ofbiz_root else unavailable("OFBiz source required.")
            if isinstance(samples, list):
                timings.rows.extend({"stage": f"extraction_{row['mode']}", "workload": str(row["per_module_cap"]),
                                     "status": "measured", "milliseconds": row["wall_seconds"]*1000}
                                    for row in samples)
            return {"local_drift": local, "extraction_samples": samples,
                    "end_to_end_git": capture("Git-to-patch", lambda: git_to_patch_benchmark(scratch, timings, options.repeats), failures),
                    "provider": load_live(options.cuad_live_results, methods_only=True)}
        execute("scalability", scalability)
        execute("determinism", lambda: {"deterministic_extraction": graph_hashes(scratch, options.hash_repeats),
                                       "verdicts": local, "live_llm_repeatability": (
                                           json.loads(options.live_repro_results.read_text(encoding="utf-8"))
                                           if options.live_repro_results else unavailable(
                                               "No independent repeated live run supplied."))})
        execute("incomplete_context", lambda: reuse_incomplete(options, scratch))
    priors = [json.loads(path.read_text(encoding="utf-8")) for path in options.append_from]
    recorded = [row for prior in priors for row in prior.get("timings", [])] + timings.rows
    prior_experiments, prior_failures = {}, {}
    for prior in priors:
        prior_experiments.update(prior.get("experiments", {}))
        prior_failures.update(prior.get("failures", {}))
    assembled = {**prior_experiments, **experiments}
    if git_latency is not None:
        assembled.setdefault("scalability", {})["end_to_end_git"] = git_latency
        if isinstance(git_latency, list):
            prior_failures.pop("Git-to-patch", None)
    if options.merge_only and options.live_repro_results and "determinism" in assembled:
        repeated = json.loads(options.live_repro_results.read_text(encoding="utf-8"))
        assembled["determinism"]["live_llm_repeatability"] = repeated
        recorded.extend({"stage": "live_cuad_single_prompt", "workload": "ollama_uncached",
                         "milliseconds": row["seconds"]*1000, "status": "measured"}
                        for row in repeated["runs"] if row.get("seconds") is not None and not row["failed"])
    if options.merge_only and options.cuad_live_results and "scalability" in assembled:
        assembled["scalability"]["provider"] = load_live(options.cuad_live_results, methods_only=True)
    write_outputs(options.out, {"schema_version": 1, "metadata": metadata,
                                "prior_run_metadata": [meta for prior in priors for meta in
                                                       [*prior.get("prior_run_metadata", []), prior["metadata"]]],
                                "experiments": assembled,
                                "timings": recorded, "timing_summary": timing_summary(recorded),
                                "failures": {**prior_failures, **failures}})
    return int(bool(failures))


def load_live(path, methods_only=False):
    if not path:
        return unavailable("Run the seeded live CUAD evaluator and pass --cuad-live-results.")
    payload = json.loads(path.read_text(encoding="utf-8"))
    status = payload.get("probabilistic", {}).get("successful_batches", 0)
    methods = ("deterministic", "probabilistic", "hybrid_without_corroboration", "hybrid")
    return {"origin": "real-expert-annotated-CUAD-closed-set-selection",
            "sha256": digest(path), "revision": payload["dataset_revision"], "source_sha256": payload["dataset_sha256"],
            "status": "measured" if status else "unavailable",
            "seed": payload["seed"], "n": len(payload["cases"]), "completed_cases": payload.get("completed_cases", 0),
            "eligible_contracts": payload.get("eligible_contracts"), "batch_size": payload.get("batch_size"),
            "case_index": [{key: row.get(key) for key in ("id", "source", "qa_id", "start", "end", "offset")}
                           for row in payload["cases"]] if not methods_only else [],
            "methods": {name: {key: value for key, value in payload.get(name, {}).items()
                               if not methods_only or key not in ("predictions", "decisions")}
                        for name in methods}}


def reuse_incomplete(options, scratch):
    if options.incomplete_results:
        path = options.incomplete_results
    else:
        path = scratch / "incomplete.json"
        subprocess.run([sys.executable, str(ROOT / "scripts/evaluate_incomplete_context.py"),
                        "--seed", str(options.seed), "--output", str(path)], check=True, timeout=options.timeout)
    return {"origin": "synthetic-held-out", "result_sha256": digest(path),
            **json.loads(path.read_text(encoding="utf-8"))}


if __name__ == "__main__":
    raise SystemExit(main())

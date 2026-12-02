"""Run the held-out system benchmark with local and optional source-backed datasets."""

from __future__ import annotations

import argparse
import importlib.metadata
import os
import platform
from pathlib import Path
from tempfile import TemporaryDirectory

from .benchmark_drift import benchmark
from .benchmark_extraction import (
    bridge_benchmark, cuad_benchmark, digest, document_benchmark, edgar_benchmark, git_to_patch_benchmark,
    incremental_benchmark, ofbiz_benchmark, semantic_benchmark, timed_router, workflow_benchmark,
)
from .evaluation_metrics import Timings, unavailable
from .evaluation_report import write_report
from .prob.router import Router

ROOT = Path(__file__).resolve().parents[2]
BENCHMARK = ROOT / "evaluation/system"


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def optional_run(task, *args):
    try:
        return task(*args)
    except (OSError, ValueError) as exc:
        return unavailable(f"{type(exc).__name__}: {exc}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--split", choices=("development", "held-out"), default="held-out")
    parser.add_argument("--scenarios", type=Path, default=BENCHMARK / "drift_scenarios.json")
    parser.add_argument("--drift-labels", type=Path, default=BENCHMARK / "drift_gold.json")
    parser.add_argument("--ofbiz-root", type=Path, default=os.environ.get("OFBIZ_ROOT"))
    parser.add_argument("--cuad-json", type=Path)
    parser.add_argument("--cuad-count", type=positive, default=25)
    parser.add_argument("--edgar-ttl", type=Path)
    parser.add_argument("--edgar-gold", type=Path)
    parser.add_argument("--documents", type=Path, default=ROOT / "dataset/enterprise-documents/manifest.yaml")
    parser.add_argument("--live-llm", action="store_true", help="Allow configured Groq or Ollama provider requests.")
    parser.add_argument("--seed", type=int, default=20261201)
    parser.add_argument("--repeats", type=positive, default=3)
    parser.add_argument("--corpus-repeats", type=positive, default=1)
    parser.add_argument("--bootstrap", type=positive, default=1000)
    parser.add_argument("--confidence-threshold", type=float, default=0.8)
    options = parser.parse_args(argv)
    if not 0 <= options.confidence_threshold <= 1:
        parser.error("--confidence-threshold must be in [0, 1]")
    if options.edgar_gold and not options.edgar_ttl:
        parser.error("--edgar-gold requires --edgar-ttl")
    timings = Timings()
    candidate = Router.from_env() if options.live_llm else None
    live = candidate if candidate and (candidate.primary or candidate.fallback) else None
    offline = Router(None)
    print("Measuring local workflow extraction and Git orchestration.", flush=True)
    with TemporaryDirectory(prefix="context-benchmark-") as scratch:
        workspace = Path(scratch)
        extraction = workflow_benchmark(BENCHMARK / "workflows", workspace, timings, options.repeats)
        incremental = incremental_benchmark(BENCHMARK / "workflows", workspace, timings, options.repeats)
        git_to_patch = git_to_patch_benchmark(workspace, timings, options.repeats)
    extraction["bridges"] = bridge_benchmark(BENCHMARK)
    extraction.update(semantic_benchmark(BENCHMARK, timings, live, options.confidence_threshold))
    print("Evaluating the OFBiz XML sample and enterprise documents.", flush=True)
    extraction["ofbiz"] = optional_run(ofbiz_benchmark, options.ofbiz_root,
                                       BENCHMARK / "ofbiz_sample.json", timings, options.repeats)
    extraction["enterprise_documents"] = optional_run(document_benchmark, options.documents, timings,
        timed_router(live, timings, "enterprise_documents") if live else offline, options.corpus_repeats)
    print("Evaluating public corpora and filing fixtures.", flush=True)
    extraction["cuad"] = optional_run(cuad_benchmark, options.cuad_json, options.cuad_count, options.seed, timings,
                                      options.corpus_repeats)
    try:
        extraction["edgar_fixture"], extraction["edgar"] = edgar_benchmark(
            ROOT, options.edgar_ttl, options.edgar_gold, timings)
    except (OSError, ValueError) as exc:
        extraction["edgar_fixture"], _ = edgar_benchmark(ROOT, None, None, timings)
        extraction["edgar"] = unavailable(f"{type(exc).__name__}: {exc}")
    print(f"Comparing methods on the {options.split} drift scenarios.", flush=True)
    predictions, summaries = benchmark(options.scenarios, options.drift_labels, options.split, timings,
                                       options.repeats, options.seed, options.bootstrap)
    fixtures = [path for path in BENCHMARK.rglob("*") if path.is_file()]
    code = [ROOT / "evaluate.py", ROOT / "scripts/demo_drift_orchestration.py",
            *sorted((ROOT / "src/contextgraph").rglob("*.py")), *sorted((ROOT / "ontology").glob("*.ttl"))]
    payload = {
        "schema_version": 1,
        "configuration": {"split": options.split, "seed": options.seed, "repeats": options.repeats,
                          "corpus_repeats": options.corpus_repeats, "bootstrap_draws": options.bootstrap,
                          "confidence_threshold": options.confidence_threshold, "live_llm_requested": options.live_llm,
                          "cuad_count": options.cuad_count},
        "platform": {"python": platform.python_version(), "system": platform.platform(), "machine": platform.machine(),
                     "dependencies": {name: importlib.metadata.version(name) for name in
                                      ("rdflib", "pyoxigraph", "pyshacl", "pypdf", "python-docx", "spacy", "reportlab")}},
        "inputs": {"fixture_sha256": {str(path.relative_to(ROOT)): digest(path) for path in sorted(fixtures)},
                   "source_sha256": {str(path.relative_to(ROOT)): digest(path) for path in code},
                   "scenarios_sha256": digest(options.scenarios), "drift_labels_sha256": digest(options.drift_labels)},
        "extraction": extraction, "drift": {"predictions": predictions, "summaries": summaries},
        "performance": {"samples": timings.rows, "summary": timings.summary(), "incremental_equivalence": incremental,
                        "git_to_patch_runs": git_to_patch,
                        "external_llm": "measured in provider call rows" if live else unavailable("No live model enabled.")},
    }
    write_report(payload, options.out)
    print(f"Evaluation written to {options.out.resolve()}")
    return 0

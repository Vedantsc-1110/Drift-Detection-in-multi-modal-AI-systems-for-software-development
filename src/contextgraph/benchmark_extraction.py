"""Run source-backed extraction and exact-label scoring without mixing corpora."""

from __future__ import annotations

import hashlib
import json
import random
import re
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch
from urllib.parse import quote

import yaml
from git import Actor, Repo
from rdflib import Graph, Literal
from rdflib.namespace import RDF, RDFS

from .assertions import CTX, evidence, observe
from .benchmark_drift import TIME
from .bridges import bridges_graph, discover_bridges
from .contract_pipeline import extract_source, run
from .contract_store import ContractStore
from .contract_validate import validate_partitions
from .drift.incremental import extract_commit, normalize_commit
from .drift.orchestration import Orchestrator
from .evaluation_metrics import ratio, unavailable
from .prob import code_semantic, cuad, cuad_source, documents, edgar
from .prob.router import Router
from .prob.ttl_output import merge_graphs
from .triple_builder import build_graph, file_uri


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def findings(items):
    return ratio(sum(item["present"] for item in items), len(items))


def row(name, expected):
    return {"id": name, "present": bool(expected)}


def validated(partitions):
    report = validate_partitions(partitions, pyshacl_check=True)
    scope = report["pyshacl"]
    return {"valid_assertion_rate": ratio(report["valid_assertions"], report["total_assertions"], interval=False),
            "shacl_conforms": scope["conforms"], "combined_conforms": report["conforms"],
            "shacl_violations": len(scope["violations"]), "consistency_violations": report["shacl_violations"],
            "missing_provenance": report["missing_provenance"], "graphs": report["graphs"],
            "violation_examples": (report["violations"] + scope["violations"])[:12]}


def check_workflows(graphs):
    airflow, actions = graphs["urn:airflow"], graphs["urn:cicd"]
    dag = CTX["DAG/regional_timetable"]
    tests = [
        ("DAG declared", (dag, RDF.type, CTX.DAG)),
        ("weekly schedule", (dag, CTX.scheduledAt, Literal("0 4 * * 1"))),
    ]
    for task in ("stage", "inspect", "archive", "publish"):
        resource = CTX[f"Task/regional_timetable/{task}"]
        tests += [(f"{task} membership", (dag, CTX.hasTask, resource)),
                  (f"{task} class", (resource, CTX.operatorType, Literal("EmptyOperator")))]
    for dependent, prerequisite in (("inspect","stage"),("archive","stage"),("publish","inspect"),("publish","archive")):
        tests.append((f"{dependent} needs {prerequisite}",
                      (CTX[f"Task/regional_timetable/{dependent}"], CTX.dependsOn,
                       CTX[f"Task/regional_timetable/{prerequisite}"])))
    airflow_checks = [row(name, triple in airflow) for name, triple in tests]
    jobs = {key: next(actions.subjects(CTX.jobId, Literal(key)), None) for key in ("build", "audit", "publish")}
    workflow = next(actions.subjects(RDFS.label, Literal("Timetable release")), None)
    actions_checks = [row("workflow declared", workflow is not None and (workflow, RDF.type, CTX.Workflow) in actions)]
    for key, node in jobs.items():
        actions_checks.append(row(f"{key} job", workflow is not None and node is not None and
                                  (workflow, CTX.hasJob, node) in actions))
    for dependent, prerequisite in (("audit","build"),("publish","build"),("publish","audit")):
        target, source = jobs[dependent], jobs[prerequisite]
        actions_checks.append(row(f"{dependent} needs {prerequisite}",
                                  target is not None and source is not None and (target, CTX.dependsOn, source) in actions))
    actions_checks += [row("checkout action", (None, CTX.usesAction, Literal("actions/checkout@v4")) in actions),
                       row("signing secret name", (None, CTX.usesSecret, Literal("TIMETABLE_SIGNING")) in actions),
                       row("workflow environment name", workflow is not None and
                           (workflow, CTX.environmentVariable, Literal("REGION")) in actions)]
    return {"airflow": airflow_checks, "github_actions": actions_checks}


def workflow_benchmark(root, directory, timings, repeats):
    graphs = {}
    source_files = {path.relative_to(root).as_posix(): digest(path) for path in root.rglob("*") if path.is_file()}
    for index in range(repeats):
        target = directory / f"workflow-{index}"
        manifest = timings.call("extraction_full", "synthetic_workflows", run, root, target, TIME)
        if manifest["errors"]:
            raise ValueError(f"workflow extraction failed: {manifest['errors']}")
    for name in ("airflow", "cicd"):
        graphs[f"urn:{name}"] = Graph().parse(target / f"{name}.ttl")
    for index in range(repeats):
        store = ContractStore(directory / f"workflow-quads-{index}")
        try:
            for name, graph in graphs.items():
                timings.call("rdf_graph_loading", "synthetic_workflows", store.load_graph, graph, name)
            timings.call("sparql_latency", "synthetic_workflows", store.sparql,
                         f"SELECT ?s ?o WHERE {{ GRAPH <urn:airflow> {{ ?s <{CTX.dependsOn}> ?o }} }} LIMIT 100")
        finally:
            store.close()
    return {name: {"origin": "synthetic-held-out", "input_sha256": source_files,
                    "checks": checks, "deterministic_extraction_recall": findings(checks),
                    "validation": validated({f"urn:{'cicd' if name == 'github_actions' else name}":
                                              graphs[f"urn:{'cicd' if name == 'github_actions' else name}"]})}
            for name, checks in check_workflows(graphs).items()}


def incremental_benchmark(root, directory, timings, repeats):
    repo = Repo.init(directory / "incremental", mkdir=True)
    files = sorted(root.rglob("*.py")) + sorted(root.rglob("*.yml"))
    checkout = Path(repo.working_tree_dir)
    paths = []
    for source in files:
        destination = checkout / source.relative_to(root)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(source.read_bytes())
        paths.append(destination.relative_to(checkout).as_posix())
    author = Actor("Evaluation fixture", "evaluation@example.test")
    repo.index.add(paths)
    old = repo.index.commit("Benchmark baseline", author=author, committer=author)
    baseline, _, _ = extract_commit(old, {}, timestamp=TIME)
    dag = checkout / paths[0]
    dag.write_text(dag.read_text().replace("0 4 * * 1", "0 5 * * 1"), encoding="utf-8")
    if dag.read_bytes() == files[0].read_bytes():
        raise ValueError("incremental workload expects a changed schedule")
    repo.index.add(paths[:1])
    new = repo.index.commit("Change schedule", author=author, committer=author)
    for _ in range(repeats):
        cold, full, _ = timings.call("git_extraction_full", "same_commit", extract_commit, new, {}, timestamp=TIME)
        warm, incremental, _ = timings.call("incremental_extraction", "same_commit", extract_commit,
                                            new, baseline, timestamp=TIME)
        fresh_graphs = normalize_commit(checkout, cold, TIME)
        reused_graphs = normalize_commit(checkout, warm, TIME)
        if fresh_graphs.keys() != reused_graphs.keys() or any(
            set(graph) != set(reused_graphs[name]) for name, graph in fresh_graphs.items()
        ):
            raise ValueError("cold and incremental extraction produced different RDF for the same Git commit")
    return {"files": paths, "full_processed": full["processed"], "incremental_processed": incremental["processed"],
            "incremental_reused": incremental["reused"], "normalized_rdf_equal": True}


def git_to_patch_benchmark(directory, timings, repeats):
    from scripts.demo_drift_orchestration import run_demo

    runs = []
    original = Orchestrator.run

    def measured(engine, *args, **kwargs):
        stage = "git_to_patch" if engine.registry.agents() else "git_baseline_publication"
        return timings.call(stage, "finpay_git_demo", original, engine, *args, **kwargs)

    with patch.object(Orchestrator, "run", measured):
        for index in range(repeats):
            result = run_demo(directory / f"git-demo-{index}")
            runs.append({"patches": sum(bool(row["patch"]) for row in result["agents"].values()),
                         "agents": len(result["agents"]), "extracted_files": result["extraction"]["processed"]})
    return runs


def ofbiz_benchmark(root, gold_path, timings, repeats):
    if root is None:
        return unavailable("Set OFBIZ_ROOT or --ofbiz-root to an Apache OFBiz 24.09 checkout.")
    root = Path(root).resolve()
    gold = read_json(gold_path)
    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    if not version.startswith("24.09"):
        return unavailable("The supplied checkout VERSION does not identify the OFBiz 24.09 series.")
    trees, manifest, checks = {}, {}, []
    for source, kind, label in gold["declarations"]:
        if source not in trees:
            path = root / source
            trees[source] = ET.parse(path).getroot()
            manifest[source] = digest(path)
        name = "name" if kind == "service" else "entity-name"
        if not any(node.attrib.get(name) == label for node in trees[source].iter(kind)):
            raise ValueError(f"gold declaration {kind} {label} is absent from {source}")
    for _ in range(repeats):
        def build():
            facts = [fact for source in manifest for fact in extract_source(root, root / source)["facts"]]
            return build_graph(facts, root, TIME)
        graph = timings.call("extraction_full", "ofbiz_xml_sample", build)
    for source, kind, label in gold["declarations"]:
        subject = CTX[f"{kind.title()}/{label}"]
        checks.append(row(f"{source}#{label}", (subject, RDF.type, CTX[kind.title()]) in graph and
                          (subject, CTX.definedIn, file_uri(source)) in graph))
    return {"origin": "real", "version": version, "scope": "fixed XML sample across Order, Accounting and Party",
            "input_sha256": manifest, "checks": checks, "deterministic_extraction_recall": findings(checks),
            "validation": validated({"urn:ofbiz_structural": graph})}


def document_benchmark(path, timings, router, repeats):
    path = Path(path)
    manifest = yaml.safe_load(path.read_text(encoding="utf-8"))
    docs = manifest["documents"]
    paths = [path.parent / item["path"] for item in docs]
    ids = [item["id"] for item in docs]
    titles = {item["id"]: item["title"] for item in docs}
    for _ in range(repeats):
        first = len(timings.rows)
        result = timings.call("document_pipeline_wall", "enterprise_documents", documents.process_corpus,
                              paths, router, ids, generated_at=TIME, titles=titles)
        wall = timings.rows[-1]["milliseconds"]
        external = sum(item["milliseconds"] for item in timings.rows[first:-1]
                       if item["stage"] == "external_llm_provider")
        timings.rows.append({"stage": "document_local", "workload": "enterprise_documents", "status": "measured",
                             "milliseconds": max(0.0, wall - external)})
    graph = result["graph"]
    readability = []
    for key, title in titles.items():
        document = CTX["Document/" + quote(key, safe="-_.")]
        readability.append(row(key, (document, RDF.type, CTX.Document) in graph and
                               (document, RDFS.label, Literal(title)) in graph))
    return {"origin": "synthetic" if manifest.get("synthetic") else "user-supplied",
            "files": len(paths), "formats": dict(sorted(Counter(p.suffix for p in paths).items())),
            "manifest_sha256": digest(path),
            "input_sha256": {item["id"]: digest(source) for item, source in zip(docs, paths)},
            "document_readability": findings(readability), "checks": readability,
            "ner_entities": sum(item["entities"] for item in result["results"]),
            "claims": sum(len(item["scored"]) for item in result["results"]),
            "models": sorted({model for item in result["results"] for model in item["models"]}),
            "diagnostics": result["errors"], "probabilistic_extraction_precision": unavailable(
                "No independent semantic claim judgments accompany the enterprise corpus."),
            "validation": validated({"urn:document_semantic": graph})}


def cuad_benchmark(archive, sample_size, seed, timings, repeats, *, shacl_count=None):
    if archive is None:
        return unavailable("Supply the pinned original CUAD v1 archive with --cuad-json.")
    cuad_source.verify(archive)
    adapted = cuad_source.load_original(archive)
    original = read_json(archive)["data"]
    selected = sorted(random.Random(seed).sample(range(len(original)), sample_size))
    def extract():
        return [cuad.extract_contract(adapted[index], generated_at=TIME, semantic=False)["graph"]
                for index in selected]
    for _ in range(repeats):
        partitions = timings.call("extraction_full", "real_cuad", extract)
        graph = timings.call("rdf_partition_merge", "real_cuad", merge_graphs, partitions)
    scoped_validation = (merge_graphs(partitions[:shacl_count])
                         if shacl_count is not None and shacl_count < sample_size else None)
    del partitions
    expected, observed, documents_checked = set(), set(), []
    for index in selected:
        doc = original[index]
        contract_id = doc["title"]
        offset, parts = 0, []
        for paragraph in doc["paragraphs"]:
            parts.append(paragraph["context"])
            for qa in paragraph["qas"]:
                for answer in qa["answers"]:
                    start = offset + answer["answer_start"]
                    text = answer["text"]
                    expected.add((contract_id, qa["id"], start, start+len(text), text))
            offset += len(paragraph["context"])+2
        node = next(graph.subjects(CTX.sourceIdentifier, Literal(contract_id)), None)
        documents_checked.append(row(contract_id, node is not None and
                                     graph.value(node, CTX.sourceText) == Literal("\n\n".join(parts))))
        for clause in graph.objects(node, CTX.hasClause) if node is not None else ():
            qa_id = graph.value(clause, CTX.sourceIdentifier)
            if qa_id:
                observed.add((contract_id, str(qa_id), int(graph.value(clause, CTX.charStart)),
                               int(graph.value(clause, CTX.charEnd)), str(graph.value(clause, RDFS.label))))
    if scoped_validation is None:
        validation = validated({"urn:cuad": graph})
        validation["shacl_documents"] = sample_size
    else:
        validation = validated({"urn:cuad": scoped_validation})
        validation.update(shacl_documents=shacl_count, shacl_selected_source_indices=selected[:shacl_count],
                          full_partition_shacl="not run")
    return {"origin": "real", "citation": cuad_source.DATASET, "revision": cuad_source.REVISION,
            "input_sha256": digest(archive), "selected_source_indices": selected,
            "documents": documents_checked, "document_text_accuracy": findings(documents_checked),
            "annotation_projection_recall": ratio(len(expected & observed), len(expected), interval=False),
            "annotation_projection_precision": ratio(len(expected & observed), len(observed), interval=False),
            "validation": validation}


def edgar_benchmark(root, ttl, gold_path, timings):
    source = root / "tests/fixtures/edgar/sample_10k.txt"
    graph = timings.call("extraction_full", "synthetic_sec_fixture", edgar.extract_filing,
                         "synthetic-acme", source, generated_at=TIME, semantic=False)["graph"]
    sections = {str(item) for item in graph.objects(None, CTX.sectionItem)}
    checks = [row(f"Item {item}", item in sections) for item in ("1", "1A", "7")]
    fixture = {"origin": "synthetic", "input_sha256": digest(source), "checks": checks,
               "section_recall": findings(checks), "validation": validated({"urn:edgar": graph})}
    if ttl is None:
        return fixture, unavailable("No actual SEC extraction supplied. Use --edgar-ttl with pinned source-backed output.")
    actual = timings.call("rdf_turtle_parse", "real_edgar", Graph().parse, ttl, format="turtle")
    filings = set(actual.subjects(RDF.type, CTX.Filing))
    from rdflib.namespace import PROV
    if not filings or not all(any(re.match(r"https://www\.sec\.gov/Archives/edgar/data/", str(uri))
                                  for uri in actual.objects(filing, PROV.hadPrimarySource)) for filing in filings):
        raise ValueError("--edgar-ttl needs actual SEC filing records with SEC primary source URLs")
    metric = unavailable("Supply independent accession and section labels with --edgar-gold.")
    if gold_path:
        items = read_json(gold_path)["items"]
        inventory = {(str(actual.value(filing, CTX.sourceIdentifier)), str(item))
                     for filing in filings for section in actual.objects(filing, CTX.hasSection)
                     for item in actual.objects(section, CTX.sectionItem)}
        metric = ratio(sum(tuple(item) in inventory for item in items), len(items))
    return fixture, {"origin": "real-supplied-rdf", "filings": len(filings), "input_sha256": digest(ttl),
                     "gold_sha256": digest(gold_path) if gold_path else None,
                     "section_recall": metric, "validation": validated({"urn:edgar": actual})}


def bridge_benchmark(directory):
    graph = Graph().parse(directory / "bridge_source.ttl")
    for name in ("invokesService", "constrains", "relatedTo", "mentionsEntity", "referencesModule"):
        for triple in list(graph.triples((None, CTX[name], None))):
            observe(graph, triple, evidence(CTX.BenchmarkSource, "urn:benchmark:bridge-source", TIME, 1.0,
                                            "deterministic", triple[0].n3()))
    candidates = discover_bridges(graph)
    projected = bridges_graph(candidates)
    checks = []
    for s, p, o, expected in read_json(directory / "bridge_gold.json")["items"]:
        asserted = (CTX[s], CTX[p], CTX[o]) in projected
        checks.append({"triple": [s,p,o], "expected": expected, "predicted": asserted, "present": expected == asserted})
    return {"origin": "synthetic-held-out", "cross_artifact_linking_accuracy": findings(checks), "checks": checks,
            "candidate_count": sum(item["status"] == "candidate" for item in candidates),
            "verified_count": sum(item["status"] == "verified" for item in candidates)}


class ReplayProvider:
    name = "fixture:semantic-replay"

    def __init__(self, path):
        self.text = Path(path).read_text(encoding="utf-8")

    def complete_json(self, system, user):
        return self.text


class TimedProvider:
    """Preserve provider behavior and measure total provider latency including retries."""

    def __init__(self, provider, timings, workload):
        self.provider = provider
        self.name = provider.name
        self.timings = timings
        self.workload = workload

    def complete(self, system, user):
        return self.timings.call("external_llm_provider", self.workload, self.provider.complete, system, user)


def timed_router(router, timings, workload):
    return Router(*(TimedProvider(provider, timings, workload) if provider else None
                    for provider in (router.primary, router.fallback)))


def semantic_scores(gold, claims, threshold):
    keys = ("subject", "predicate", "object")
    predictions = []
    for claim in claims:
        key = tuple((claim.get("canonical_" + field) or claim[field])
                    .removeprefix(str(CTX)).removeprefix("ctx:") for field in keys)
        predictions.append({"triple": list(key), "correct": gold.get(key), "model": claim["model"],
                            "original_confidence": claim["original_confidence"], "adjusted_confidence": claim["confidence"],
                            "corroboration": claim["corroboration_status"]})
    if len({tuple(item["triple"]) for item in predictions}) != len(predictions):
        raise ValueError("claim scoring requires distinct canonical relationships")
    judged = [item for item in predictions if item["correct"] is not None]
    positives = sum(gold.values())
    results = {}
    for key in ("original_confidence", "adjusted_confidence"):
        values = sorted({0.0, 1.0, threshold, *(item[key] for item in judged)}, reverse=True)
        curve = []
        for cutoff in values:
            predicted = [item for item in judged if item[key] >= cutoff]
            correct = sum(item["correct"] for item in predicted)
            curve.append({"threshold": cutoff, "precision": ratio(correct, len(predicted)),
                          "recall": ratio(correct, positives)})
        results[key] = {"at_threshold": next(point for point in curve if point["threshold"] == threshold),
                        "curve": curve}
    return {"predictions": predictions, "judgment_coverage": ratio(len(judged), len(predictions)),
            "probabilistic_extraction_precision": results["adjusted_confidence"]["curve"][-1]["precision"],
            "corroboration_ablation": results}


def semantic_benchmark(directory, timings, router, threshold):
    graph = Graph().parse(directory / "semantic_evidence.ttl")
    gold = {tuple(item[:3]): item[3] for item in read_json(directory / "semantic_gold.json")["items"]}
    replay = ReplayProvider(directory / "semantic_replay.json")
    results = {}
    for name, provider in (("recorded_fixture", Router(replay)), ("live_llm", router)):
        if provider is None:
            results[name] = unavailable("Opt in with --live-llm and configure Groq or Ollama.")
            continue
        workload = f"semantic_{name}"
        selected = timed_router(provider, timings, workload) if name == "live_llm" else provider
        started = perf_counter_ns()
        first = len(timings.rows)
        extracted = code_semantic.extract_module_semantics("Transit", graph, selected, TIME)
        wall = (perf_counter_ns()-started)/1_000_000
        external = sum(item["milliseconds"] for item in timings.rows[first:]
                       if item["stage"] == "external_llm_provider")
        timings.rows.append({"stage":"semantic_local", "workload":workload, "status":"measured",
                             "milliseconds":max(0.0, wall-external)})
        results[name] = {"origin": "synthetic-replay" if name == "recorded_fixture" else "live-on-synthetic",
                         "diagnostics": extracted["errors"], "model": extracted["model"],
                         "local_ms": max(0.0, wall-external), "external_provider_ms": external if name == "live_llm" else None,
                         **semantic_scores(gold, extracted["scored"], threshold)}
    return results

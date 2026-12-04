"""Incremental re-extraction hook (§7.3 Step 2, PART4 Task 4.3).

SHA-256 per file vs a JSON cache; unchanged files are skipped; the
configured extractor COMMAND (never an import — Step 2 discipline) runs via
subprocess once per changed file and must write Turtle to its {out} path.
Outputs merge into one rdflib graph. No network access.
"""

from __future__ import annotations

import hashlib
import ast
import io
import json
import subprocess
import tokenize
from pathlib import Path

import rdflib


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_cache(cache_path: Path) -> dict:
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        return dict(data) if isinstance(data, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError, OSError, ValueError):
        return {}


def run_incremental(root, cache_path, extractor_cmd: list, out_dir,
                    extensions=(".xml",), merged_name: str = "merged.ttl") -> dict:
    """Run the extractor command only for new/changed files.

    extractor_cmd: argv template with {file} (source) and {out} (.ttl target)
    placeholders. Returns {processed, skipped, merged, triples, cache}.
    """
    root, cache_path, out_dir = Path(root), Path(cache_path), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if "{file}" not in extractor_cmd or "{out}" not in extractor_cmd:
        raise ValueError("extractor_cmd must contain {file} and {out} placeholders")
    wanted = {e.lower() if e.startswith(".") else "." + e.lower() for e in extensions}
    candidates = sorted(p for p in root.rglob("*")
                        if p.is_file() and p.suffix.lower() in wanted)
    previous = _load_cache(cache_path)
    cache, processed, skipped = {}, [], []
    for path in candidates:
        rel = path.relative_to(root).as_posix()
        digest = sha256_file(path)
        cache[rel] = digest
        # Preserve the whole relative path and source suffix: same-named files
        # in different components (or a.xml versus a.java) must never collide.
        target = out_dir / (rel + ".ttl")
        if previous.get(rel) == digest and target.is_file():
            skipped.append(rel)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        argv = [arg.format(file=str(path), out=str(target)) for arg in extractor_cmd]
        completed = subprocess.run(argv, capture_output=True, text=True, timeout=300)
        if completed.returncode != 0:
            raise RuntimeError("extractor failed for %s: %s" % (rel, completed.stderr.strip()))
        if not target.is_file():
            raise RuntimeError("extractor produced no .ttl for %s" % rel)
        processed.append(rel)
    processed.sort()
    skipped.sort()
    merged = rdflib.Graph()
    for rel in processed:
        merged.parse(str(out_dir / (rel + ".ttl")), format="turtle")
    merged_path = out_dir / merged_name
    merged_path.write_text(merged.serialize(format="turtle"), encoding="utf-8")
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(cache, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return {"processed": processed, "skipped": skipped, "merged": str(merged_path),
            "triples": len(merged), "cache": cache}


def _ofbiz_source(path):
    parts = path.parts
    if len(parts) == 1:
        return path.name in {"build.gradle", "dependencies.gradle"}
    if parts[:3] == ("applications", "datamodel", "entitydef"):
        return path.name in {"order-entitymodel.xml", "accounting-entitymodel.xml", "party-entitymodel.xml"}
    # CI and Airflow can coexist with tracked application modules.
    if parts[0] in {".github", "airflow", "dags", "cicd"}:
        return True
    if len(parts) < 3 or parts[0] != "applications" or parts[1] not in {"order", "accounting", "party"}:
        return False
    return (path.suffix.lower() != ".xml" or parts[2] in {"servicedef", "entitydef", "testdef", "widget"}
            or path.name == "ofbiz-component.xml" or
            (path.parent.name == "WEB-INF" and (path.name == "web.xml" or path.name.endswith("controller.xml"))))


def source_module(path):
    from urllib.parse import quote
    from ..assertions import CTX

    return CTX["CodeModule/" + quote(str(path), safe="")]


def python_imports(data):
    """Capture statically written imports without executing the module."""
    encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
    tree = ast.parse(data.decode(encoding))
    imports = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend({"module": alias.name, "level": 0, "names": [], "line": node.lineno}
                           for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imports.append({"module": node.module or "", "level": node.level,
                            "names": [alias.name for alias in node.names], "line": node.lineno})
    return imports


def resolve_python_imports(path, imports, available):
    """Resolve only imports that identify a unique tracked Python module."""
    from pathlib import PurePosixPath

    source = PurePosixPath(path)
    package = list(source.parent.parts)
    for item in imports:
        level = item["level"]
        if level and level > len(package):
            continue
        base = package[:len(package) - level + 1] if level else []
        parts = base + item["module"].split(".") if item["module"] else base
        candidates = [parts]
        if isinstance(item["names"], list):
            candidates.extend(parts + name.split(".") for name in item["names"] if name != "*")
        for candidate in candidates:
            if not candidate:
                continue
            stem = "/".join(candidate)
            matches = [name for name in (stem + ".py", stem + "/__init__.py") if name in available]
            if len(matches) == 1 and matches[0] != path:
                yield matches[0], item["line"]


def _parser_digest():
    from .. import contract_pipeline
    directory = Path(contract_pipeline.__file__).parent
    git_sources = Path(__file__).resolve()
    # Changes to parser contracts also invalidate the old cache.
    files = [git_sources, directory / "contract_pipeline.py", directory / "facts.py",
             directory / "provenance.py", directory / "prob/document_source.py",
             directory / "prob/chunker.py", git_sources.with_name("document_facts.py"),
             git_sources.with_name("registry.py"), *sorted((directory / "parsers").glob("*.py"))]
    return hashlib.sha256(b"".join(file.read_bytes() for file in files)).hexdigest()


def extract_commit(commit, previous, *, seed_path=None, timestamp, documents_dir=None, partitions_dir=None,
                   include_file_inventory=False):
    """Read fixed Git blobs and cache parser outputs by repository-relative path."""
    import tempfile
    from pathlib import PurePosixPath

    from ..contract_pipeline import EXTENSIONS, extract_source
    from ..contract_store import GRAPH_FILES
    from ..parsers import js_modules
    from .document_facts import DOCUMENT_TYPES, extract_document
    from .change_detector import SOURCE_SUFFIXES

    inputs = {item.path: item for item in commit.tree.traverse()
              if item.type == "blob" and item.mode in {0o100644, 0o100755}}
    modules = {"order", "accounting", "party"}
    scoped = modules <= {p.split("/")[1] for p in inputs if p.startswith("applications/") and p.count("/") >= 2}
    eligible = {name: item for name, item in inputs.items()
                if (path := PurePosixPath(name)).suffix.lower() in EXTENSIONS | SOURCE_SUFFIXES
                and (not scoped or _ofbiz_source(path))}
    documents = {name for name in inputs if documents_dir and
                 PurePosixPath(name).is_relative_to(documents_dir) and PurePosixPath(name).suffix.lower() in DOCUMENT_TYPES}
    source_graphs = {str(PurePosixPath(partitions_dir) / filename): uri for uri, filename in
                     {**GRAPH_FILES, "urn:bridges": "bridges.ttl"}.items()} if partitions_dir else {}
    extra = {name: item for name, item in inputs.items() if name in documents or name in source_graphs}
    eligible.update(extra)
    if include_file_inventory:
        eligible.update(inputs)
    repository = Path(commit.repo.working_tree_dir).resolve().as_uri()
    seed = inputs.get(seed_path) if seed_path else None
    if seed_path and seed is None:
        raise ValueError(f"authored RDF seed is absent from commit {commit.hexsha}: {seed_path}")
    digest = _parser_digest()
    old = previous.get("files", {})
    if previous.get("parser") != digest:
        old = {}
    rows, extracted, reused = {}, [], []
    with tempfile.TemporaryDirectory(prefix="context-commit-") as workspace:
        stage = Path(workspace).resolve()
        for name, blob in sorted(eligible.items()):
            if name in old and old[name]["blob"] == blob.hexsha:
                rows[name] = old[name]
                reused.append(name)
                continue
            path = stage / name
            if not path.resolve().is_relative_to(stage):
                raise ValueError(f"invalid tracked source path: {name}")
            path.parent.mkdir(parents=True, exist_ok=True)
            data = blob.data_stream.read()
            path.write_bytes(data)
            digest_file = hashlib.sha256(data).hexdigest()
            graph, warnings, entry = None, [], None
            partition = source_graphs.get(name)
            try:
                if name in documents:
                    graph, warnings = extract_document(path, name, timestamp, repository, digest_file)
                    partition = "urn:document_semantic"
                elif partition:
                    graph = data.decode("utf-8")
                    rdflib.Graph().parse(data=graph, format="turtle")
                elif path.suffix.lower() in EXTENSIONS and (not scoped or _ofbiz_source(PurePosixPath(name))):
                    entry = extract_source(stage, path, source=data, digest=digest_file)
            except Exception as exc:
                raise ValueError(f"extraction failed for {name}: {exc}") from exc
            if entry and any("recovered syntax errors" in message for message in entry["warnings"]):
                raise ValueError(f"extraction failed for {name}: AST contains syntax errors")
            rows[name] = {"blob": blob.hexsha, "sha256": digest_file, "extraction": entry,
                          "source": include_file_inventory or path.suffix.lower() in SOURCE_SUFFIXES,
                          "extracted_at": timestamp}
            if path.suffix.lower() == ".py":
                try:
                    rows[name]["python_imports"] = python_imports(data)
                except (SyntaxError, UnicodeError, LookupError) as exc:
                    warnings.append(f"Python import analysis failed ({type(exc).__name__})")
                    rows[name]["warnings"] = warnings
            if path.suffix.lower() in js_modules.EXTENSIONS:
                rows[name]["js_imports"] = js_modules.module_references(data, path.suffix.lower())
            if partition:
                rows[name].update(partition=partition, rdf=graph, warnings=warnings)
            extracted.append(name)
    seed_text = seed.data_stream.read().decode("utf-8") if seed else ""
    cache = {"parser": digest, "files": rows, "seed": seed.hexsha if seed else None}
    summary = {"processed": extracted, "reused": reused,
               "removed": sorted(previous.get("files", {}).keys() - rows.keys()),
               "seed_changed": previous.get("seed") != cache["seed"],
               "warnings": [{"path": path, "message": msg} for path, row in rows.items()
                            for msg in [*(row["extraction"] or {}).get("warnings", ()), *row.get("warnings", ())]]}
    return cache, summary, seed_text


def normalize_commit(root, cache, timestamp):
    """Resolve references against all retained facts and attach source ownership."""
    from copy import deepcopy
    from rdflib import Literal, URIRef
    from rdflib.namespace import RDF, RDFS

    from ..assertions import CTX, evidence, observe
    from ..contract_pipeline import _resolve_references
    from ..contract_store import GRAPH_FILES
    from ..normalization import add_bridges
    from ..parsers.js_modules import resolve_modules
    from ..triple_builder import build_graph, file_uri, route_filename

    hashes = {path: row["sha256"] for path, row in cache["files"].items()}
    times = {path: row["extracted_at"] for path, row in cache["files"].items()}
    facts, candidates = [], []
    for entry in (row["extraction"] for row in cache["files"].values() if row["extraction"]):
        facts.extend(deepcopy(entry["facts"]))
        candidates.extend(entry["references"])
    _resolve_references(facts, candidates)
    groups = {name: [] for name in GRAPH_FILES.values()}
    for fact in facts:
        groups[route_filename(fact)].append(fact)
    repository = Path(root).resolve().as_uri()
    partitions = {uri: build_graph(groups[name], root, timestamp, manifest_hashes=hashes,
                                  repository_uri=repository, source_times=times)
                  for uri, name in GRAPH_FILES.items() if name in {"ofbiz_structural.ttl", "airflow.ttl", "cicd.ttl"}}
    structural = partitions["urn:ofbiz_structural"]
    for path, row in cache["files"].items():
        if not row["source"]:
            continue
        module, location = source_module(path), file_uri(path)
        witness = evidence(CTX.GitExtractor, location, times[path], 1.0, "deterministic", "whole file",
                           sourceHash=row["sha256"])
        witness[CTX.sourceRepository] = URIRef(repository)
        for predicate, obj in ((RDF.type, CTX.CodeModule), (RDFS.label, Literal(path)),
                               (CTX.hasVersion, Literal(row["blob"]))):
            triple = (module, predicate, obj)
            structural.add(triple)
            observe(structural, triple, witness)
        structural.add((module, CTX.definedIn, location))
        for artifact in sorted(set(structural.subjects(CTX.definedIn, location))):
            if artifact == module or (artifact, RDF.type, RDF.Statement) in structural:
                continue
            if any((artifact, RDF.type, kind) in structural for kind in (
                CTX.JavaClass, CTX.JavaMethod, CTX.Service, CTX.BuildModule,
            )):
                triple = (module, CTX.hasCodeArtifact, artifact)
                structural.add(triple)
                observe(structural, triple, witness)
    files = {path for path, row in cache["files"].items() if row["source"]}
    python_files = {path for path in files if path.endswith(".py")}
    for path in sorted(files):
        row = cache["files"][path]
        if path in python_files:
            method = "python-ast-import"
            links = ((target, line, "imports " + Path(target).name)
                     for target, line in resolve_python_imports(path, row.get("python_imports", ()), python_files))
        else:
            method = "javascript-typescript-ast-import"
            links = ((target, line, item["label"]) for item in row.get("js_imports", ())
                     for target, line in resolve_modules(path, (item,), files))
        for target, line, label in links:
            triple = (source_module(path), CTX.dependsOn, source_module(target))
            structural.add(triple)
            witness = evidence(CTX.GitExtractor, file_uri(path), times[path], 1.0, "deterministic",
                               f"line {line}", atLine=line, sourceHash=row["sha256"], relationshipLabel=label)
            witness[CTX.sourceRepository] = URIRef(repository)
            witness[CTX.extractionMethod] = Literal(method)
            observe(structural, triple, witness)
    for row in cache["files"].values():
        if row.get("partition"):
            partitions.setdefault(row["partition"], rdflib.Graph()).parse(data=row["rdf"], format="turtle")
    return add_bridges(partitions)

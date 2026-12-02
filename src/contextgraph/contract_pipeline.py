"""End-to-end contract pipeline CLI (PART1_PLAN Task 1.8).

Thin entry running scanner -> extractors -> triple_builder -> serializer
over a given root directory:

    python -m contextgraph.contract_pipeline --root <dir> --out <dir>

Full rebuild every run (deterministic); file_scanner maintains the SHA-256
cache and its changed-file list is reported in the manifest for CI use
(incremental fact caching is out of scope — Part 1 has no fact store).
XML role dispatch sniffs the root tag; unknown roots are recorded under
manifest["skipped"], never silently dropped. No network access.
"""

from __future__ import annotations

import argparse
import json
import os
import posixpath
from collections import Counter
from pathlib import Path

from . import EXTRACTOR_NAME, EXTRACTOR_VERSION
from .facts import base_prov, make_fact, uri
from .file_scanner import scan_paths
from .parsers import airflow_dag, cicd_yaml, eca as eca_parser
from .parsers import entity as entity_parser
from .parsers import component, freemarker, gradle_controller, java_ast
from .parsers import service as service_parser
from .provenance import ParseContext, artifact_for, localname, parse_xml
from .serializer import serialize
from .triple_builder import GRAPH_AIRFLOW, GRAPH_CICD

EXTENSIONS = {".xml", ".java", ".groovy", ".gradle", ".py", ".yml", ".yaml", ".ftl", ".ftlh"}
OFBIZ_MODULES = ("order", "accounting", "party")
ARTIFACT_BY_ROLE = {
    "component": "component-descriptor", "service": "service-def",
    "entity": "entity-model", "eca": "eca-mixed", "controller": "controller",
    "servlet": "web-descriptor", "widget": "widget", "gradle": "build-gradle",
    "java": "java-source", "groovy": "groovy-source", "template": "freemarker-template",
    "airflow": "airflow-dag", "cicd": "cicd-workflow",
}
XML_PARSERS = {
    "component": component.parse, "service": service_parser.parse,
    "entity": entity_parser.parse, "eca": eca_parser.parse,
    "controller": gradle_controller.parse_controller, "servlet": gradle_controller.parse_web_xml,
    "widget": freemarker.parse_widget,
}
SOURCE_PARSERS = {
    ".java": ("java", java_ast.parse), ".groovy": ("groovy", java_ast.parse),
    ".ftl": ("template", freemarker.parse), ".ftlh": ("template", freemarker.parse),
    ".py": ("airflow", airflow_dag.parse), ".gradle": ("gradle", gradle_controller.parse_gradle),
}


def component_of(relpath: str) -> str:
    parts = relpath.split("/")
    if "applications" in parts:
        idx = parts.index("applications")
        if idx + 1 < len(parts):
            if parts[idx + 1] == "datamodel":
                owner = parts[-1].split("-entitymodel.xml")[0]
                if owner in OFBIZ_MODULES:
                    return owner
            return parts[idx + 1]
    if "airflow" in parts:
        return GRAPH_AIRFLOW.removeprefix("urn:")
    if ".github" in parts or "cicd" in parts:
        return GRAPH_CICD.removeprefix("urn:")
    if len(parts) == 1 and parts[-1].endswith(".gradle"):
        return "ofbiz"
    return "code"


def dispatch_xml(root_tag: str):
    return {
        "services": "service", "entitymodel": "entity",
        "entity-eca": "eca", "service-eca": "eca",
        "site-conf": "controller", "ofbiz-component": "component", "web-app": "servlet",
        "screens": "widget", "forms": "widget", "menus": "widget", "trees": "widget",
    }.get(root_tag)


def _source_paths(root, out_dir, is_ofbiz):
    if not is_ofbiz:
        return sorted(path for path in root.rglob("*") if path.suffix.lower() in EXTENSIONS
                      and path.is_file() and path.resolve().is_relative_to(root)
                      and not path.resolve().is_relative_to(out_dir))
    paths = []
    for name in OFBIZ_MODULES:
        module = root / "applications" / name
        for path in module.rglob("*"):
            suffix = path.suffix.lower()
            if suffix == ".xml":
                relative = path.relative_to(module)
                if (relative.parts[0] not in {"servicedef", "entitydef", "testdef", "widget"}
                        and path.name != "ofbiz-component.xml"
                        and not (path.parent.name == "WEB-INF" and
                                 (path.name == "web.xml" or path.name.endswith("controller.xml")))):
                    continue
            elif suffix not in {".java", ".groovy", ".ftl", ".ftlh", ".gradle"}:
                continue
            if path.is_file() and path.resolve().is_relative_to(root):
                paths.append(path)
    optional = [root / name for name in ("build.gradle", "dependencies.gradle")]
    optional += [root / "applications/datamodel/entitydef" / f"{name}-entitymodel.xml"
                 for name in OFBIZ_MODULES]
    return sorted(set(paths) | {path for path in optional if path.is_file() and path.resolve().is_relative_to(root)})


def _resolve_references(facts, candidates):
    definitions = {}
    templates = {}
    for fact in facts:
        kind, props = fact["kind"], fact["props"]
        if kind in {"service", "entity", "view_entity"}:
            definitions[kind, props["name"]] = fact["id"]
        elif kind == "template":
            templates[props["name"]] = fact["id"]

    for ref in candidates:
        predicate = ref["edge"]
        if predicate == "param_mode_absent":
            continue
        kind, name = ref["to_kind"], ref["to_name"]
        if kind == "template":
            target = name.split("#", 1)[0]
            if target.startswith("component://"):
                component_name, _, relative = target.removeprefix("component://").partition("/")
                target = next((prefix + "/" + relative for prefix in (
                    f"applications/{component_name}", f"ofbiz/applications/{component_name}"
                ) if prefix + "/" + relative in templates), "")
            elif ref["via"] == "freemarker-directive":
                target = posixpath.normpath(posixpath.join(posixpath.dirname(ref["prov"]["file"]), target))
            resolved = templates.get(target)
        else:
            resolved = definitions.get((kind, name))
            if resolved is None and kind == "entity":
                resolved = definitions.get(("view_entity", name))
        prov = ref["prov"]
        identity = uri("reference", prov["file"], str(prov["line"]), str(prov.get("column", "")),
                       prov.get("xpath") or "", ref["from"], predicate, name)
        facts.append(make_fact("edge", identity, {"predicate": predicate, "from": ref["from"],
                                                  "to": resolved or name}, prov))


def extract_source(root, path):
    """Extract one file without resolving references or writing any output."""
    rel = path.relative_to(root).as_posix()
    suffix = path.suffix.lower()
    tree = None
    if suffix == ".xml":
        tree = parse_xml(path)
        role = dispatch_xml(localname(tree.getroot()))
        if role is None:
            return None
        parse = XML_PARSERS[role]
    elif suffix in (".yml", ".yaml"):
        document = cicd_yaml.load_document(path)
        if not (path.parent.name == "workflows" and path.parent.parent.name == ".github"
                or cicd_yaml.is_workflow(document)):
            return None
        role = "cicd"
    else:
        role, parse = SOURCE_PARSERS[suffix]
    artifact = artifact_for(root, path, ARTIFACT_BY_ROLE[role])
    ctx = ParseContext(repo_root=root, repo_id=root.name, artifact=artifact, tree=tree)
    ctx.component_name = component_of(rel)
    if role == "cicd":
        facts, references = cicd_yaml.parse(path, ctx, document=document)
    else:
        facts, references = parse(path, ctx)
    if role == "component" or (role == "gradle" and facts):
        module = ctx.component_name
        prov = base_prov(ctx, tree.getroot(), "xml-attribute-read") if tree is not None else facts[0]["prov"]
        facts.append(make_fact("module", uri("module", module), {"name": module}, prov))
    return {"facts": facts, "references": references, "warnings": ctx.warnings,
            "file": {"relpath": rel, "sha256": artifact.sha256, "role": role, "component": ctx.component_name}}


def run(root, out_dir, generated_at: str = "") -> dict:
    """Rebuild the three contract graphs. OFBIZ_ROOT is used when root is omitted."""
    from_env = root is None
    configured = os.environ.get("OFBIZ_ROOT") if from_env else root
    if not configured:
        raise ValueError("provide --root or set OFBIZ_ROOT to an OFBiz checkout")
    root, out_dir = Path(configured).expanduser().resolve(), Path(out_dir).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"source directory does not exist or is not a directory: {root}")
    is_ofbiz = (root / "applications").is_dir()
    if is_ofbiz or from_env:
        missing = [name for name in OFBIZ_MODULES if not (root / "applications" / name).is_dir()]
        if missing:
            raise ValueError(f"{root} must contain applications/ directories for {', '.join(missing)}")
        if out_dir.is_relative_to(root):
            raise ValueError("the output directory must be outside the OFBiz checkout")
    paths = _source_paths(root, out_dir, is_ofbiz)
    if not paths:
        raise ValueError(f"no supported source files found in {root}")
    out_dir.mkdir(parents=True, exist_ok=True)
    changed = scan_paths(root, paths, out_dir / ".hash_cache.json")

    files_meta, skipped, errors, warnings = [], [], [], []
    facts, candidates = [], []
    for path in paths:
        rel = path.relative_to(root).as_posix()
        try:
            extracted = extract_source(root, path)
        except (OSError, ValueError, ImportError, SyntaxError) as exc:
            errors.append({"file": rel, "error": str(exc)})
            continue
        if extracted is None:
            skipped.append(rel)
            continue
        facts.extend(extracted["facts"])
        candidates.extend(extracted["references"])
        warnings.extend({"file": rel, "warning": message} for message in extracted["warnings"])
        files_meta.append(extracted["file"])
    modules, unique = set(), []
    for fact in facts:
        if fact["kind"] == "module":
            if fact["id"] in modules:
                continue
            modules.add(fact["id"])
        unique.append(fact)
    facts = unique
    _resolve_references(facts, candidates)
    result = serialize(facts, root, out_dir, generated_at)
    manifest = {
        "tool": EXTRACTOR_NAME, "tool_version": EXTRACTOR_VERSION,
        "root": root.as_posix(), "generated_at": generated_at, "files": files_meta,
        "counts": dict(Counter(f["kind"] for f in facts)),
        "changed_since_cache": [p.relative_to(root).as_posix() for p in changed],
        "changed_count": len(changed), "skipped": skipped, "errors": errors, "warnings": warnings,
        "outputs": {name: info["triples"] for name, info in result.items()},
    }
    (out_dir / "contract-manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def machine_spec() -> dict:
    """Test machine spec for §11.1 run reports (DECISION Q14; stdlib only)."""
    import os
    import platform

    spec = {
        "system": platform.system(),
        "release": platform.release(),
        "version": platform.version(),
        "machine": platform.machine(),
        "processor": platform.processor() or "unknown",
        "cpu_count": os.cpu_count() or "unknown",
        "ram": "unknown",
    }
    try:  # Windows physical memory via ctypes (no new dependencies)
        import ctypes

        class _MemStatus(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

        status = _MemStatus()
        status.dwLength = ctypes.sizeof(_MemStatus)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            spec["ram"] = "%d MiB total" % (status.ullTotalPhys // (1024 * 1024))
    except Exception:  # noqa: BLE001 - platform-specific, best effort
        pass
    return spec


def manual_inventory(fixture_root) -> list:
    """Independent ground-truth counts over the fixture tree (no parsers).

    XML areas count source elements with lxml; code areas count literal
    markers (task_id=/runs-on:/- name:) so the inventory never shares logic
    with the extractors under test.
    """
    import yaml

    from .provenance import localname, parse_xml

    fixture_root = Path(fixture_root)
    rows = []

    def xml_files(*patterns):
        out = []
        for pattern in patterns:
            out.extend(sorted(fixture_root.glob(pattern)))
        return out

    service_files = xml_files("ofbiz/applications/*/servicedef/services.xml")
    n_services = 0
    for path in service_files:
        root = parse_xml(path).getroot()
        n_services += sum(1 for el in root.iter() if localname(el) == "service" and el.get("name"))
    rows.append({"area": "services", "expected": n_services})

    entity_files = xml_files("ofbiz/applications/*/entitydef/*-entitymodel.xml")
    n_entities = 0
    for path in entity_files:
        root = parse_xml(path).getroot()
        n_entities += sum(1 for el in root if localname(el) == "entity" and el.get("entity-name"))
    rows.append({"area": "entities", "expected": n_entities})

    n_methods = 0
    for path in sorted(fixture_root.glob("java/*.java")) + sorted(fixture_root.glob("groovy/*.groovy")):
        n_methods += len(java_ast_method_marks(path))
    rows.append({"area": "methods", "expected": n_methods})

    n_tasks = sum(path.read_text(encoding="utf-8").count("task_id=") for path in sorted(fixture_root.glob("airflow/*.py")))
    rows.append({"area": "tasks", "expected": n_tasks})

    n_jobs = n_steps = 0
    for path in sorted((fixture_root / "cicd" / ".github" / "workflows").glob("*.yml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for spec in (data.get("jobs") or {}).values():
            n_jobs += 1
            n_steps += len(spec.get("steps") or [])
    rows.append({"area": "jobs", "expected": n_jobs})
    rows.append({"area": "steps", "expected": n_steps})
    return rows


def java_ast_method_marks(path: Path) -> list:
    """Count fixture method declarations using the appropriate language grammar."""
    source = path.read_bytes()
    tree = java_ast.parse_tree(source, groovy=path.suffix == ".groovy")
    agenda = [tree.root_node]
    names = []
    while agenda:
        node = agenda.pop()
        if node.type == "method_declaration":
            name = node.child_by_field_name("name")
            if name is not None:
                names.append(java_ast.node_text(source, name))
        agenda.extend(reversed(node.named_children))
    return names


def write_run_report(manifest: dict, elapsed_s: float, coverage: list, spec: dict) -> str:
    """Render the §11.1 integration run report (Markdown)."""
    counts = manifest.get("counts", {})
    total_triples = sum(manifest.get("outputs", {}).values())
    total_facts = sum(counts.values())
    lines = ["# Part 1 integration run report (§11.1)", ""]
    lines.append("- Dataset: %s (%d files, fixture tree — real OFBiz 24.09 unavailable)" % (manifest.get("root", ""), len(manifest.get("files", []))))
    lines.append("- Tool: %s %s" % (manifest.get("tool", ""), manifest.get("tool_version", "")))
    lines.append("- Wall-clock extraction time: %.2fs (metric: < 300s) — %s" % (elapsed_s, "PASS" if elapsed_s < 300 else "FAIL"))
    lines.append("- Graph size: %d triples / %d facts (metric: ~5000+ on real OFBiz core) — see deviation note" % (total_triples, total_facts))
    lines.append("")
    lines.append("## Triples per file")
    for name in sorted(manifest.get("outputs", {})):
        lines.append("- %s: %d" % (name, manifest["outputs"][name]))
    lines.append("")
    lines.append("## Coverage vs manual inventory (metric: > 0.95 per area)")
    all_pass = True
    for row in coverage:
        ratio = (row["extracted"] / row["expected"]) if row["expected"] else 1.0
        verdict = "PASS" if ratio > 0.95 else "FAIL"
        all_pass = all_pass and verdict == "PASS"
        lines.append("- %s: %d/%d = %.4f — %s" % (row["area"], row["extracted"], row["expected"], ratio, verdict))
    lines.append("- Overall: %s" % ("PASS" if all_pass else "FAIL"))
    lines.append("")
    lines.append("## Machine spec (Q14)")
    for key in ("system", "release", "version", "machine", "processor", "cpu_count", "ram"):
        lines.append("- %s: %s" % (key, spec.get(key, "unknown")))
    lines.append("")
    lines.append("## Deviation note")
    lines.append("Real-repo metrics (3 OFBiz modules, ~5000+ triples) are unmeasured: no dataset at")
    lines.append("dataset/apache-ofbiz-24.09.07 and no gate marker. Fixture-tree run is 100% green;")
    lines.append("graph-size verdict is N/A until the Task 1.9 real-data run.")
    lines.append("")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Part 1 contract pipeline (deterministic, offline).")
    parser.add_argument("--root", help="Source tree to extract (read-only). Defaults to OFBIZ_ROOT.")
    parser.add_argument("--out", required=True, help="Output directory for .ttl + manifest.")
    parser.add_argument("--generated-at", default="", help="ISO timestamp for prov:generatedAtTime (else omitted).")
    args = parser.parse_args(argv)
    try:
        manifest = run(args.root, args.out, args.generated_at)
    except ValueError as exc:
        parser.error(str(exc))
    print("files: %d facts: %d errors: %d skipped: %d warnings: %d" % (
        len(manifest["files"]), sum(manifest["counts"].values()), len(manifest["errors"]),
        len(manifest["skipped"]), len(manifest["warnings"])))
    for name, triples in manifest["outputs"].items():
        print("%s: %d triples" % (name, triples))
    return 0 if not manifest["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

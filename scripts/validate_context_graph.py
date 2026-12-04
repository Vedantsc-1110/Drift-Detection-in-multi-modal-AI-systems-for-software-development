"""Validate canonical source partitions and optionally migrate legacy OFBiz evidence."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from contextgraph.bridges import BRIDGES_GRAPH
from contextgraph.contract_store import GRAPH_FILES
from contextgraph.contract_validate import format_console, validate_disk_file, validate_partitions
from contextgraph.normalization import add_bridges, migrate_ofbiz, read_partitions


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, help="Directory of canonical Turtle source partitions.")
    parser.add_argument("--shacl-file", type=Path, help="Run SHACL on one Turtle file using disk-backed RDF.")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--legacy-facts", type=Path)
    parser.add_argument("--legacy-manifest", type=Path)
    parser.add_argument("--repo-root", type=Path)
    parser.add_argument("--normalized-dir", type=Path, help="Write canonical migration or bridge outputs here.")
    parser.add_argument("--bridges", action="store_true", help="Generate verified bridges and inspectable candidates.")
    parser.add_argument("--reviewed-bridges", type=Path, help="Import reviewed, source-located mappings.")
    parser.add_argument("--pyshacl", action="store_true", help="Also run the portable SHACL shapes on the union.")
    args = parser.parse_args(argv)
    if args.shacl_file:
        if any((args.data, args.legacy_facts, args.legacy_manifest, args.repo_root,
                args.normalized_dir, args.bridges, args.reviewed_bridges)):
            parser.error("--shacl-file is a standalone single-partition SHACL check")
        try:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            report = validate_disk_file(args.shacl_file, Path(__file__).resolve().parents[1] /
                                        "ontology/contract-shapes.ttl", scratch=args.report.parent)
            report["input_file"] = str(args.shacl_file)
            args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        except (OSError, ValueError, SyntaxError) as exc:
            parser.exit(2, f"{exc}\n")
        print(format_console(report), end="")
        return int(not report["conforms"])
    if bool(args.legacy_facts) != bool(args.legacy_manifest):
        parser.error("provide both --legacy-facts and --legacy-manifest")
    if args.normalized_dir and args.data and args.normalized_dir.resolve() == args.data.resolve():
        parser.error("normalized output requires a different directory from --data")
    try:
        partitions = read_partitions(args.data) if args.data else {}
        if args.legacy_facts:
            if "urn:ofbiz_structural" in partitions:
                raise ValueError("legacy migration would overlap an existing structural partition")
            partitions["urn:ofbiz_structural"] = migrate_ofbiz(
                args.legacy_facts, args.legacy_manifest, repo_root=args.repo_root)
        if not partitions:
            raise ValueError("no canonical RDF partitions or legacy ledger were supplied")
        if args.bridges or args.reviewed_bridges:
            partitions = add_bridges(partitions, args.reviewed_bridges)
        report = validate_partitions(partitions, pyshacl_check=args.pyshacl)
    except (OSError, ValueError, SyntaxError) as exc:
        parser.exit(2, f"{exc}\n")
    report["input_directory"] = str(args.data) if args.data else None
    report["legacy_ledger"] = str(args.legacy_facts) if args.legacy_facts else None
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.normalized_dir:
        args.normalized_dir.mkdir(parents=True, exist_ok=True)
        for uri, name in (GRAPH_FILES | {BRIDGES_GRAPH: "bridges.ttl"}).items():
            if uri in partitions:
                partitions[uri].serialize(args.normalized_dir / name, format="turtle")
    print(f"{report['total_assertions']} assertions, {report['invalid_assertions']} invalid, "
          f"{report['missing_provenance']} without valid provenance, {report['shacl_violations']} violations")
    return int(not report["conforms"])


if __name__ == "__main__":
    raise SystemExit(main())

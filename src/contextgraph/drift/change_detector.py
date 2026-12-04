"""Change event detection from git history (§7.3 Step 1, PART4 Task 4.2).

Given a repo path, reports the newest commit (SHA, message) plus the changed
file paths classified for extractor routing (source / document / workflow /
other). Committed history only — deterministic. No network access.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import unquote, urlsplit
from urllib.request import url2pathname

from ..parsers.js_modules import EXTENSIONS as JS_EXTENSIONS

SOURCE_SUFFIXES = {".xml", ".java", ".groovy", ".gradle", ".py", ".properties", *JS_EXTENSIONS}
DOCUMENT_SUFFIXES = {".md", ".docx", ".pdf", ".txt", ".rst"}
WORKFLOW_SUFFIXES = {".yml", ".yaml"}


def classify(path: str) -> str:
    """Route a repo-relative path to its extractor family."""
    suffix = Path(path).suffix.lower()
    if suffix in WORKFLOW_SUFFIXES:
        return "workflow"
    if suffix in DOCUMENT_SUFFIXES:
        return "document"
    if suffix in SOURCE_SUFFIXES:
        return "source"
    return "other"


def _repo(repo_path):
    import git

    return git.Repo(repo_path)


def detect_changes(repo_path, since_sha: str | None = None, *, commit="HEAD") -> dict:
    """Report a committed tree delta with Git's NUL-delimited rename records."""
    from git.exc import BadName, BadObject, GitCommandError

    repo = _repo(repo_path)
    try:
        head = repo.commit(commit)
        if since_sha is None:
            # Git omits unavailable parents at the boundary of a shallow clone.
            lineage = repo.git.rev_list("--parents", "-n", "1", head.hexsha).split()
            base = repo.commit(lineage[1]) if len(lineage) > 1 else None
        else:
            base = repo.commit(since_sha)
        repo.git.cat_file("-e", head.hexsha + "^{commit}")
        if base is not None:
            repo.git.cat_file("-e", base.hexsha + "^{commit}")
    except (BadName, BadObject, GitCommandError, ValueError, TypeError) as exc:
        raise ValueError("unknown Git revision or empty repository") from exc
    if base is None:
        raw = repo.git.diff_tree("--root", "--no-commit-id", "-r", "--name-status", "-z",
                                 "--find-renames", head.hexsha)
    else:
        raw = repo.git.diff("--name-status", "-z", "--find-renames", base.hexsha, head.hexsha)
    parts = iter(raw.rstrip("\x00").split("\x00")) if raw else iter(())
    changed = []
    for status in parts:
        path = next(parts)
        row = {"path": path, "change_type": status[0], "category": classify(path)}
        if status.startswith(("R", "C")):
            row["old_path"] = path
            row["path"] = next(parts)
            row["category"] = classify(row["path"])
        changed.append(row)
    return {"commit_sha": head.hexsha, "parent_sha": base.hexsha if base else None,
            "message": head.message.strip(), "committed_at": head.committed_datetime.isoformat(),
            "changed": sorted(changed, key=lambda row: row["path"])}


def map_changed_modules(event, graph, repo_path):
    """Map Git paths to explicit ground-truth source facts with exact path matches."""
    from rdflib import URIRef
    from rdflib.namespace import RDF
    from ..assertions import CTX

    root = Path(repo_path).resolve()
    files = {row[key] for row in event["changed"] for key in ("path", "old_path") if key in row}
    matched = []
    for subject, _, kind in graph.triples((None, RDF.type, None)):
        if kind not in {CTX.CodeModule, CTX.Module, CTX.BuildModule, CTX.Service, CTX.JavaClass, CTX.JavaMethod}:
            continue
        for reference in graph.objects(subject, CTX.definedIn):
            if not isinstance(reference, URIRef):
                continue
            parsed = urlsplit(str(reference))
            if parsed.scheme != "file" or parsed.netloc:
                continue
            value = unquote(parsed.path)
            path = Path(url2pathname(parsed.path))
            filename = path.relative_to(root).as_posix() if path.is_relative_to(root) else value.lstrip("/")
            if filename in files:
                matched.append({"module": str(subject), "path": filename, "source": str(reference)})
    return sorted(matched, key=lambda item: (item["path"], item["module"]))

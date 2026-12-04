"""Import public GitHub repositories into isolated Command Center workspaces."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from functools import partial
import json
import logging
import os
from pathlib import Path
import re
import subprocess
from threading import RLock
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import HTTPException, Request
from git.exc import GitError
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.responses import PlainTextResponse

from .contract_store import ContractStore
from .assertions import CTX
from .drift.orchestration import CandidateRejected, Orchestrator
from .drift.registry import ContextRegistry, identifier, iri
from .monitoring import require_local_origin
from .serializer import publish_file

LOG = logging.getLogger(__name__)
IDENTIFIER = re.compile(r"[0-9a-f]{32}")
REPO_PATH = re.compile(r"/([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9_.-]{1,100})/?")
PENDING = {"queued", "fetching", "extracting"}
MIB = 1024 * 1024


@dataclass(frozen=True)
class ImportLimits:
    max_files: int = 5000
    max_total_mib: int = 120
    max_file_mib: int = 8

    def __post_init__(self):
        if min(self.max_files, self.max_total_mib, self.max_file_mib) < 1:
            raise ValueError("GitHub import limits must be positive integers.")


DEFAULT_IMPORT_LIMITS = ImportLimits()


class ImportRequest(BaseModel):
    url: str = Field(min_length=1, max_length=300)


class TrackedAgent(BaseModel):
    agent_id: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=120)
    role: str = Field(min_length=1, max_length=120)
    dependency: str = Field(min_length=1, max_length=2048)
    baseline: str = Field(min_length=1, max_length=80)


def github_repository(value):
    try:
        url = urlsplit(value.strip())
    except ValueError as exc:
        raise ValueError("Enter a public GitHub URL such as https://github.com/owner/repository.") from exc
    match = REPO_PATH.fullmatch(url.path)
    if url.scheme != "https" or url.netloc.lower() != "github.com" or url.query or url.fragment or not match:
        raise ValueError("Enter a public GitHub URL such as https://github.com/owner/repository.")
    owner, name = match.groups()
    if name.lower().endswith(".git"):
        name = name[:-4]
    if not name or name in {".", ".."}:
        raise ValueError("Enter the repository name after the GitHub owner.")
    return f"https://github.com/{owner}/{name}", f"{owner}/{name}"


def _git(*args, cwd=None):
    # Use built-in HTTPS, a fresh Git template, and no user Git credentials or filters.
    git_env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    git_env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0",
                   GCM_INTERACTIVE="never", GIT_LFS_SKIP_SMUDGE="1")
    git = ["git", "-c", "protocol.allow=never", "-c", "protocol.https.allow=always",
           "-c", "http.followRedirects=false", "-c", "credential.helper=", "-c", "core.symlinks=false"]

    try:
        return subprocess.run([*git, *args], cwd=cwd, env=git_env, timeout=120, check=True,
                              stdin=subprocess.DEVNULL, capture_output=True).stdout
    except FileNotFoundError as exc:
        raise ValueError("Git is required on the server to import repositories.") from exc
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Git exceeded the import timeout. Try a smaller repository.") from exc
    except subprocess.CalledProcessError as exc:
        if args[0] in {"clone", "fetch"}:
            raise ValueError("Git could not fetch the repository. Check the URL and public access.") from exc
        raise ValueError("Git could not read or check out the fetched default branch.") from exc


def _check_inventory(destination, revision, limits):
    inventory = _git("ls-tree", "-r", "-l", "-z", revision, cwd=destination)
    sizes = []
    count = 0
    for entry in inventory.split(b"\0"):
        if not entry:
            continue
        count += 1
        mode, kind, _, size = entry.split(b"\t", 1)[0].split()
        if kind == b"blob" and mode in {b"100644", b"100755"}:
            sizes.append(int(size))
    total_bytes, largest_file = sum(sizes), max(sizes, default=0)
    exceeded = []
    if count > limits.max_files:
        exceeded.append(f"{count:,} entries exceeds {limits.max_files:,}")
    if total_bytes > limits.max_total_mib * MIB:
        exceeded.append(f"{total_bytes / MIB:,.2f} MiB total exceeds {limits.max_total_mib:,} MiB")
    if largest_file > limits.max_file_mib * MIB:
        exceeded.append(f"largest file is {largest_file / MIB:,.2f} MiB, over {limits.max_file_mib:,} MiB")
    if exceeded:
        raise ValueError("Repository exceeds the configured import limits. " + ". ".join(exceeded) + ".")
    return len(sizes)


def _fetch(url, destination, *, limits=DEFAULT_IMPORT_LIMITS):
    _git("clone", "--template=", "--depth", "1", "--single-branch", "--no-tags", "--no-recurse-submodules",
         "--no-checkout", "--", url + ".git", str(destination))
    files = _check_inventory(destination, "HEAD", limits)
    _git("checkout", "--detach", "HEAD", cwd=destination)
    return files


def _fetch_update(url, destination):
    _git("fetch", "--depth=33", "--no-tags", "--no-recurse-submodules", "--", url + ".git", "HEAD",
         cwd=destination)


class ProjectImports:
    def __init__(self, directory, create_app, *, fetch=None, fetch_update=None, query_timeout=5.0,
                 limits=DEFAULT_IMPORT_LIMITS):
        self.directory = Path(directory).resolve()
        self.create_app = create_app
        self.limits = limits
        self.fetch = fetch or partial(_fetch, limits=limits)
        self.fetch_update = fetch_update or _fetch_update
        self.query_timeout = query_timeout
        self.lock = RLock()
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="github-import")
        self.active = {}
        self.workspaces = {}

    def _read(self, key):
        if not IDENTIFIER.fullmatch(key):
            return None
        try:
            return json.loads((self.directory / key / "import.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None

    def _write(self, job, status, **fields):
        job = {**job, **fields, "status": status, "updated_at": datetime.now(timezone.utc).isoformat()}
        target = self.directory / job["id"] / "import.json"
        staged = target.with_suffix(".tmp")
        with self.lock:
            staged.write_text(json.dumps(job), encoding="utf-8")
            publish_file(staged, target)
        return job

    def status(self, key):
        with self.lock:
            job = self._read(key)
            if job and job["status"] in PENDING and key not in self.active:
                return {**job, "status": "failed", "error": "The server stopped during import. Submit the link again."}
            return job

    def history(self):
        jobs = [self.status(path.parent.name) for path in self.directory.glob("*/import.json")]
        return sorted((job for job in jobs if job), key=lambda job: job["created_at"], reverse=True)[:20]

    def start(self, url, name):
        with self.lock:
            for key, existing in self.active.items():
                if existing.casefold() == url.casefold():
                    return self._read(key)
            if len(self.active) >= 3:
                raise HTTPException(429, "The import queue is full. Wait for an existing import to finish.")
            key = uuid4().hex
            (self.directory / key).mkdir(parents=True)
            job = self._write({"id": key, "repo": name, "url": url,
                               "created_at": datetime.now(timezone.utc).isoformat()}, "queued")
            self.active[key] = url
            self.worker.submit(self._run, job)
            return job

    def _run(self, job):
        key = job["id"]
        folder = self.directory / key
        try:
            job = self._write(job, "fetching")
            files = self.fetch(job["url"], folder / "source")
            job = self._write(job, "extracting", files=files)
            store = ContractStore(folder / "quads")
            try:
                registry = ContextRegistry(store)
                registry.register_project("imported", job["repo"])
                engine = Orchestrator(registry, folder / "source", folder / "state", include_file_inventory=True)
                result = engine.run(trigger="github-import")
                processed = len(result["extraction"]["processed"])
                if not processed:
                    raise ValueError("The default branch has no regular files to index.")
            finally:
                store.close()
            self._write(job, "ready", files=files, sources_processed=processed,
                        commit=result["commit_sha"], version=result["version_id"],
                        workspace=f"/projects/{key}/command-center")
        except (CandidateRejected, ValueError) as exc:
            self._write(job, "failed", error=str(exc)[:400])
        except Exception:
            LOG.exception("GitHub import %s failed", key)
            self._write(job, "failed", error="Graph generation failed. See the local server log for details.")
        finally:
            with self.lock:
                self.active.pop(key, None)

    def open(self, key):
        with self.lock:
            if key in self.workspaces:
                return self.workspaces[key][1]
            job = self.status(key)
            if not job or job["status"] != "ready":
                return None
            folder = self.directory / key
            store = ContractStore(folder / "quads")
            try:
                registry = ContextRegistry(store)
                app = self.create_app(store, context_registry=registry,
                                      source_root=folder / "source",
                                      data_info={"mode": "github", "source": job["repo"]},
                                      query_timeout=self.query_timeout)
                self._attach_tracking(app, job, registry, folder)
            except Exception:
                store.close()
                raise
            self.workspaces[key] = (store, app)
            return app

    def _attach_tracking(self, app, job, registry, folder):
        @app.post("/workbench/tracked-agents", status_code=201)
        def track_agent(body: TrackedAgent, request: Request):
            require_local_origin(request)
            with registry._lock:
                try:
                    key = identifier(body.agent_id)
                    version = registry.latest()
                    if version["version"] != body.baseline:
                        raise HTTPException(409, "The graph version changed. Refresh and choose the dependency again.")
                    if key in registry.agents():
                        raise HTTPException(409, "This agent ID is already registered in this project.")
                    dependency = iri(body.dependency.strip())
                    if not registry.store.graph(version["version_graph"], subject=dependency):
                        raise ValueError("Choose an entity URI from this project's current knowledge graph.")
                    registry.register_agent(key, body.name, body.role, project=CTX["Project/imported"],
                                            task=CTX["Task/imported/" + key], entities=[dependency])
                    checkpoint = registry.checkpoint(key, complete=False)
                except ValueError as exc:
                    raise HTTPException(400, str(exc)) from exc
                return {"agent_id": key, "checkpoint": checkpoint}

        @app.post("/workbench/check-project-updates")
        def check_updates(request: Request):
            require_local_origin(request)
            with registry._lock:
                try:
                    engine = Orchestrator(registry, folder / "source", folder / "state", include_file_inventory=True)
                    if engine.repo.is_dirty(untracked_files=True):
                        raise ValueError("The import's working copy has local changes. Save them before checking for updates.")
                    url, _ = github_repository(job["url"])
                    self.fetch_update(url, engine.root)
                    target = engine.repo.commit("FETCH_HEAD")
                    previous = engine.journal.head()
                    chain = engine.repo.git.rev_list("--first-parent", target.hexsha).splitlines()
                    if previous is None or previous["commit_sha"] not in chain:
                        raise ValueError("The latest commit is outside this workspace's fetched history. Import it as a new workspace.")
                    for commit in chain[:chain.index(previous["commit_sha"])]:
                        _check_inventory(engine.root, commit, self.limits)
                    outcome = engine.run(target.hexsha, trigger="github-update")
                    if engine.repo.head.commit != target:
                        _git("checkout", "--detach", "--no-overwrite-ignore", target.hexsha, cwd=engine.root)
                except (ValueError, GitError) as exc:
                    raise HTTPException(409, str(exc)) from exc
                return {"duplicate": bool(outcome.get("duplicate")), "version": registry.latest()["version"]}

    async def workspace(self, scope, receive, send):
        app = await run_in_threadpool(self.open, scope["path_params"]["workspace_id"])
        if app is None:
            await PlainTextResponse("This import has no ready workspace.", status_code=404)(scope, receive, send)
            return
        await app(scope, receive, send)

    def close(self):
        self.worker.shutdown(wait=True)
        for store, _ in self.workspaces.values():
            store.close()


def attach_imports(app, manager):
    @app.post("/workbench/imports", status_code=202, include_in_schema=False)
    def import_project(body: ImportRequest, request: Request):
        require_local_origin(request)
        try:
            url, name = github_repository(body.url)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return manager.start(url, name)

    @app.get("/workbench/imports", include_in_schema=False)
    def imports():
        return {"imports": manager.history(), "limits": asdict(manager.limits)}

    @app.get("/workbench/imports/{key}", include_in_schema=False)
    def import_status(key: str):
        job = manager.status(key)
        if job is None:
            raise HTTPException(404, "Import not found.")
        return job

    app.mount("/projects/{workspace_id}", manager.workspace)

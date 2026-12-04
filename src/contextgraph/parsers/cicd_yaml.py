"""Static GitHub Actions extraction from YAML nodes with source marks."""

from __future__ import annotations

import re
import shlex

import yaml

from ..facts import base_prov, make_fact, uri

METHOD = "yaml-read"
GRAPH = "urn:cicd"

_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_EXPRESSION = re.compile(r"\$\{\{(.*?)\}\}", re.DOTALL)
_CONTEXT_REF = re.compile(r"""\b(secrets|env)(?:\.([A-Za-z_]\w*)|\[\s*['"]([A-Za-z_]\w*)['"]\s*\])""")
_SHELL_REF = re.compile(r"\$(?:env:([A-Za-z_]\w*)|([A-Za-z_]\w*)|\{([A-Za-z_]\w*)(?=[}:?+%-]))", re.IGNORECASE)
_WINDOWS_REF = re.compile(r"%([A-Za-z_]\w*)%")
_ACTION = re.compile(r"(?:\./[\w./-]+|[\w./-]+@[\w./-]+|docker://[\w./:-]+(?:@sha256:[a-fA-F0-9]{64})?)")
# A command summary preserves common executables and safe option spellings.
# Arbitrary executable spellings, arguments and assignments are free text.
_COMMANDS = frozenset("bash bun cargo cd curl docker echo git go gradle make node npm npx pip pip3 pnpm pwsh "
                      "pytest python python3 ruby ruff sh trivy uv yarn".split())
_OPTIONS = frozenset("-m -q -v -x -e -c --check --quiet --verbose --version --help --no-cache "
                     "--no-input --no-deps --locked --frozen-lockfile".split())
_LOCAL_SCRIPT = re.compile(r"\./[A-Za-z0-9_./-]+\.(?:sh|py|ps1|js)")
_CONTROL = frozenset(("&&", "||", "|", ";", "&", "(", ")", ">", ">>", "<", "<<"))
_SAFE_SUBCOMMANDS = frozenset("build check ci clone compose fetch install lint login push run test verify".split())


def load_document(path, *, source=None):
    """Compose YAML without constructing values or leaking source from errors."""
    try:
        text = path.read_text(encoding="utf-8") if source is None else source.decode("utf-8")
        return yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" at line {mark.line + 1}, column {mark.column + 1}" if mark is not None else ""
        raise ValueError(f"malformed workflow YAML{where}") from None


def _scalar(node):
    if isinstance(node, yaml.ScalarNode) and node.tag != "tag:yaml.org,2002:null":
        return node.value
    return ""


def _mapping(node):
    return {_scalar(key): value for key, value in node.value if _scalar(key)} if isinstance(node, yaml.MappingNode) else {}


def is_workflow(document):
    return "jobs" in _mapping(document)


def _sequence(node):
    return node.value if isinstance(node, yaml.SequenceNode) else []


def _items(node):
    return _sequence(node) if isinstance(node, yaml.SequenceNode) else [node] if _scalar(node) else []


def _display(value):
    return "<reference>" if "${{" in value else value


def _names(node):
    return [_display(value) for item in _items(node) if (value := _scalar(item))]


def _bool_or_int(node):
    value = _scalar(node).lower()
    if value in {"true", "false"}:
        return value == "true"
    if re.fullmatch(r"[0-9]{1,9}", value):
        return int(value)
    return None


def _reference_names(*nodes):
    secrets, environment = set(), set()
    stack = list(nodes)
    visited = set()
    while stack:
        node = stack.pop()
        if id(node) in visited:
            continue
        visited.add(id(node))
        if isinstance(node, yaml.MappingNode):
            stack.extend(value for _, value in node.value)
        elif isinstance(node, yaml.SequenceNode):
            stack.extend(node.value)
        else:
            for expression in _EXPRESSION.findall(_scalar(node)):
                for context, dotted, indexed in _CONTEXT_REF.findall(expression):
                    (secrets if context == "secrets" else environment).add(dotted or indexed)
    return secrets, environment


def _scope_references(spec, *, exclude=()):
    secrets, environment = _reference_names(*(value for key, value in spec.items() if key not in exclude))
    for context, dotted, indexed in _CONTEXT_REF.findall(_scalar(spec.get("if"))):
        (secrets if context == "secrets" else environment).add(dotted or indexed)
    return sorted(secrets), sorted(environment)


def _environment(spec):
    return sorted(name for name in _mapping(spec.get("env")) if _NAME.fullmatch(name))


def _run_summary(text):
    """Keep shell structure and references while dropping arbitrary literals."""
    if not text:
        return "", set()
    shell = _EXPRESSION.sub("__actions_reference__", text)
    variables = {next(group for group in match.groups() if group) for match in _SHELL_REF.finditer(shell)}
    variables.update(_WINDOWS_REF.findall(shell))
    lines = []
    for line in shell.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            lexer = shlex.shlex(line, posix=True, punctuation_chars="|&;()<>")
            lexer.whitespace_split = True
            words = list(lexer)
        except ValueError:
            lines.append("<redacted>")
            continue
        safe = []
        command_position = True
        for word in words:
            if word in _CONTROL:
                safe.append(word)
                command_position = word in {"&&", "||", "|", ";", "&", "("}
                continue
            if command_position and (word in _COMMANDS or _LOCAL_SCRIPT.fullmatch(word)):
                safe.append(word)
            elif command_position and re.match(r"^[A-Za-z_]\w*=", word):
                safe.append(word.split("=", 1)[0] + "=<redacted>")
                continue
            elif not command_position and (word in _OPTIONS or word in _SAFE_SUBCOMMANDS):
                safe.append(word)
            elif _SHELL_REF.fullmatch(word) or _WINDOWS_REF.fullmatch(word):
                safe.append(word)
            elif word == "__actions_reference__":
                safe.append("<reference>")
            else:
                safe.append("<redacted>")
            command_position = False
        if safe:
            lines.append(" ".join(safe))
    return "\n".join(lines), variables


def _permissions(node):
    valid = {"read", "write", "none"}
    if _scalar(node) in {"read-all", "write-all"}:
        return _scalar(node)
    known = {"actions", "attestations", "checks", "contents", "deployments", "discussions", "id-token",
             "issues", "models", "packages", "pages", "pull-requests", "security-events", "statuses"}
    return {name: _scalar(value) for name, value in _mapping(node).items()
            if name in known and _scalar(value) in valid}


def _configuration(spec):
    """Export a typed allowlist. Values in env, secrets and with stay private."""
    config = {}
    for key in ("continue-on-error", "timeout-minutes"):
        if (value := _bool_or_int(spec.get(key))) is not None:
            config[key] = value
    if "permissions" in spec:
        config["permissions"] = _permissions(spec["permissions"])
    defaults = _mapping(_mapping(spec.get("defaults")).get("run"))
    if (shell := _scalar(defaults.get("shell"))) in {"bash", "sh", "pwsh", "powershell", "cmd", "python"}:
        config["defaults"] = {"run": {"shell": shell}}
    concurrency = _mapping(spec.get("concurrency"))
    if "concurrency" in spec:
        config["concurrency"] = {"group-configured": bool(concurrency.get("group") or _scalar(spec["concurrency"]))}
        value = _bool_or_int(concurrency.get("cancel-in-progress"))
        if isinstance(value, bool):
            config["concurrency"]["cancel-in-progress"] = value
    strategy = _mapping(spec.get("strategy"))
    if strategy:
        settings = {key: value for key in ("fail-fast", "max-parallel")
                    if (value := _bool_or_int(strategy.get(key))) is not None}
        matrix = _mapping(strategy.get("matrix"))
        if "matrix" in strategy:
            settings["matrix-dimensions"] = sorted(key for key in matrix if key not in {"include", "exclude"})
        config["strategy"] = settings
    if "runs-on" in spec:
        group = _mapping(spec["runs-on"])
        config["runs-on"] = (_names(spec["runs-on"]) if not group else
                             {key: _names(group[key]) for key in ("group", "labels") if key in group})
    environment = spec.get("environment")
    name = _scalar(_mapping(environment).get("name")) or _scalar(environment)
    if name:
        config["environment"] = _display(name)
    for key in ("with", "outputs", "secrets", "services"):
        if key in spec:
            config[f"{key}-names"] = sorted(_mapping(spec[key]))
    if _scalar(spec.get("secrets")) == "inherit":
        config["secrets-inherited"] = True
    for key in ("if", "container", "shell", "working-directory", "run-name"):
        if key in spec:
            config[f"{key}-configured"] = True
    return config


def _triggers(node):
    """Yield supported triggers with sanitized details and actual YAML marks."""
    if not isinstance(node, yaml.MappingNode):
        for value in _items(node):
            if event := _scalar(value):
                yield {"event": event, "detail": ""}, value
        return
    for key, settings in node.value:
        event = _scalar(key)
        if not event:
            continue
        if event == "schedule":
            schedules = [(item, _scalar(_mapping(item).get("cron"))) for item in _sequence(settings)]
            valid = [(item, cron) for item, cron in schedules
                     if len(cron.split()) == 5
                     and re.fullmatch(r"(?:[0-9*?,/#LW -]|JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC|SUN|MON|TUE|WED|THU|FRI|SAT)+",
                                      cron.upper())]
            if valid:
                for item, cron in valid:
                    yield {"event": event, "detail": f"cron={cron}"}, item
                continue
        spec = _mapping(settings)
        details = {}
        for field in ("branches", "branches-ignore", "tags", "tags-ignore", "paths", "paths-ignore", "types", "workflows"):
            if field in spec:
                details[field] = _names(spec[field])
        for field in ("inputs", "secrets", "outputs"):
            if field in spec:
                details[f"{field}-names"] = sorted(_mapping(spec[field]))
        if details:
            yield {"event": event, "detail": "", "configuration": details}, key
        else:
            yield {"event": event, "detail": ""}, key


_UNREAD = object()


def parse(path, ctx, *, document=_UNREAD):
    """Parse a workflow and return sanitized facts with line and column markers."""
    document = load_document(path) if document is _UNREAD else document
    if document is None or document.tag == "tag:yaml.org,2002:null":
        return [], []
    if not isinstance(document, yaml.MappingNode):
        raise ValueError("workflow YAML root must be a mapping")
    root = _mapping(document)
    if not root:
        return [], []
    source = ctx.artifact.relpath
    name = _display(_scalar(root.get("name"))) or path.stem
    workflow_id = uri("workflow", source)
    facts = []

    def emit(kind, fact_id, node, **props):
        prov = base_prov(ctx, method=METHOD)
        prov.update(line=node.start_mark.line + 1, column=node.start_mark.column + 1)
        facts.append(make_fact(kind, fact_id, {**props, "graph": GRAPH}, prov))

    def edge(source_id, predicate, target, node, via):
        fact_id = uri("edge", predicate, source_id, target, str(node.start_mark.index))
        emit("edge", fact_id, node, predicate=predicate, **{"from": source_id, "to": target}, via=via)

    triggers = list(_triggers(root.get("on")))
    workflow_refs = _scope_references(root, exclude={"jobs"})
    emit("cicd_workflow", workflow_id, root.get("name", document),
         name=name, triggers=[trigger for trigger, _ in triggers], configuration=_configuration(root),
         env_names=_environment(root), secrets=workflow_refs[0], env_refs=workflow_refs[1])
    for trigger, marker in triggers:
        edge(workflow_id, "triggeredBy", trigger["event"], marker, "workflow-trigger")

    for job_id, job_node in _mapping(root.get("jobs")).items():
        job = _mapping(job_node)
        owner = uri("job", source, job_id)
        needs = _items(job.get("needs"))
        runs_on = _display(_scalar(job.get("runs-on"))) or _names(job.get("runs-on"))
        refs = _scope_references(job, exclude={"steps"})
        uses = _scalar(job.get("uses"))
        emit("cicd_job", owner, job_node, workflow=name, job_id=job_id, name=_display(_scalar(job.get("name"))),
             runs_on=runs_on, needs=[value for need in needs if (value := _scalar(need))],
             uses=uses if _ACTION.fullmatch(uses) else "", configuration=_configuration(job),
             env_names=_environment(job), secrets=refs[0], env_refs=refs[1])
        for need in needs:
            if target := _scalar(need):
                edge(owner, "dependsOn", uri("job", source, target), need, "job-needs")
        for index, step_node in enumerate(_sequence(job.get("steps")), start=1):
            if not isinstance(step_node, yaml.MappingNode):
                continue
            step = _mapping(step_node)
            step_id = uri("step", source, job_id, str(index))
            step_name = _display(_scalar(step.get("name"))) or _scalar(step.get("id")) or f"step-{index}"
            uses = _scalar(step.get("uses"))
            uses = uses if _ACTION.fullmatch(uses) else ""
            summary, shell_refs = _run_summary(_scalar(step.get("run")))
            secrets, env_refs = _scope_references(step)
            emit("cicd_step", step_id, step_node, workflow=name, job=job_id, name=step_name,
                 step_id=_scalar(step.get("id")), step_index=index, uses=uses, run=summary,
                 configuration=_configuration(step), env_names=_environment(step),
                 secrets=secrets, env_refs=sorted(set(env_refs) | shell_refs))
            edge(owner, "hasStep", step_id, step_node, "job-step")
            if uses:
                edge(step_id, "usesAction", uses, step["uses"], "step-uses")
    return facts, []

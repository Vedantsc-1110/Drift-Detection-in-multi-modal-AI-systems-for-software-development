"""Extract statically identifiable Airflow DAGs without importing the source."""

from __future__ import annotations

import ast
import io
import tokenize
from dataclasses import dataclass

from ..facts import base_prov, make_fact, uri

METHOD = "python-ast"
GRAPH = "urn:airflow"
_UNKNOWN = object()


@dataclass(frozen=True)
class Dag:
    dag_id: str


@dataclass(frozen=True)
class Task:
    dag: Dag
    task_id: str


@dataclass(frozen=True)
class Symbol:
    name: str


@dataclass(frozen=True)
class Function:
    node: ast.FunctionDef | ast.AsyncFunctionDef
    kind: str
    options: ast.Call | None


def _name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _name(node.value)
        if prefix:
            return f"{prefix}.{node.attr}"
    return ""


def _keywords(call):
    return {kw.arg: kw.value for kw in call.keywords if kw.arg} if call else {}


def _tasks(value):
    if isinstance(value, Task):
        return (value,)
    if isinstance(value, (list, tuple)):
        return tuple(dict.fromkeys(item for item in value if isinstance(item, Task)))
    return ()


def _string(value):
    return value if isinstance(value, str) else ""


class _Extractor:
    def __init__(self, ctx, tree, comments):
        self.ctx = ctx
        self.docstring = ast.get_docstring(tree) or ""
        self.comments = comments
        self.facts = []
        self.dags = {}
        self.tasks = {}
        self.functions = {}
        self.edges = set()

    def emit(self, kind, fact_id, node, **props):
        prov = base_prov(self.ctx, method=METHOD)
        prov.update(line=node.lineno, column=node.col_offset + 1)
        fact = make_fact(kind, fact_id, {**props, "graph": GRAPH}, prov)
        self.facts.append(fact)
        return fact

    def symbol(self, node, env):
        name = _name(node)
        if not name:
            return ""
        first, _, rest = name.partition(".")
        target = env.get(first, Symbol(first))
        if isinstance(target, Symbol):
            return f"{target.name}.{rest}" if rest else target.name
        return ""

    def literal(self, node, env):
        if isinstance(node, ast.Name):
            return env.get(node.id, _UNKNOWN)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, (ast.List, ast.Tuple)):
            return tuple(self.literal(item, env) for item in node.elts)
        if isinstance(node, ast.Dict):
            return {key: value for k, v in zip(node.keys, node.values)
                    if isinstance(key := self.literal(k, env), str)
                    and (value := self.literal(v, env)) is not _UNKNOWN}
        return _UNKNOWN

    def add_dag(self, dag_id, node, options, env, docstring=""):
        if not isinstance(dag_id, str) or not dag_id:
            return _UNKNOWN
        if dag_id in self.dags:
            return Dag(dag_id)
        schedule_node = options.get("schedule", options.get("schedule_interval"))
        schedule = self.literal(schedule_node, env)
        if isinstance(schedule_node, ast.Call) and self.symbol(schedule_node.func, env) in {"timedelta", "datetime.timedelta"}:
            units = {"weeks", "days", "hours", "minutes", "seconds", "milliseconds", "microseconds"}
            if (all(type(self.literal(arg, env)) in (int, float) for arg in schedule_node.args)
                    and all(kw.arg in units and type(self.literal(kw.value, env)) in (int, float)
                            for kw in schedule_node.keywords)):
                args = [str(self.literal(arg, env)) for arg in schedule_node.args]
                args += [f"{kw.arg}={self.literal(kw.value, env)}" for kw in schedule_node.keywords]
                schedule = f"timedelta({', '.join(args)})"
        defaults = self.literal(options.get("default_args"), env)
        doc_md = _string(self.literal(options.get("doc_md"), env))
        description = _string(self.literal(options.get("description"), env))
        self.dags[dag_id] = self.emit(
            "airflow_dag", uri("dag", dag_id), node, dag_id=dag_id, schedule=_string(schedule),
            schedule_kind="manual" if schedule is None else "static" if isinstance(schedule, str)
            else "unresolved" if schedule_node is not None else "unspecified",
            default_args=defaults if isinstance(defaults, dict) else None,
            docstring=doc_md or docstring or self.docstring, description=description, comments=self.comments,
        )
        return Dag(dag_id)

    def function_doc(self, function):
        node = function.node
        if node not in self.functions:
            fact_id = uri("dag-function", self.ctx.artifact.relpath, str(node.lineno), node.name)
            self.functions[node] = fact_id
            doc = ast.get_docstring(node)
            if doc:
                self.emit("airflow_function", fact_id, node.body[0], name=node.name, docstring=doc)
        return self.functions[node]

    def add_task(self, owner, task_id, operator, node, function):
        if not isinstance(owner, Dag) or not isinstance(task_id, str) or not task_id:
            return _UNKNOWN
        task = Task(owner, task_id)
        if task not in self.tasks:
            self.tasks[task] = self.emit("airflow_task", uri("task", owner.dag_id, task_id), node,
                                         dag=owner.dag_id, task_id=task_id, operator=operator,
                                         callable=self.function_doc(function) if isinstance(function, Function) else "")
        return task

    def link(self, upstream, downstream, node, via):
        for up in _tasks(upstream):
            for down in _tasks(downstream):
                entry = (up, down, node.lineno, node.col_offset)
                if up == down or up.dag != down.dag or entry in self.edges:
                    continue
                self.edges.add(entry)
                self.emit("edge", uri("edge", "dependsOn", down.dag.dag_id, down.task_id, up.task_id,
                                      str(node.lineno), str(node.col_offset)), node, predicate="dependsOn",
                          **{"from": self.tasks[down]["id"], "to": self.tasks[up]["id"]}, via=via)

    def call(self, node, env, dag):
        options = _keywords(node)
        symbol = self.symbol(node.func, env)
        name = symbol.rsplit(".", 1)[-1]
        if name == "DAG" and (symbol == "DAG" or symbol.startswith("airflow.")):
            dag_id = self.literal(options.get("dag_id", node.args[0] if node.args else None), env)
            return self.add_dag(dag_id, node, options, env)
        if name.endswith(("Operator", "Sensor")):
            owner = self.evaluate(options["dag"], env, dag) if "dag" in options else dag
            task_id = self.literal(options.get("task_id"), env)
            return self.add_task(owner, task_id, name, node, self.literal(options.get("python_callable"), env))
        if name in {"chain", "cross_downstream"} and (symbol == name or symbol.startswith("airflow.")):
            values = [self.evaluate(arg, env, dag) for arg in node.args]
            for left, right in zip(values, values[1:]):
                if name == "chain" and isinstance(left, tuple) and isinstance(right, tuple):
                    if len(left) == len(right):
                        for up, down in zip(left, right):
                            self.link(up, down, node, name)
                else:
                    self.link(left, right, node, name)
            return _UNKNOWN
        if isinstance(node.func, ast.Attribute) and node.func.attr in {"set_upstream", "set_downstream"} and node.args:
            owner = self.evaluate(node.func.value, env, dag)
            other = self.evaluate(node.args[0], env, dag)
            if isinstance(owner, Task):
                if node.func.attr == "set_upstream":
                    self.link(other, owner, node, node.func.attr)
                else:
                    self.link(owner, other, node, node.func.attr)
            return _UNKNOWN
        function = self.literal(node.func, env)
        override = {}
        if isinstance(node.func, ast.Call) and isinstance(node.func.func, ast.Attribute) and node.func.func.attr == "override":
            function = self.literal(node.func.func.value, env)
            override = _keywords(node.func)
        if isinstance(function, Function) and function.kind == "task":
            options = {**_keywords(function.options), **override}
            task_id = self.literal(options["task_id"], env) if "task_id" in options else function.node.name
            inputs = [self.evaluate(arg, env, dag) for arg in [*node.args, *_keywords(node).values()]]
            task = self.add_task(dag, task_id, "TaskFlow", node, function)
            if isinstance(task, Task):
                for value in inputs:
                    for upstream in _tasks(value):
                        if self.tasks[upstream]["props"]["operator"] == "TaskFlow":
                            self.link(upstream, task, node, "taskflow-argument")
            return task
        if isinstance(function, Function) and function.kind == "dag":
            dag_options = _keywords(function.options)
            dag_id = self.literal(dag_options.get("dag_id"), env)
            dag_id = function.node.name if dag_id is _UNKNOWN and "dag_id" not in dag_options else dag_id
            count = len(self.dags)
            owner = self.add_dag(dag_id, function.node, dag_options, env, ast.get_docstring(function.node) or "")
            if len(self.dags) > count:
                self.dags[dag_id]["props"]["callable"] = self.function_doc(function)
                self.block(function.node.body, self.factory_scope(function, node, env), owner)
            return owner
        return _UNKNOWN

    def factory_scope(self, function, call, env):
        args = function.node.args
        positional = args.posonlyargs + args.args
        defaults = [None] * (len(positional) - len(args.defaults)) + args.defaults
        scope = dict(env)
        for parameter, default in zip(positional + args.kwonlyargs, defaults + args.kw_defaults):
            scope[parameter.arg] = self.literal(default, env)
        for parameter, value in zip(positional, call.args):
            scope[parameter.arg] = self.literal(value, env)
        for key, value in _keywords(call).items():
            scope[key] = self.literal(value, env)
        if args.vararg:
            scope[args.vararg.arg] = _UNKNOWN
        if args.kwarg:
            scope[args.kwarg.arg] = _UNKNOWN
        return scope

    def evaluate(self, node, env, dag):
        if isinstance(node, ast.Call):
            return self.call(node, env, dag)
        if isinstance(node, (ast.List, ast.Tuple)):
            return tuple(self.evaluate(item, env, dag) for item in node.elts)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.RShift, ast.LShift)):
            left = self.evaluate(node.left, env, dag)
            right = self.evaluate(node.right, env, dag)
            if isinstance(left, Task) or isinstance(right, Task):
                up, down = (left, right) if isinstance(node.op, ast.RShift) else (right, left)
                self.link(up, down, node, "bitshift-chain")
                if _tasks(left) and _tasks(right):
                    return right
            return _UNKNOWN
        return self.literal(node, env)

    def block(self, statements, env, dag=None):
        for node in statements:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for item in node.names:
                    if isinstance(node, ast.ImportFrom):
                        target = f"{node.module}.{item.name}"
                    else:
                        target = item.name if item.asname else item.name.split(".")[0]
                    env[item.asname or item.name.split(".")[0]] = Symbol(target)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                kind, options = "", None
                for decorator in node.decorator_list:
                    target = decorator.func if isinstance(decorator, ast.Call) else decorator
                    symbol = self.symbol(target, env)
                    if symbol in {"dag", "task"} or symbol.startswith("airflow."):
                        name = symbol.rsplit(".", 1)[-1]
                        if name in {"dag", "task"}:
                            kind = name
                            options = decorator if isinstance(decorator, ast.Call) else None
                            break
                env[node.name] = Function(node, kind, options)
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                value = self.evaluate(node.value, env, dag)
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if isinstance(target, ast.Name):
                        env[target.id] = value
                    elif isinstance(target, ast.Attribute) and target.attr == "doc_md":
                        owner = self.literal(target.value, env)
                        if isinstance(owner, Dag) and isinstance(value, str):
                            self.dags[owner.dag_id]["props"]["docstring"] = value
            elif isinstance(node, ast.With):
                owner = dag
                for item in node.items:
                    value = self.evaluate(item.context_expr, env, owner)
                    if isinstance(item.optional_vars, ast.Name):
                        env[item.optional_vars.id] = value
                    if isinstance(value, Dag):
                        owner = value
                    else:
                        break
                else:
                    self.block(node.body, env, owner)
            elif isinstance(node, ast.Expr):
                self.evaluate(node.value, env, dag)
            elif isinstance(node, (ast.If, ast.For, ast.While, ast.Try, ast.Match)):
                # A runtime branch can invalidate a previously known binding.
                for child in ast.walk(node):
                    if isinstance(child, ast.Name) and isinstance(child.ctx, (ast.Store, ast.Del)):
                        env[child.id] = _UNKNOWN


def parse(path, ctx):
    """Read a Python DAG file and return facts using the existing contract."""
    raw = io.BytesIO(ctx.read_bytes(path))
    encoding, _ = tokenize.detect_encoding(raw.readline)
    raw.seek(0)
    with io.TextIOWrapper(raw, encoding=encoding) as stream:
        source = stream.read()
    tree = ast.parse(source, filename=path.name)
    comments = [{"line": line, "text": text}
                for tok, text, (line, _), _, _ in tokenize.generate_tokens(io.StringIO(source).readline)
                if tok == tokenize.COMMENT]
    extractor = _Extractor(ctx, tree, comments)
    extractor.block(tree.body, {})
    return extractor.facts, []

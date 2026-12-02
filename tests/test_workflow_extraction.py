"""Regression tests for scoped workflow extraction and RDF evidence."""

import json
from pathlib import Path

import pytest
from rdflib import Graph, Literal
from rdflib.namespace import PROV, RDF, RDFS

from contextgraph.contract_pipeline import run
from contextgraph.contract_store import ContractStore
from contextgraph.parsers import airflow_dag, cicd_yaml
from contextgraph.provenance import ParseContext, artifact_for
from contextgraph.triple_builder import CTX

FIXTURES = Path(__file__).parent / "workflow_fixtures"


def _parse(path, parser):
    root = path.parent
    return parser(path, ParseContext(root, "fixture", artifact_for(root, path, "workflow-fixture")))[0]


def _props(facts, kind):
    return [fact["props"] for fact in facts if fact["kind"] == kind]


def _pairs(facts, dag):
    return {(value["from"].rsplit("/", 1)[-1], value["to"].rsplit("/", 1)[-1])
            for value in _props(facts, "edge") if f"/task/{dag}/" in value["from"]}


def test_airflow_aliases_contexts_taskflow_docstrings_and_schedules():
    facts = _parse(FIXTURES / "airflow" / "warehouse.py", airflow_dag.parse)
    dags = {dag["dag_id"]: dag for dag in _props(facts, "airflow_dag")}
    assert set(dags) == {"warehouse_daily", "warehouse_manual", "snapshot", "dynamic-example"}
    assert dags["warehouse_daily"]["schedule"] == "0 6 * * 1-5"
    assert dags["warehouse_daily"]["default_args"] == {"owner": "fulfillment", "retries": 2}
    assert "Prepare daily warehouse reports" in dags["warehouse_daily"]["docstring"]
    assert any("report" in comment["text"] or "email" in comment["text"] for comment in dags["warehouse_daily"]["comments"])
    assert dags["warehouse_manual"]["schedule_kind"] == "manual"
    assert dags["snapshot"]["schedule"] == "timedelta(hours=4)"
    assert dags["snapshot"]["docstring"] == "Refresh the warehouse snapshot."
    tasks = {(task["dag"], task["task_id"]): task for task in _props(facts, "airflow_task")}
    assert tasks["warehouse_daily", "start"]["operator"] == "EmptyOperator"
    assert tasks["warehouse_manual", "start"]["operator"] == "EmptyOperator"
    assert tasks["snapshot", "count"]["operator"] == "TaskFlow"
    assert {task_id for owner, task_id in tasks if owner == "dynamic-example"} == {"end"}
    docs = {function["name"]: function["docstring"] for function in _props(facts, "airflow_function")}
    assert docs["audit_stock"].startswith("Verify stock")
    assert docs["count_rows"].startswith("Summarize")
    assert _pairs(facts, "warehouse_daily") == {
        ("audit", "start"), ("backup", "start"), ("publish", "audit"), ("publish", "backup"), ("archive", "audit"),
    }
    assert _pairs(facts, "warehouse_manual") == {("finish", "start")}
    assert _pairs(facts, "snapshot") == {("count", "load"), ("finish", "count")}
    assert _pairs(facts, "dynamic-example") == set()


def test_airflow_chain_pairs_cross_product_and_unknown_bindings(tmp_path):
    path = tmp_path / "chain.py"
    path.write_text("""
from airflow.sdk import DAG, chain, cross_downstream
from airflow.providers.standard.operators.empty import EmptyOperator

with DAG("test") as workflow:
    a = EmptyOperator(task_id="first")
    b = EmptyOperator(task_id="second")
    c = EmptyOperator(task_id="third")
    d = EmptyOperator(task_id="fourth")
    e = EmptyOperator(task_id="fifth")
    f = EmptyOperator(task_id="sixth")
    chain([a, b], [c, d])
    cross_downstream([c, d], [e, f])
    f.set_downstream(EmptyOperator(task_id="last"))
    if variable:
        a = build_task()
    a >> e
""", encoding="utf-8")
    facts = _parse(path, airflow_dag.parse)
    assert _pairs(facts, "test") == {
        ("third", "first"), ("fourth", "second"),
        ("fifth", "third"), ("fifth", "fourth"), ("sixth", "third"), ("sixth", "fourth"),
        ("last", "sixth"),
    }
    assert all(fact["prov"]["line"] > 0 and fact["prov"]["column"] > 0 for fact in facts)


def test_actions_scopes_reusable_jobs_and_sensitive_value_omission():
    facts = _parse(FIXTURES / ".github" / "workflows" / "warehouse.yml", cicd_yaml.parse)
    (workflow,) = _props(facts, "cicd_workflow")
    assert workflow["name"] == "Warehouse delivery"
    triggers = {trigger["event"]: trigger for trigger in workflow["triggers"]}
    assert triggers["schedule"]["detail"] == "cron=15 6 * * 1-5"
    assert triggers["pull_request"]["configuration"] == {"branches": ["main"]}
    assert triggers["workflow_dispatch"]["configuration"] == {"inputs-names": ["warehouse"]}
    assert triggers["workflow_call"]["configuration"] == {"secrets-names": ["warehouse_token"]}
    assert workflow["configuration"]["permissions"] == {"contents": "read"}
    assert workflow["configuration"]["defaults"] == {"run": {"shell": "bash"}}
    assert workflow["env_names"] == ["REPORT_ACCESS", "SHARED_REGION"]
    assert workflow["env_refs"] == ["DEFAULT_REGION"]
    jobs = {job["job_id"]: job for job in _props(facts, "cicd_job")}
    assert jobs["validate"]["configuration"]["runs-on"] == ["self-hosted", "linux"]
    assert jobs["validate"]["configuration"]["strategy"] == {"matrix-dimensions": ["warehouse"], "max-parallel": 2}
    assert jobs["validate"]["env_names"] == ["JOB_ACCESS"]
    assert jobs["validate"]["env_refs"] == ["RUN_VALIDATION"]
    assert jobs["publish"]["uses"] == "example-org/warehouse/.github/workflows/publish.yml@v1"
    assert jobs["publish"]["needs"] == ["validate", "package"]
    assert jobs["publish"]["secrets"] == ["DEPLOY_KEY"]
    steps = _props(facts, "cicd_step")
    first, second, third = steps
    assert first["secrets"] == ["WAREHOUSE_TOKEN"]
    assert second["env_names"] == ["STEP_ACCESS"]
    assert second["secrets"] == ["REPORT_API"]
    assert "REPORT_ACCESS" in second["env_refs"] and "REPORT_ACCESS" in third["env_refs"]
    assert "pytest -q" in second["run"] and "<redacted>" in second["run"]
    assert "_NOT_FOR_GRAPH" not in json.dumps(facts)


def test_pipeline_named_graphs_contain_relationships_and_evidence(tmp_path):
    result = run(FIXTURES, tmp_path, "2026-01-01T00:00:00Z")
    assert result["errors"] == []
    airflow = Graph().parse(tmp_path / "airflow.ttl")
    dag = CTX["DAG/warehouse_daily"]
    upstream = CTX["Task/warehouse_daily/start"]
    downstream = CTX["Task/warehouse_daily/audit"]
    assert (dag, CTX.hasTask, upstream) in airflow
    assert (downstream, CTX.dependsOn, upstream) in airflow
    assert (upstream, CTX.hasDownstream, downstream) in airflow
    function = airflow.value(downstream, CTX.usesCallable)
    assert (function, RDFS.comment, Literal("Verify stock before publishing the daily report.")) in airflow
    observations = [resource for resource in airflow.subjects(RDF.subject, downstream)
                    if (resource, RDF.object, upstream) in airflow]
    assert observations
    assert all(airflow.value(record, PROV.hadPrimarySource) and airflow.value(record, CTX.sourceHash)
               and airflow.value(record, CTX.atLine).toPython() > 0 for record in observations)
    cicd = Graph().parse(tmp_path / "cicd.ttl")
    workflow = CTX["Workflow/Warehouse%20delivery"]
    job = CTX["Job/Warehouse%20delivery/validate"]
    assert (workflow, CTX.hasJob, job) in cicd
    assert (workflow, CTX.triggeredBy, Literal("schedule")) in cicd
    assert len(set(cicd.objects(job, CTX.hasStep))) == 2
    assert len(set(cicd.subjects(RDFS.label, Literal("Validate")))) == 2
    assert (job, CTX.environmentVariable, Literal("JOB_ACCESS")) in cicd
    assert (job, CTX.referencesEnv, Literal("RUN_VALIDATION")) in cicd
    assert "_NOT_FOR_GRAPH" not in (tmp_path / "cicd.ttl").read_text(encoding="utf-8")
    store = ContractStore(tmp_path / "store")
    try:
        store.load_directory(tmp_path)
        rows = store.sparql("""PREFIX ctx: <http://context.example.org/>
            SELECT ?step WHERE { GRAPH <urn:cicd> { ?step ctx:usesSecret "REPORT_API" } }""")
        assert len(rows) == 1
    finally:
        store.close()


def test_pipeline_handles_empty_malformed_and_partial_files_without_echoing_values(tmp_path):
    source = tmp_path / "source"
    workflows = source / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (source / "empty.py").write_text("", encoding="utf-8")
    (source / "bad.py").write_text("with (:\n", encoding="utf-8")
    (workflows / "empty.yml").write_text("# empty workflow\n", encoding="utf-8")
    (workflows / "broken.yml").write_text("env: {TOKEN: [YAML_ERROR_VALUE, }\n", encoding="utf-8")
    (workflows / "invalid-root.yml").write_text("- only-a-list\n", encoding="utf-8")
    (workflows / "partial.yml").write_text("on: push\njobs:\n  empty:\n  test:\n    steps: [null, {}, {run: echo hi}]\n", encoding="utf-8")
    (workflows / "triggers.yml").write_text("'on': [push, workflow_dispatch]\n", encoding="utf-8")
    output = tmp_path / "output"
    result = run(source, output)
    assert {error["file"].rsplit("/", 1)[-1] for error in result["errors"]} == {"bad.py", "broken.yml", "invalid-root.yml"}
    assert "YAML_ERROR_VALUE" not in (output / "contract-manifest.json").read_text(encoding="utf-8")
    assert result["counts"]["cicd_workflow"] == 2
    assert result["counts"]["cicd_job"] == 2
    assert result["counts"]["cicd_step"] == 2
    assert result["outputs"]["airflow.ttl"] == 0


@pytest.mark.parametrize("suffix,parser", [(".py", airflow_dag.parse), (".yml", cicd_yaml.parse)])
def test_empty_inputs_return_no_facts(tmp_path, suffix, parser):
    path = tmp_path / ("empty" + suffix)
    path.touch()
    assert not _parse(path, parser)


def test_yaml_duplicate_workflow_names_and_nested_aliases_are_file_scoped(tmp_path):
    source = tmp_path / "source"
    workflows = source / ".github" / "workflows"
    workflows.mkdir(parents=True)
    content = """
name: Shared
on: [push, pull_request]
env: &cyclic
  BUILD: ${{ env.CI_MODE }}
  cycle: *cyclic
jobs:
  prepare: {}
  build:
    needs: [prepare, missing]
    steps:
      - run: pytest -q
"""
    for name in ("a.yml", "b.yml"):
        (workflows / name).write_text(content, encoding="utf-8")
    output = tmp_path / "output"
    assert run(source, output)["errors"] == []
    graph = Graph().parse(output / "cicd.ttl")
    workflows = set(graph.subjects(RDF.type, CTX.Workflow))
    assert len(workflows) == 2
    for workflow in workflows:
        jobs = {str(graph.value(job, CTX.jobId)): job for job in graph.objects(workflow, CTX.hasJob)}
        assert set(graph.objects(jobs["build"], CTX.dependsOn)) == {jobs["prepare"], Literal("missing")}
        assert (workflow, CTX.referencesEnv, Literal("CI_MODE")) in graph

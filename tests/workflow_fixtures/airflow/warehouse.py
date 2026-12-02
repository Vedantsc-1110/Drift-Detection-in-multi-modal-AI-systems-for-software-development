"""Prepare daily warehouse reports."""
from datetime import timedelta

from airflow import DAG as Workflow
from airflow.decorators import dag, task
from airflow.models.baseoperator import chain
from airflow.operators.empty import EmptyOperator as Empty
from airflow.operators.python import PythonOperator

SCHEDULE = "0 6 * * 1-5"
DEFAULTS = {"owner": "fulfillment", "retries": 2}


def audit_stock():
    """Verify stock before publishing the daily report."""


with Workflow("warehouse_daily", schedule=SCHEDULE, default_args=DEFAULTS) as report:
    # Keep email and dashboard publishing independent.
    begin = Empty(task_id="start")
    primary = PythonOperator(task_id="audit", python_callable=audit_stock)
    backup = Empty(task_id="backup")
    publish = Empty(task_id="publish")
    branch = [primary, backup]
    prepared = begin >> branch
    prepared >> publish
    archive = Empty(task_id="archive")
    archive << (publish << primary)

manual = Workflow(dag_id="warehouse_manual", schedule=None)
manual_begin = Empty(task_id="start", dag=manual)
manual_end = Empty(task_id="finish", dag=manual)
manual_end.set_upstream(manual_begin)


@dag(schedule=timedelta(hours=4))
def snapshot():
    """Refresh the warehouse snapshot."""

    @task
    def load():
        """Read the warehouse dataset."""

    @task(task_id="count")
    def count_rows(rows):
        """Summarize the warehouse dataset."""

    reader = load()
    counter = count_rows(rows=reader)
    finish = Empty(task_id="finish")
    chain(counter, finish)


snapshot()


@dag
def blueprint_only():
    Empty(task_id="not_registered")


def make_operator():
    return Empty(task_id="runtime")


with Workflow("dynamic-example"):
    for name in ("a", "b"):
        Empty(task_id=name)
    unknown = make_operator()
    unknown >> Empty(task_id="end")

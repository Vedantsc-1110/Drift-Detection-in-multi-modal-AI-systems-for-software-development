"""Publish the regional service calendar after validation."""
from airflow import DAG
from airflow.operators.empty import EmptyOperator

with DAG(dag_id="regional_timetable", schedule="0 4 * * 1") as timetable:
    stage = EmptyOperator(task_id="stage")
    inspect = EmptyOperator(task_id="inspect")
    archive = EmptyOperator(task_id="archive")
    publish = EmptyOperator(task_id="publish")
    stage >> [inspect, archive] >> publish

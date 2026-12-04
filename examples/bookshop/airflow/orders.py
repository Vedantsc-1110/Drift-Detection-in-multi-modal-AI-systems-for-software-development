from airflow import DAG
from airflow.operators.empty import EmptyOperator

with DAG(dag_id="bookshop_orders", schedule="@daily"):
    check = EmptyOperator(task_id="check_inventory")
    post = EmptyOperator(task_id="post_orders")
    check >> post

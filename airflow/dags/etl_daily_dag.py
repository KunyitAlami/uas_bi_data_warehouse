from __future__ import annotations

from datetime import datetime, timedelta
import os
import logging

from airflow import DAG
from airflow.operators.bash import BashOperator
from airflow.operators.python import PythonOperator
from airflow.utils.email import send_email
from airflow.utils.context import Context

LOG_DIR = "/opt/airflow/logs"
LOG_FILE = f"{LOG_DIR}/etl_steps.log"

ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin_dwh_project@email.com")
RETRY_TIMES = int(os.getenv("ETL_RETRIES", "0"))
RETRY_DELAY_MINUTES = int(os.getenv("ETL_RETRY_DELAY_MINUTES", "15"))

PIPELINE_PATH = "/app/etl/etl_pipeline.py"


def ensure_log_directory():
    os.makedirs(LOG_DIR, exist_ok=True)
    logging.info(f"Log directory ensured: {LOG_DIR}")


def notify_success(context: Context):
    ti = context["task_instance"]
    dag_id = context["dag"].dag_id
    task_id = ti.task_id
    execution_date = context.get("execution_date")
    duration = ti.duration

    try:
        send_email(
            to=[ADMIN_EMAIL],
            subject=f"ETL SUCCESS - {dag_id} - {task_id}",
            html_content=f"""
            <html><body style="font-family: Arial, sans-serif;">
              <h2 style="color:#28a745;">ETL TASK SUCCESS</h2>
              <table border="1" cellpadding="10" cellspacing="0" style="border-collapse: collapse;">
                <tr><td><b>DAG</b></td><td>{dag_id}</td></tr>
                <tr><td><b>Task</b></td><td>{task_id}</td></tr>
                <tr><td><b>Execution</b></td><td>{execution_date}</td></tr>
                <tr><td><b>Duration</b></td><td>{duration} seconds</td></tr>
              </table>
              <p>Log file: <code>{LOG_FILE}</code></p>
            </body></html>
            """,
        )
    except Exception as e:
        logging.error(f"Failed to send success email: {e}")


def notify_failure(context: Context):
    ti = context["task_instance"]
    dag_id = context["dag"].dag_id
    task_id = ti.task_id
    execution_date = context.get("execution_date")
    exception = context.get("exception", "Unknown error")
    tries_done = max(ti.try_number - 1, 0)

    try:
        send_email(
            to=[ADMIN_EMAIL],
            subject=f"ETL FAILED - {dag_id} - {task_id}",
            html_content=f"""
            <html><body style="font-family: Arial, sans-serif;">
              <h2 style="color:#dc3545;">ETL TASK FAILED</h2>
              <table border="1" cellpadding="10" cellspacing="0" style="border-collapse: collapse;">
                <tr><td><b>DAG</b></td><td>{dag_id}</td></tr>
                <tr><td><b>Task</b></td><td>{task_id}</td></tr>
                <tr><td><b>Execution</b></td><td>{execution_date}</td></tr>
                <tr><td><b>Attempts</b></td><td>{tries_done}</td></tr>
                <tr><td><b>Error</b></td><td><code>{exception}</code></td></tr>
              </table>
              <p>Log file: <code>{LOG_FILE}</code></p>
            </body></html>
            """,
        )
    except Exception as e:
        logging.error(f"Failed to send failure email: {e}")


def step_cmd(step: str) -> str:
    return f"""
    set -e
    set -o pipefail
    echo "=== STEP: {step} ===" | tee -a {LOG_FILE}
    python -u {PIPELINE_PATH} --step {step} 2>&1 | tee -a {LOG_FILE}
    """


default_args = {
    "owner": "ghani",
    "retries": RETRY_TIMES,
    "retry_delay": timedelta(minutes=RETRY_DELAY_MINUTES),
    "email_on_failure": True,
    "email_on_retry": False,
    "email": [ADMIN_EMAIL],
}

with DAG(
    dag_id="etl_dwh_saham_daily",
    description="ETL harian DWH saham (per step) - simple DAG",
    start_date=datetime(2025, 12, 1),
    schedule="0 17 * * *",
    catchup=False,
    default_args=default_args,
    tags=["dwh", "etl"],
    max_active_runs=1,  # kalau kamu trigger lagi, run kedua pasti QUEUED (normal)
    concurrency=1,
) as dag:

    setup_logs = PythonOperator(
        task_id="setup_log_directory",
        python_callable=ensure_log_directory,
    )

    mysql_init = BashOperator(
        task_id="mysql_init",
        bash_command=step_cmd("mysql_init"),
        on_success_callback=notify_success,
        on_failure_callback=notify_failure,
    )

    extract = BashOperator(
        task_id="extract",
        bash_command=step_cmd("extract"),
        on_success_callback=notify_success,
        on_failure_callback=notify_failure,
    )

    transform = BashOperator(
        task_id="transform",
        bash_command=step_cmd("transform"),
        on_success_callback=notify_success,
        on_failure_callback=notify_failure,
    )

    load_staging = BashOperator(
        task_id="load_staging",
        bash_command=step_cmd("load_staging"),
        on_success_callback=notify_success,
        on_failure_callback=notify_failure,
    )

    load_dims_facts = BashOperator(
        task_id="load_dims_facts",
        bash_command=step_cmd("load_dims_facts"),
        on_success_callback=notify_success,
        on_failure_callback=notify_failure,
    )

    create_marts = BashOperator(
        task_id="create_marts",
        bash_command=step_cmd("create_marts"),
        on_success_callback=notify_success,
        on_failure_callback=notify_failure,
    )

    create_olap_cubes = BashOperator(
        task_id="create_olap_cubes",
        bash_command=step_cmd("create_olap_cubes"),
        on_success_callback=notify_success,
        on_failure_callback=notify_failure,
    )

    export_sql = BashOperator(
        task_id="export_sql",
        bash_command=step_cmd("export_sql"),
        on_success_callback=notify_success,
        on_failure_callback=notify_failure,
    )

    verify_exports = BashOperator(
        task_id="verify_exports",
        bash_command=f"""
        set -e
        set -o pipefail
        echo "=== VERIFY EXPORTS ===" | tee -a {LOG_FILE}

        test -f /app/database/warehouse/dwh_project.sql || (echo "missing: warehouse/dwh_project.sql" | tee -a {LOG_FILE}; exit 1)
        test -f /app/database/datamart/dwh_project_mart.sql || (echo "missing: datamart/dwh_project_mart.sql" | tee -a {LOG_FILE}; exit 1)
        test -f /app/database/olap/dwh_project_olap.sql || (echo "missing: olap/dwh_project_olap.sql" | tee -a {LOG_FILE}; exit 1)

        echo "✓ OK: all export files exist" | tee -a {LOG_FILE}
        """,
        on_success_callback=notify_success,
        on_failure_callback=notify_failure,
    )

    setup_logs >> mysql_init >> extract >> transform >> load_staging >> load_dims_facts >> create_marts >> create_olap_cubes >> export_sql >> verify_exports

import os
import pandas as pd
import mysql.connector
import logging
import time
from mysql.connector import Error
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parents[2] 
RAW_DIR = BASE_DIR / "data_lake" / "raw"
SILVER_DIR = BASE_DIR / "data_lake" / "silver"

CLEAN_DB = "dwh_project_cleansing"

def wait_for_mysql(host, port, user, password, max_retries=30, delay=2):
    for i in range(max_retries):
        try:
            logger.info(f"Attempt {i+1}/{max_retries}: Connecting to MySQL at {host}:{port}")
            conn = mysql.connector.connect(host=host, port=port, user=user, password=password, connect_timeout=5)
            conn.close()
            logger.info("✓ MySQL is ready!")
            return True
        except Error as e:
            logger.warning(f"MySQL not ready: {e}")
            if i < max_retries - 1:
                time.sleep(delay)
    logger.error("✗ MySQL failed to become ready")
    return False


def get_db_connection(database=None):
    config = {"host": "mysql_dwh", "port": 3306, "user": "root", "password": "root", "connect_timeout": 10}
    if database:
        config["database"] = database
    return mysql.connector.connect(**config)


def create_database_if_not_exists():
    db = get_db_connection()
    cursor = db.cursor()
    cursor.execute(f"CREATE DATABASE IF NOT EXISTS {CLEAN_DB}")
    cursor.close()
    db.close()


def normalize_columns(df):
    new_cols = []
    for i, c in enumerate(df.columns):
        if pd.isna(c):
            c = f"col_unknown_{i}"
        else:
            c = str(c).strip().lower()
            c = c.replace(" ", "_").replace("-", "_")
            c = ''.join(ch for ch in c if ch.isalnum() or ch == "_")

        if c == "":
            c = f"col_unknown_{i}"

        new_cols.append(c)

    df.columns = new_cols
    return df


def load_silver_to_staging():
    """Load semua file silver ke staging tables dengan prefix stg_"""

    if not wait_for_mysql("mysql_dwh", 3306, "root", "root"):
        raise Exception("MySQL is not available")

    create_database_if_not_exists()
    db = get_db_connection(CLEAN_DB)
    cursor = db.cursor()

    success = 0
    errors = 0

    try:
        if not SILVER_DIR.exists():
            logger.error(f"SILVER_DIR tidak ditemukan: {SILVER_DIR}")
            return

        silver_files = [f.name for f in SILVER_DIR.glob("*.csv")]

        for file in silver_files:
            silver_path = SILVER_DIR / file

            try:
                base = file.replace(".csv", "").lower()
                base = base.replace(" ", "_").replace("-", "_")
                table_name = f"stg_{base}"

                logger.info(f"Loading {file} → table {table_name}")

                df = pd.read_csv(silver_path)
                logger.info(f"Raw columns for {file}: {list(df.columns)}")
                if any(pd.isna(c) for c in df.columns):
                    logger.error(f"NaN column detected RAW in {file}: {list(df.columns)}")

                df = normalize_columns(df)
                logger.info(f"Normalized columns for {file}: {list(df.columns)}")
                if any(pd.isna(c) for c in df.columns) or any(str(c).strip().lower() == "nan" for c in df.columns):
                    logger.error(f"NaN/'nan' column detected AFTER normalize in {file}: {list(df.columns)}")

                cursor.execute(f"DROP TABLE IF EXISTS {table_name}")
                create_sql = generate_create_table_query(table_name, df)
                cursor.execute(create_sql)

                insert_data(cursor, db, table_name, df)

                logger.info(f"✓ Loaded {len(df)} rows into '{table_name}'")
                success += 1

            except Exception as e:
                logger.error(f"✗ Failed loading {file}: {e}")
                errors += 1
                db.rollback()

        logger.info(f"Load complete → {success} success, {errors} errors")

    finally:
        cursor.close()
        db.close()


def generate_create_table_query(table_name, df):
    cols = []

    cols.append("id_staging BIGINT AUTO_INCREMENT PRIMARY KEY")

    for col in df.columns:
        col_name = f"`{col}`"

        if pd.api.types.is_integer_dtype(df[col]):
            col_type = "BIGINT"
        elif pd.api.types.is_float_dtype(df[col]):
            col_type = "DOUBLE"
        elif pd.api.types.is_datetime64_any_dtype(df[col]):
            col_type = "DATE"
        else:
            max_len = int(df[col].astype(str).str.len().max())
            if max_len > 500:
                col_type = "TEXT"
            else:
                col_type = f"VARCHAR({max_len + 10})"

        cols.append(f"{col_name} {col_type}")

    col_schema = ",\n  ".join(cols)
    return f"CREATE TABLE {table_name} (\n  {col_schema}\n)"


def insert_data(cursor, db, table_name, df, chunk_size=1000):
    df = df.astype(object)
    df = df.where(pd.notnull(df), None)

    clean_cols = []
    for i, c in enumerate(df.columns):
        if pd.isna(c) or str(c).strip().lower() == "nan":
            logger.error(f"Fixing bad column name in {table_name} at position {i}: {repr(c)} → 'col_unknown_{i}'")
            c = f"col_unknown_{i}"
        clean_cols.append(c)
    df.columns = clean_cols

    cols = ", ".join([f"`{c}`" for c in df.columns])
    placeholders = ", ".join(["%s"] * len(df.columns))
    query = f"INSERT INTO {table_name} ({cols}) VALUES ({placeholders})"
    data = [tuple(row) for row in df.to_numpy()]

    logger.info(f"Final column list for {table_name}: {df.columns.tolist()}")

    for i in range(0, len(data), chunk_size):
        batch = data[i:i + chunk_size]
        cursor.executemany(query, batch)
        db.commit()
        logger.info(f"  Inserted batch {i//chunk_size + 1} ({len(batch)} rows))")


if __name__ == "__main__":
    try:
        load_silver_to_staging()
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        exit(1)

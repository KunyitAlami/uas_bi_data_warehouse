import os
import logging
import mysql.connector
from mysql.connector import Error
import pandas as pd

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

MART_CFG = {
    "host": os.getenv("MYSQL_MART_HOST", "mysql_dwh_mart"),
    "port": int(os.getenv("MYSQL_MART_PORT", "3306")),
    "user": os.getenv("MYSQL_USER", "root"),
    "password": os.getenv("MYSQL_PASSWORD", "root"),
    "database": os.getenv("MYSQL_MART_DB", "dwh_project_mart"),
}

OLAP_CFG = {
    "host": os.getenv("MYSQL_OLAP_HOST", "mysql_dwh_olap"),
    "port": int(os.getenv("MYSQL_OLAP_PORT", "3306")),
    "user": os.getenv("MYSQL_USER", "root"),
    "password": os.getenv("MYSQL_PASSWORD", "root"),
    "database": os.getenv("MYSQL_OLAP_DB", "dwh_project_olap"),
}

BATCH_SIZE = int(os.getenv("ETL_BATCH_SIZE", "5000"))

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ML_DATA_DIR = os.path.join(BASE_DIR, "ml", "data")
GOLD_DIR = os.path.join(BASE_DIR, "data_lake", "gold")
os.makedirs(ML_DATA_DIR, exist_ok=True)
os.makedirs(GOLD_DIR, exist_ok=True)


def connect(cfg):
    return mysql.connector.connect(**cfg)


def mysql_type_from_python(v):
    if v is None:
        return "TEXT"
    t = type(v)
    if t is bool:
        return "TINYINT(1)"
    if t is int:
        return "BIGINT"
    if t is float:
        return "DOUBLE"
    return "TEXT"


def infer_table_ddl(table_name, columns, sample_row):
    col_defs = []
    for i, col in enumerate(columns):
        col_type = mysql_type_from_python(sample_row[i] if sample_row else None)
        col_defs.append(f"`{col}` {col_type} NULL")
    ddl = f"CREATE TABLE `{table_name}` (\n  " + ",\n  ".join(col_defs) + "\n) ENGINE=InnoDB"
    return ddl


def recreate_and_copy_table(src_cur, tgt_cur, tgt_conn, tgt_table, src_select):
    logger.info(f"Creating {tgt_table}...")
    src_cur.execute(src_select)

    columns = [d[0] for d in src_cur.description]
    first_batch = src_cur.fetchmany(BATCH_SIZE)

    tgt_cur.execute(f"DROP TABLE IF EXISTS `{tgt_table}`")
    sample_row = first_batch[0] if first_batch else None
    tgt_cur.execute(infer_table_ddl(tgt_table, columns, sample_row))

    if not first_batch:
        tgt_conn.commit()
        logger.info(f"✓ {tgt_table} created (0 rows)")
        return 0

    placeholders = ", ".join(["%s"] * len(columns))
    insert_sql = f"INSERT INTO `{tgt_table}` ({', '.join([f'`{c}`' for c in columns])}) VALUES ({placeholders})"

    total = 0
    tgt_cur.executemany(insert_sql, first_batch)
    total += len(first_batch)
    tgt_conn.commit()

    while True:
        batch = src_cur.fetchmany(BATCH_SIZE)
        if not batch:
            break
        tgt_cur.executemany(insert_sql, batch)
        total += len(batch)
        tgt_conn.commit()

    logger.info(f"✓ {tgt_table} created ({total} rows)")
    return total


def create_indexes(cur):
    indexes = [
        ("cube_kinerja_klien", "idx_cube_klien_tahun", "tahun"),
        ("cube_kinerja_klien", "idx_cube_klien_tipe", "tipe_klien"),
        ("cube_volatilitas_saham", "idx_cube_saham_kode", "kode_saham"),
        ("cube_volatilitas_saham", "idx_cube_saham_tahun", "tahun"),
        ("cube_volatilitas_saham", "idx_cube_saham_indeks", "nama_indeks"),
        ("cube_saham_harian", "idx_cube_harian_kode", "kode_saham"),
        ("cube_saham_harian", "idx_cube_harian_tanggal", "tanggal"),
        ("cube_dampak_politik", "idx_cube_politik_tahun", "tahun"),
        ("cube_dampak_politik", "idx_cube_politik_era", "era"),
    ]
    for table, idx, col in indexes:
        try:
            cur.execute(f"CREATE INDEX {idx} ON {table}({col})")
        except Error as e:
            if "Duplicate key name" not in str(e):
                logger.warning(f"Index creation warning: {e}")
    logger.info("✓ Indexes created")


def export_cube_to_csv(olap_conn, cube_name):
    try:
        df = pd.read_sql(f"SELECT * FROM {cube_name}", olap_conn)
        for path in (ML_DATA_DIR, GOLD_DIR):
            file_path = os.path.join(path, f"{cube_name}.csv")
            df.to_csv(file_path, index=False)
            logger.info(f"✓ {cube_name} exported to {file_path}")
    except Exception as e:
        logger.warning(f"Failed to export {cube_name}: {e}")


def main():
    mart_conn = None
    olap_conn = None
    try:
        logger.info("=" * 60)
        logger.info("CREATING OLAP CUBES (source=mysql_dwh_mart, target=mysql_dwh_olap)")
        logger.info("=" * 60)

        mart_conn = connect(MART_CFG)
        olap_conn = connect(OLAP_CFG)

        src = mart_conn.cursor()
        tgt = olap_conn.cursor()

        cubes = [
            ("cube_kinerja_klien", "SELECT m.*, NOW() AS last_updated FROM mart_kinerja_klien m"),
            ("cube_volatilitas_saham", "SELECT m.*, NOW() AS last_updated FROM mart_volatilitas_saham m"),
            ("cube_saham_harian", "SELECT m.*, NOW() AS last_updated FROM mart_saham_harian m"),
            ("cube_dampak_politik", "SELECT m.*, NOW() AS last_updated FROM mart_dampak_politik m"),
        ]

        counts = {}
        for cube_name, sel in cubes:
            counts[cube_name] = recreate_and_copy_table(src, tgt, olap_conn, cube_name, sel)

        create_indexes(tgt)
        olap_conn.commit()

        logger.info("\n" + "=" * 60)
        logger.info("VERIFICATION - Cube Row Counts:")
        logger.info("=" * 60)
        for cube_name in counts:
            tgt.execute(f"SELECT COUNT(*) FROM {cube_name}")
            c = tgt.fetchone()[0]
            logger.info(f"  {cube_name:30} - {c:>8} rows")

        logger.info("\n" + "=" * 60)
        logger.info("EXPORTING CUBES TO ml/data & data_lake/gold")
        logger.info("=" * 60)
        for cube_name in counts:
            export_cube_to_csv(olap_conn, cube_name)

        logger.info("=" * 60)
        logger.info("✓ ALL OLAP CUBES CREATED & EXPORTED")
        logger.info("=" * 60)

        src.close()
        tgt.close()

    except Error as e:
        logger.error(f"Failed to create OLAP cubes: {e}")
        raise
    finally:
        try:
            if mart_conn and mart_conn.is_connected():
                mart_conn.close()
        finally:
            if olap_conn and olap_conn.is_connected():
                olap_conn.close()


if __name__ == "__main__":
    main()

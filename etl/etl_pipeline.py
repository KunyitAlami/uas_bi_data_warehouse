import subprocess
import json
import logging
import sys
import time
import mysql.connector
from mysql.connector import Error
from datetime import datetime
from pathlib import Path
import argparse

BASE_DIR = Path(__file__).resolve().parent.parent

LOG_FILE = "etl_pipeline.log"
STATUS_FILE = "etl_status.json"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE),
        logging.StreamHandler(sys.stdout),
    ],
)

logger = logging.getLogger(__name__)

status = {
    "mysql_init": False,
    "extract": False,
    "transform": False,
    "load_staging": False,
    "load_dims_facts": False,
    "create_marts": False,
    "create_olap_cubes": False,
    "export_sql": False,
    "error": None,
    "last_run": str(datetime.now()),
}

DB_CONFIG_ROOT = {
    "host": "mysql_dwh",
    "port": 3306,
    "user": "root",
    "password": "root",
}


def wait_for_mysql(max_retries=30, delay=2):
    for i in range(max_retries):
        try:
            logger.info(f"Attempt {i+1}/{max_retries}: Checking MySQL connection...")
            conn = mysql.connector.connect(**DB_CONFIG_ROOT, connect_timeout=5)
            conn.close()
            logger.info("MySQL is ready!")
            return True
        except Error as e:
            logger.warning(f"MySQL not ready: {e}")
            if i < max_retries - 1:
                time.sleep(delay)
    logger.error("MySQL failed to become ready")
    return False


def run_sql_file_content(sql_content, description):
    try:
        conn = mysql.connector.connect(**DB_CONFIG_ROOT)
        cursor = conn.cursor()

        statements = []
        current_statement = []

        for line in sql_content.split("\n"):
            line = line.strip()
            if not line or line.startswith("--"):
                continue
            current_statement.append(line)
            if line.endswith(";"):
                stmt = " ".join(current_statement)
                if stmt and not stmt.startswith("--"):
                    statements.append(stmt)
                current_statement = []

        for statement in statements:
            try:
                cursor.execute(statement)
                conn.commit()
            except Error as e:
                if "already exists" not in str(e).lower():
                    logger.warning(f"SQL execution warning: {e}")

        cursor.close()
        conn.close()
        logger.info(f"✓ {description} executed successfully")
        return True
    except Error as e:
        logger.error(f"Failed to execute {description}: {e}")
        return False


def run_mysql_init():
    try:
        logger.info("=" * 60)
        logger.info("STEP 0: MySQL Schema Initialization (3 DB)")
        logger.info("=" * 60)

        if not wait_for_mysql():
            raise Exception("MySQL is not available")

        conn = mysql.connector.connect(**DB_CONFIG_ROOT)
        cursor = conn.cursor()

        logger.info("Creating databases dwh_project, dwh_project_cleansing, dwh_project_mart, dwh_project_olap...")
        cursor.execute("CREATE DATABASE IF NOT EXISTS dwh_project")
        cursor.execute("CREATE DATABASE IF NOT EXISTS dwh_project_cleansing")
        cursor.execute("CREATE DATABASE IF NOT EXISTS dwh_project_mart")
        cursor.execute("CREATE DATABASE IF NOT EXISTS dwh_project_olap")
        conn.commit()
        logger.info("✓ Databases ready")

        dim_tables_sql = """
USE dwh_project;

CREATE TABLE IF NOT EXISTS dim_waktu (
  id_waktu INT AUTO_INCREMENT PRIMARY KEY,
  tanggal DATE NOT NULL,
  hari VARCHAR(10),
  bulan TINYINT,
  tahun SMALLINT,
  kuartal TINYINT,
  is_weekend BOOLEAN,
  is_holiday BOOLEAN DEFAULT FALSE,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY ux_dim_waktu_tanggal (tanggal)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS dim_perusahaan (
  id_perusahaan INT AUTO_INCREMENT PRIMARY KEY,
  kode_saham VARCHAR(16) NOT NULL,
  nama_perusahaan VARCHAR(255),
  sektor VARCHAR(128),
  kategori_indeks VARCHAR(64),
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY ux_dim_perusahaan_kode (kode_saham)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS dim_klien (
  id_klien INT AUTO_INCREMENT PRIMARY KEY,
  id_klien_raw VARCHAR(64),
  nama VARCHAR(255),
  tipe_klien VARCHAR(64),
  lokasi VARCHAR(128),
  email VARCHAR(255),
  telepon VARCHAR(64),
  loyalitas_score FLOAT,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY ux_dim_klien_idraw (id_klien_raw)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS dim_politik (
  id_politik INT AUTO_INCREMENT PRIMARY KEY,
  tahun SMALLINT,
  era VARCHAR(128),
  faktor_politik VARCHAR(255),
  description TEXT,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY ux_dim_politik_tahun (tahun)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS dim_indeks (
  id_indeks INT AUTO_INCREMENT PRIMARY KEY,
  nama_indeks VARCHAR(64) NOT NULL,
  deskripsi VARCHAR(255),
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY ux_dim_indeks_nama (nama_indeks)
) ENGINE=InnoDB;
"""

        fact_tables_sql = """
USE dwh_project;

CREATE TABLE IF NOT EXISTS fact_saham_harian (
  id_fakta BIGINT AUTO_INCREMENT PRIMARY KEY,
  id_perusahaan INT NOT NULL,
  id_waktu INT NOT NULL,
  id_indeks INT DEFAULT NULL,
  harga_open DOUBLE,
  harga_high DOUBLE,
  harga_low DOUBLE,
  harga_close DOUBLE,
  volume BIGINT,
  return_harian DOUBLE,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (id_perusahaan) REFERENCES dim_perusahaan(id_perusahaan),
  FOREIGN KEY (id_waktu) REFERENCES dim_waktu(id_waktu),
  FOREIGN KEY (id_indeks) REFERENCES dim_indeks(id_indeks)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS fact_saham_tahunan (
  id_fakta_tahun BIGINT AUTO_INCREMENT PRIMARY KEY,
  id_perusahaan INT NOT NULL,
  id_waktu INT NOT NULL,
  id_indeks INT DEFAULT NULL,
  id_politik INT DEFAULT NULL,
  open DOUBLE,
  close DOUBLE,
  harga_high DOUBLE,
  harga_low DOUBLE,
  volume BIGINT,
  return_tahunan DOUBLE,
  volatilitas DOUBLE,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (id_perusahaan) REFERENCES dim_perusahaan(id_perusahaan),
  FOREIGN KEY (id_waktu) REFERENCES dim_waktu(id_waktu),
  FOREIGN KEY (id_indeks) REFERENCES dim_indeks(id_indeks),
  FOREIGN KEY (id_politik) REFERENCES dim_politik(id_politik)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS fact_transaksi (
  id_transaksi BIGINT AUTO_INCREMENT PRIMARY KEY,
  id_klien INT,
  id_perusahaan INT,
  id_waktu INT,
  tipe_transaksi VARCHAR(64) DEFAULT 'other',
  jumlah BIGINT,
  harga_satuan DOUBLE,
  total DOUBLE,
  metode_bayar VARCHAR(64),
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (id_klien) REFERENCES dim_klien(id_klien),
  FOREIGN KEY (id_perusahaan) REFERENCES dim_perusahaan(id_perusahaan),
  FOREIGN KEY (id_waktu) REFERENCES dim_waktu(id_waktu)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS fact_investasi (
  id_investasi BIGINT AUTO_INCREMENT PRIMARY KEY,
  id_klien INT,
  id_waktu INT,
  id_politik INT,
  nominal_investasi DOUBLE,
  return_rate DOUBLE,
  durasi_bulan INT,
  jenis_investasi VARCHAR(64),
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (id_klien) REFERENCES dim_klien(id_klien),
  FOREIGN KEY (id_waktu) REFERENCES dim_waktu(id_waktu),
  FOREIGN KEY (id_politik) REFERENCES dim_politik(id_politik)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS fact_keuangan_perusahaan (
  id_fakta_keuangan BIGINT AUTO_INCREMENT PRIMARY KEY,
  id_perusahaan INT,
  id_waktu INT,
  id_politik INT,
  pendapatan_total DOUBLE,
  biaya_operasional DOUBLE,
  biaya_gaji DOUBLE,
  biaya_marketing DOUBLE,
  biaya_lainnya DOUBLE,
  laba_kotor DOUBLE,
  pajak DOUBLE,
  laba_bersih DOUBLE,
  margin_laba_pct DOUBLE,
  pengeluaran_total DOUBLE,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (id_perusahaan) REFERENCES dim_perusahaan(id_perusahaan),
  FOREIGN KEY (id_waktu) REFERENCES dim_waktu(id_waktu),
  FOREIGN KEY (id_politik) REFERENCES dim_politik(id_politik)
) ENGINE=InnoDB;
"""

        cursor.close()
        conn.close()

        if not run_sql_file_content(dim_tables_sql, "Dimension Tables Schema"):
            raise Exception("Failed to create dimension tables")

        if not run_sql_file_content(fact_tables_sql, "Fact Tables Schema"):
            raise Exception("Failed to create fact tables")

        status["mysql_init"] = True
        logger.info("✓ MySQL schema initialization (3 DB) completed\n")
        return True

    except Exception as e:
        status["error"] = f"MySQL init failed: {e}"
        logger.error(status["error"])
        return False


def run_step(step_name, script_path):
    try:
        logger.info("=" * 60)
        logger.info(f"STEP: {step_name.upper()}")
        logger.info("=" * 60)

        script_full_path = BASE_DIR / script_path
        logger.info(f"Running script: {script_full_path}")
        subprocess.run(["python", str(script_full_path)], check=True)

        status[step_name] = True
        logger.info(f"✓ {step_name} completed successfully\n")
    except subprocess.CalledProcessError as e:
        status["error"] = f"{step_name} failed: {e}"
        logger.error(status["error"])
        raise
    finally:
        status["last_run"] = str(datetime.now())
        with open(STATUS_FILE, "w") as f:
            json.dump(status, f, indent=4)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--step", default="all")
    args = parser.parse_args()

    try:
        if args.step in ("all", "mysql_init"):
            if not run_mysql_init():
                raise Exception("MySQL initialization failed")

        if args.step in ("all", "extract"):
            run_step("extract", "etl/extract/extract_raw_to_bronze.py")
        if args.step in ("all", "transform"):
            run_step("transform", "etl/transform/transform_bronze_to_silver.py")
        if args.step in ("all", "load_staging"):
            run_step("load_staging", "etl/load/load_silver_to_staging.py")
        if args.step in ("all", "load_dims_facts"):
            run_step("load_dims_facts", "etl/load/load_dims_and_facts.py")
        if args.step in ("all", "create_marts"):
            run_step("create_marts", "etl/olap/create_marts.py")
        if args.step in ("all", "create_olap_cubes"):
            run_step("create_olap_cubes", "etl/olap/create_cubes.py")
        if args.step in ("all", "export_sql"):
            run_step("export_sql", "etl/export/export_to_sql.py")

    except Exception as e:
        logger.error(f"Pipeline failed: {e}")
        sys.exit(1)
        
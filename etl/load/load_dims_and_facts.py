import mysql.connector
from mysql.connector import Error
import logging
import json
from datetime import datetime
import pandas as pd

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

file_handler = logging.FileHandler("/tmp/etl_dims_facts.log")
file_handler.setLevel(logging.INFO)
logger.addHandler(file_handler)

status_file = "/tmp/etl_dims_facts_status.json"

status = {
    "load_dims_facts": False,
    "error": None,
    "last_run": str(datetime.now()),
}

CLEAN_SCHEMA = "dwh_project_cleansing"
CORE_SCHEMA = "dwh_project"

DB_CONFIG = {
    "host": "mysql_dwh",
    "user": "root",
    "password": "root",
    "database": CORE_SCHEMA,
}

LATE_ARRIVING_DAYS = 7
LATE_ARRIVING_YEARS = 1


def table_exists(cursor, schema: str, table_name: str) -> bool:
    cursor.execute(
        "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=%s AND table_name=%s",
        (schema, table_name),
    )
    return cursor.fetchone()[0] > 0


def get_or_create_dim(cursor, conn, table: str, unique_field: str, unique_value, defaults=None, pk_field: str = "id"):
    cursor.execute(f"SELECT {pk_field} FROM {table} WHERE {unique_field}=%s", (unique_value,))
    row = cursor.fetchone()
    if row:
        return row[0]
    fields = [unique_field] + (list(defaults.keys()) if defaults else [])
    values = [unique_value] + (list(defaults.values()) if defaults else [])
    placeholders = ", ".join(["%s"] * len(values))
    insert_sql = f"INSERT INTO {table} ({', '.join(fields)}) VALUES ({placeholders})"
    cursor.execute(insert_sql, tuple(values))
    conn.commit()
    return cursor.lastrowid


def get_max_fact_date(cursor, fact_table: str):
    try:
        cursor.execute(
            f"""
            SELECT MAX(w.tanggal)
            FROM {fact_table} f
            JOIN dim_waktu w ON f.id_waktu = w.id_waktu
            """
        )
        return cursor.fetchone()[0]
    except Error as e:
        logger.warning(f"Could not get max date for {fact_table}: {e}")
        return None


def get_max_fact_year(cursor, fact_table: str):
    try:
        cursor.execute(
            f"""
            SELECT MAX(w.tahun)
            FROM {fact_table} f
            JOIN dim_waktu w ON f.id_waktu = w.id_waktu
            """
        )
        return cursor.fetchone()[0]
    except Error as e:
        logger.warning(f"Could not get max year for {fact_table}: {e}")
        return None


def delete_fact_by_date_window(cursor, conn, fact_table: str, start_date):
    cursor.execute(
        f"""
        DELETE f
        FROM {fact_table} f
        JOIN dim_waktu w ON f.id_waktu = w.id_waktu
        WHERE w.tanggal >= %s
        """,
        (start_date,),
    )
    conn.commit()


def delete_fact_by_year_window(cursor, conn, fact_table: str, start_year: int):
    cursor.execute(
        f"""
        DELETE f
        FROM {fact_table} f
        JOIN dim_waktu w ON f.id_waktu = w.id_waktu
        WHERE w.tahun >= %s
        """,
        (start_year,),
    )
    conn.commit()


def load_dim_waktu(cursor, conn):
    logger.info("Loading dim_waktu...")
    dates = set()
    staging_tables_with_dates = [
        ("stg_database_transaksi_saham", "tanggal"),
        ("stg_data_investasi", "tahun"),
        ("stg_data_saham_tahunan", "tahun"),
        ("stg_data_keuntungan_perusahaan", "tahun"),
        ("stg_data_saham_harian", "tanggal"),
    ]

    for table, date_col in staging_tables_with_dates:
        try:
            if not table_exists(cursor, CLEAN_SCHEMA, table):
                continue
            cursor.execute(f"SELECT DISTINCT `{date_col}` FROM {CLEAN_SCHEMA}.{table} WHERE `{date_col}` IS NOT NULL")
            for (val,) in cursor.fetchall():
                if not val:
                    continue
                if date_col == "tahun":
                    dates.add(f"{int(val)}-01-01")
                else:
                    dates.add(str(val))
        except Error as e:
            logger.warning(f"Could not read from {CLEAN_SCHEMA}.{table}.{date_col}: {e}")

    for date_str in dates:
        try:
            date_obj = pd.to_datetime(date_str)
            cursor.execute(
                """
                INSERT IGNORE INTO dim_waktu (tanggal, hari, bulan, tahun, kuartal, is_weekend)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    date_obj.date(),
                    date_obj.day_name(),
                    date_obj.month,
                    date_obj.year,
                    (date_obj.month - 1) // 3 + 1,
                    date_obj.dayofweek >= 5,
                ),
            )
        except Exception as e:
            logger.warning(f"Failed to insert date {date_str}: {e}")

    conn.commit()
    logger.info(f"✓ dim_waktu loaded ({len(dates)} unique dates)")


def load_dim_perusahaan(cursor, conn):
    logger.info("Loading dim_perusahaan...")
    try:
        if table_exists(cursor, CLEAN_SCHEMA, "stg_data_saham_tahunan"):
            cursor.execute(
                f"""
                SELECT DISTINCT kode_saham, kategori
                FROM {CLEAN_SCHEMA}.stg_data_saham_tahunan
                WHERE kode_saham IS NOT NULL
                """
            )
            for kode_saham, kategori in cursor.fetchall():
                get_or_create_dim(
                    cursor,
                    conn,
                    "dim_perusahaan",
                    "kode_saham",
                    kode_saham,
                    {
                        "nama_perusahaan": kode_saham,
                        "sektor": "Unknown",
                        "kategori_indeks": kategori or "Unknown",
                    },
                    pk_field="id_perusahaan",
                )
    except Error as e:
        logger.warning(f"Could not load dim_perusahaan from saham tahunan: {e}")

    try:
        cursor.execute(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = %s
              AND table_name LIKE 'stg_%'
              AND table_name NOT LIKE 'stg_data%'
              AND table_name NOT LIKE 'stg_database%'
            """,
            (CLEAN_SCHEMA,),
        )
        stock_tables = [row[0] for row in cursor.fetchall()]
        for table in stock_tables:
            kode_saham = table.replace("stg_", "").upper()
            get_or_create_dim(
                cursor,
                conn,
                "dim_perusahaan",
                "kode_saham",
                kode_saham,
                {
                    "nama_perusahaan": kode_saham,
                    "sektor": "Unknown",
                    "kategori_indeks": "LQ45",
                },
                pk_field="id_perusahaan",
            )
    except Error as e:
        logger.warning(f"Could not load dim_perusahaan from detected stock tables: {e}")

    conn.commit()
    logger.info("✓ dim_perusahaan loaded")


def load_dim_klien(cursor, conn):
    logger.info("Loading dim_klien...")
    try:
        if not table_exists(cursor, CLEAN_SCHEMA, "stg_database_investor_dan_portofolio"):
            return

        cursor.execute(
            f"""
            SELECT DISTINCT id_klien, nama, sektor, tipe_klien, lokasi, email, telepon, loyalitas_score
            FROM {CLEAN_SCHEMA}.stg_database_investor_dan_portofolio
            WHERE id_klien IS NOT NULL
            """
        )
        for row in cursor.fetchall():
            id_klien, nama, sektor, tipe, lokasi, email, telepon, loyalitas = row
            get_or_create_dim(
                cursor,
                conn,
                "dim_klien",
                "id_klien_raw",
                id_klien,
                {
                    "nama": nama or "Unknown",
                    "tipe_klien": tipe or "Unknown",
                    "lokasi": lokasi or "Unknown",
                    "email": email,
                    "telepon": telepon,
                    "loyalitas_score": loyalitas,
                },
                pk_field="id_klien",
            )
        conn.commit()
        logger.info("✓ dim_klien loaded")
    except Error as e:
        logger.error(f"Failed to load dim_klien: {e}")
        raise


def load_dim_politik(cursor, conn):
    logger.info("Loading dim_politik...")
    try:
        if not table_exists(cursor, CLEAN_SCHEMA, "stg_data_politik"):
            return

        cursor.execute(
            f"""
            SELECT DISTINCT tahun, era_politik, stabilitas_index, gdp_growth_pct, inflasi_pct
            FROM {CLEAN_SCHEMA}.stg_data_politik
            WHERE tahun IS NOT NULL
            """
        )
        for row in cursor.fetchall():
            tahun, era, stabilitas, gdp, inflasi = row
            desc = f"Stabilitas: {stabilitas}, GDP Growth: {gdp}%, Inflasi: {inflasi}%"
            get_or_create_dim(
                cursor,
                conn,
                "dim_politik",
                "tahun",
                int(tahun),
                {
                    "era": era or "Unknown",
                    "faktor_politik": f"Stabilitas Index: {stabilitas}",
                    "description": desc,
                },
                pk_field="id_politik",
            )
        conn.commit()
        logger.info("✓ dim_politik loaded")
    except Error as e:
        logger.error(f"Failed to load dim_politik: {e}")
        raise


def load_dim_indeks(cursor, conn):
    logger.info("Loading dim_indeks...")
    indices = [
        ("LQ45", "Indeks 45 saham dengan likuiditas tinggi dan kapitalisasi besar"),
        ("JII", "Jakarta Islamic Index - Indeks saham syariah"),
        ("IHSG", "Indeks Harga Saham Gabungan"),
    ]
    for nama, deskripsi in indices:
        get_or_create_dim(
            cursor,
            conn,
            "dim_indeks",
            "nama_indeks",
            nama,
            {"deskripsi": deskripsi},
            pk_field="id_indeks",
        )
    conn.commit()
    logger.info("✓ dim_indeks loaded")


def load_fact_transaksi(cursor, conn):
    logger.info("Loading fact_transaksi...")
    try:
        if not table_exists(cursor, CLEAN_SCHEMA, "stg_database_transaksi_saham"):
            return

        last_date = get_max_fact_date(cursor, "fact_transaksi")
        logger.info(f"Last loaded transaksi date: {last_date}")

        start_date = None
        if last_date is not None:
            start_date = (pd.to_datetime(last_date) - pd.Timedelta(days=LATE_ARRIVING_DAYS)).date()
            delete_fact_by_date_window(cursor, conn, "fact_transaksi", start_date)

        query = f"""
        INSERT INTO fact_transaksi
        (id_klien, id_perusahaan, id_waktu, tipe_transaksi, jumlah, harga_satuan, total, metode_bayar)
        SELECT
            k.id_klien,
            p.id_perusahaan,
            w.id_waktu,
            s.tipe_transaksi,
            s.jumlah_unit,
            s.harga_satuan,
            s.total_nilai,
            s.metode_bayar
        FROM {CLEAN_SCHEMA}.stg_database_transaksi_saham s
        INNER JOIN dim_klien k ON s.id_klien = k.id_klien_raw
        INNER JOIN dim_waktu w ON s.tanggal = w.tanggal
        CROSS JOIN (SELECT id_perusahaan FROM dim_perusahaan LIMIT 1) p
        WHERE s.id_klien IS NOT NULL
        """
        params = ()
        if start_date is not None:
            query += " AND s.tanggal >= %s"
            params = (start_date,)

        cursor.execute(query, params)
        conn.commit()

        cursor.execute("SELECT COUNT(*) FROM fact_transaksi")
        count = cursor.fetchone()[0]
        logger.info(f"✓ fact_transaksi loaded: {count} rows")

    except Error as e:
        logger.error(f"Failed to load fact_transaksi: {e}")
        raise


def load_fact_investasi(cursor, conn):
    logger.info("Loading fact_investasi...")
    try:
        if not table_exists(cursor, CLEAN_SCHEMA, "stg_data_investasi"):
            return

        last_year = get_max_fact_year(cursor, "fact_investasi")
        logger.info(f"Last loaded investasi year: {last_year}")

        start_year = None
        if last_year is not None:
            start_year = int(last_year) - LATE_ARRIVING_YEARS
            delete_fact_by_year_window(cursor, conn, "fact_investasi", start_year)

        query = f"""
        INSERT INTO fact_investasi
        (id_klien, id_waktu, id_politik, nominal_investasi, return_rate, durasi_bulan, jenis_investasi)
        SELECT
            k.id_klien,
            w.id_waktu,
            pol.id_politik,
            s.nominal_investasi,
            s.return_rate_pct,
            s.durasi_bulan,
            s.jenis_investasi
        FROM {CLEAN_SCHEMA}.stg_data_investasi s
        LEFT JOIN dim_klien k ON s.id_klien = k.id_klien_raw
        LEFT JOIN dim_waktu w ON w.tahun = s.tahun
        LEFT JOIN dim_politik pol ON pol.tahun = s.tahun
        WHERE s.id_klien IS NOT NULL
          AND w.id_waktu IS NOT NULL
        """
        params = ()
        if start_year is not None:
            query += " AND s.tahun >= %s"
            params = (start_year,)

        cursor.execute(query, params)
        conn.commit()

        cursor.execute("SELECT COUNT(*) FROM fact_investasi")
        count = cursor.fetchone()[0]
        logger.info(f"✓ fact_investasi loaded: {count} rows")

    except Error as e:
        logger.error(f"Failed to load fact_investasi: {e}")
        raise


def load_fact_saham_tahunan(cursor, conn):
    logger.info("Loading fact_saham_tahunan...")
    try:
        if not table_exists(cursor, CLEAN_SCHEMA, "stg_data_saham_tahunan"):
            return

        last_year = get_max_fact_year(cursor, "fact_saham_tahunan")
        logger.info(f"Last loaded saham_tahunan year: {last_year}")

        start_year = None
        if last_year is not None:
            start_year = int(last_year) - LATE_ARRIVING_YEARS
            delete_fact_by_year_window(cursor, conn, "fact_saham_tahunan", start_year)

        query = f"""
        INSERT INTO fact_saham_tahunan
        (id_perusahaan, id_waktu, id_indeks, id_politik,
         open, close, harga_high, harga_low, volume, return_tahunan, volatilitas)
        SELECT
            p.id_perusahaan,
            w.id_waktu,
            NULL,
            pol.id_politik,
            s.open,
            s.close,
            s.high,
            s.low,
            s.volume,
            s.return_tahunan_pct,
            s.volatilitas
        FROM {CLEAN_SCHEMA}.stg_data_saham_tahunan s
        LEFT JOIN dim_perusahaan p ON s.kode_saham = p.kode_saham
        LEFT JOIN dim_waktu w ON w.tahun = s.tahun
        LEFT JOIN dim_politik pol ON pol.tahun = s.tahun
        WHERE p.id_perusahaan IS NOT NULL
          AND w.id_waktu IS NOT NULL
        """
        params = ()
        if start_year is not None:
            query += " AND s.tahun >= %s"
            params = (start_year,)

        cursor.execute(query, params)
        conn.commit()

        cursor.execute("SELECT COUNT(*) FROM fact_saham_tahunan")
        count = cursor.fetchone()[0]
        logger.info(f"✓ fact_saham_tahunan loaded: {count} rows")

    except Error as e:
        logger.error(f"Failed to load fact_saham_tahunan: {e}")
        raise


def load_fact_saham_harian(cursor, conn):
    logger.info("Loading fact_saham_harian...")
    try:
        if not table_exists(cursor, CLEAN_SCHEMA, "stg_data_saham_harian"):
            return

        last_date = get_max_fact_date(cursor, "fact_saham_harian")
        logger.info(f"Last loaded saham_harian date: {last_date}")

        start_date = None
        if last_date is not None:
            start_date = (pd.to_datetime(last_date) - pd.Timedelta(days=LATE_ARRIVING_DAYS)).date()
            delete_fact_by_date_window(cursor, conn, "fact_saham_harian", start_date)

        query = f"""
        INSERT INTO fact_saham_harian
        (id_perusahaan, id_waktu, id_indeks, harga_open, harga_high, harga_low, harga_close, volume, return_harian)
        SELECT
            p.id_perusahaan,
            w.id_waktu,
            NULL,
            NULL,
            NULL,
            NULL,
            s.adj_close,
            NULL,
            NULL
        FROM {CLEAN_SCHEMA}.stg_data_saham_harian s
        LEFT JOIN dim_perusahaan p ON s.kode_saham = p.kode_saham
        LEFT JOIN dim_waktu w ON w.tanggal = s.tanggal
        WHERE p.id_perusahaan IS NOT NULL
          AND w.id_waktu IS NOT NULL
        """
        params = ()
        if start_date is not None:
            query += " AND s.tanggal >= %s"
            params = (start_date,)

        cursor.execute(query, params)
        conn.commit()

        cursor.execute("SELECT COUNT(*) FROM fact_saham_harian")
        count = cursor.fetchone()[0]
        logger.info(f"✓ fact_saham_harian loaded: {count} rows")

    except Error as e:
        logger.error(f"Failed to load fact_saham_harian: {e}")
        raise


def load_fact_keuangan_perusahaan(cursor, conn):
    logger.info("Loading fact_keuangan_perusahaan...")
    try:
        if not table_exists(cursor, CLEAN_SCHEMA, "stg_data_keuntungan_perusahaan"):
            return

        last_year = get_max_fact_year(cursor, "fact_keuangan_perusahaan")
        logger.info(f"Last loaded keuangan_perusahaan year: {last_year}")

        start_year = None
        if last_year is not None:
            start_year = int(last_year) - LATE_ARRIVING_YEARS
            delete_fact_by_year_window(cursor, conn, "fact_keuangan_perusahaan", start_year)

        query = f"""
        INSERT INTO fact_keuangan_perusahaan
        (id_perusahaan, id_waktu, id_politik, pendapatan_total, laba_bersih, margin_laba_pct)
        SELECT
            NULL,
            w.id_waktu,
            pol.id_politik,
            s.pendapatan_total,
            s.laba_bersih,
            s.margin_laba_pct
        FROM {CLEAN_SCHEMA}.stg_data_keuntungan_perusahaan s
        LEFT JOIN dim_waktu w ON w.tahun = s.tahun
        LEFT JOIN dim_politik pol ON pol.tahun = s.tahun
        WHERE w.id_waktu IS NOT NULL
        """
        params = ()
        if start_year is not None:
            query += " AND s.tahun >= %s"
            params = (start_year,)

        cursor.execute(query, params)
        conn.commit()

        cursor.execute("SELECT COUNT(*) FROM fact_keuangan_perusahaan")
        count = cursor.fetchone()[0]
        logger.info(f"✓ fact_keuangan_perusahaan loaded: {count} rows")

    except Error as e:
        logger.error(f"Failed to load fact_keuangan_perusahaan: {e}")
        raise


def main():
    conn = None
    cursor = None
    try:
        conn = mysql.connector.connect(**DB_CONFIG)
        cursor = conn.cursor()
        cursor.execute(f"USE {CORE_SCHEMA}")
        logger.info(f"✓ Connected to MySQL (core={CORE_SCHEMA}, cleansing={CLEAN_SCHEMA})")

        load_dim_waktu(cursor, conn)
        load_dim_perusahaan(cursor, conn)
        load_dim_klien(cursor, conn)
        load_dim_politik(cursor, conn)
        load_dim_indeks(cursor, conn)

        load_fact_transaksi(cursor, conn)
        load_fact_investasi(cursor, conn)
        load_fact_saham_tahunan(cursor, conn)
        load_fact_saham_harian(cursor, conn)
        load_fact_keuangan_perusahaan(cursor, conn)

        status["load_dims_facts"] = True
        status["last_run"] = str(datetime.now())
        with open(status_file, "w") as f:
            json.dump(status, f, indent=4)

        logger.info("✓ ALL DIM & FACT TABLES LOADED SUCCESSFULLY")

    except Error as e:
        status["error"] = str(e)
        status["last_run"] = str(datetime.now())
        with open(status_file, "w") as f:
            json.dump(status, f, indent=4)
        logger.error(f"MySQL Error: {e}")
        raise

    finally:
        try:
            if cursor:
                cursor.close()
        finally:
            if conn and conn.is_connected():
                conn.close()
        logger.info("MySQL connection closed")


if __name__ == "__main__":
    main()

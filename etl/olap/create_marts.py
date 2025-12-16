import os
import logging
import mysql.connector
from mysql.connector import Error

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

CORE_CFG = {
    "host": os.getenv("MYSQL_HOST", "mysql_dwh"),
    "port": int(os.getenv("MYSQL_PORT", "3306")),
    "user": os.getenv("MYSQL_USER", "root"),
    "password": os.getenv("MYSQL_PASSWORD", "root"),
    "database": os.getenv("MYSQL_CORE_DB", "dwh_project"),
}

MART_CFG = {
    "host": os.getenv("MYSQL_MART_HOST", "mysql_dwh_mart"),
    "port": int(os.getenv("MYSQL_MART_PORT", "3306")),
    "user": os.getenv("MYSQL_USER", "root"),
    "password": os.getenv("MYSQL_PASSWORD", "root"),
    "database": os.getenv("MYSQL_MART_DB", "dwh_project_mart"),
}

BATCH_SIZE = int(os.getenv("ETL_BATCH_SIZE", "5000"))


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


def recreate_and_load_table(src_cur, tgt_cur, tgt_conn, table_name, select_sql, params=None):
    params = params or ()
    logger.info(f"Building {table_name}...")

    src_cur.execute(select_sql, params)

    columns = [d[0] for d in src_cur.description]
    first_batch = src_cur.fetchmany(BATCH_SIZE)

    tgt_cur.execute(f"DROP TABLE IF EXISTS `{table_name}`")

    sample_row = first_batch[0] if first_batch else None
    ddl = infer_table_ddl(table_name, columns, sample_row)
    tgt_cur.execute(ddl)

    if not first_batch:
        tgt_conn.commit()
        logger.info(f"✓ {table_name} created (0 rows)")
        return 0

    placeholders = ", ".join(["%s"] * len(columns))
    insert_sql = f"INSERT INTO `{table_name}` ({', '.join([f'`{c}`' for c in columns])}) VALUES ({placeholders})"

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

    logger.info(f"✓ {table_name} created ({total} rows)")
    return total


def main():
    core_conn = None
    mart_conn = None
    try:
        logger.info("=" * 60)
        logger.info("CREATING DATA MARTS (source=core mysql_dwh, target=mysql_dwh_mart)")
        logger.info("=" * 60)

        core_conn = connect(CORE_CFG)
        mart_conn = connect(MART_CFG)

        src = core_conn.cursor()
        tgt = mart_conn.cursor()

        q_kinerja = """
        SELECT 
            k.id_klien,
            k.nama,
            k.tipe_klien,
            k.lokasi,
            k.loyalitas_score,
            COALESCE(inv.tahun, tr.tahun) AS tahun,
            COALESCE(inv.jumlah_investasi, 0) AS jumlah_investasi,
            COALESCE(inv.total_nominal_investasi, 0) AS total_nominal_investasi,
            COALESCE(inv.avg_return_rate, 0) AS avg_return_rate,
            COALESCE(inv.min_return_rate, 0) AS min_return_rate,
            COALESCE(inv.max_return_rate, 0) AS max_return_rate,
            COALESCE(tr.jumlah_transaksi, 0) AS jumlah_transaksi,
            COALESCE(tr.total_nilai_transaksi, 0) AS total_nilai_transaksi,
            COALESCE(tr.avg_harga_beli, 0) AS avg_harga_beli
        FROM dim_klien k
        LEFT JOIN (
            SELECT
                i.id_klien,
                YEAR(w.tanggal) AS tahun,
                COUNT(DISTINCT i.id_investasi) AS jumlah_investasi,
                SUM(i.nominal_investasi) AS total_nominal_investasi,
                AVG(i.return_rate) AS avg_return_rate,
                MIN(i.return_rate) AS min_return_rate,
                MAX(i.return_rate) AS max_return_rate
            FROM fact_investasi i
            LEFT JOIN dim_waktu w ON i.id_waktu = w.id_waktu
            GROUP BY i.id_klien, YEAR(w.tanggal)
        ) inv ON k.id_klien = inv.id_klien
        LEFT JOIN (
            SELECT
                t.id_klien,
                YEAR(w.tanggal) AS tahun,
                COUNT(DISTINCT t.id_transaksi) AS jumlah_transaksi,
                SUM(t.total) AS total_nilai_transaksi,
                AVG(t.harga_satuan) AS avg_harga_beli
            FROM fact_transaksi t
            LEFT JOIN dim_waktu w ON t.id_waktu = w.id_waktu
            GROUP BY t.id_klien, YEAR(w.tanggal)
        ) tr ON k.id_klien = tr.id_klien
           AND (inv.tahun IS NULL OR tr.tahun = inv.tahun)
        """

        q_vol = """
        SELECT 
            p.id_perusahaan,
            p.kode_saham,
            p.nama_perusahaan,
            p.sektor,
            p.kategori_indeks,
            ind.nama_indeks,
            YEAR(w.tanggal) AS tahun,
            AVG(st.open) AS avg_harga_open,
            AVG(st.close) AS avg_harga_close,
            SUM(st.volume) AS total_volume,
            AVG(st.return_tahunan) AS avg_return_tahunan,
            AVG(st.volatilitas) AS avg_volatilitas
        FROM dim_perusahaan p
        LEFT JOIN fact_saham_tahunan st ON p.id_perusahaan = st.id_perusahaan
        LEFT JOIN dim_waktu w ON st.id_waktu = w.id_waktu
        LEFT JOIN dim_indeks ind ON st.id_indeks = ind.id_indeks
        GROUP BY 
            p.id_perusahaan, p.kode_saham, p.nama_perusahaan, 
            p.sektor, p.kategori_indeks, ind.nama_indeks, YEAR(w.tanggal)
        """

        q_harian = """
        SELECT 
            p.kode_saham,
            p.nama_perusahaan,
            ind.nama_indeks,
            w.tanggal,
            w.tahun,
            w.bulan,
            sh.harga_open,
            sh.harga_close,
            sh.harga_high,
            sh.harga_low,
            sh.volume,
            sh.return_harian
        FROM fact_saham_harian sh
        LEFT JOIN dim_perusahaan p ON sh.id_perusahaan = p.id_perusahaan
        LEFT JOIN dim_waktu w ON sh.id_waktu = w.id_waktu
        LEFT JOIN dim_indeks ind ON sh.id_indeks = ind.id_indeks
        WHERE sh.harga_close IS NOT NULL
        """

        q_politik = """
        SELECT 
            pol.id_politik,
            pol.tahun,
            pol.era,
            pol.faktor_politik,
            pol.description,
            kp.avg_laba_bersih,
            kp.avg_margin_laba,
            kp.total_pendapatan,
            kp.total_pengeluaran,
            st.avg_return_saham_tahunan,
            st.avg_volatilitas_saham,
            inv.jumlah_investasi,
            inv.total_nominal_investasi,
            inv.avg_return_investasi
        FROM dim_politik pol
        LEFT JOIN (
            SELECT
                id_politik,
                AVG(laba_bersih) AS avg_laba_bersih,
                AVG(margin_laba_pct) AS avg_margin_laba,
                SUM(pendapatan_total) AS total_pendapatan,
                SUM(pengeluaran_total) AS total_pengeluaran
            FROM fact_keuangan_perusahaan
            WHERE id_politik IS NOT NULL
            GROUP BY id_politik
        ) kp ON pol.id_politik = kp.id_politik
        LEFT JOIN (
            SELECT
                id_politik,
                AVG(return_tahunan) AS avg_return_saham_tahunan,
                AVG(volatilitas) AS avg_volatilitas_saham
            FROM fact_saham_tahunan
            WHERE id_politik IS NOT NULL
            GROUP BY id_politik
        ) st ON pol.id_politik = st.id_politik
        LEFT JOIN (
            SELECT
                id_politik,
                COUNT(*) AS jumlah_investasi,
                SUM(nominal_investasi) AS total_nominal_investasi,
                AVG(return_rate) AS avg_return_investasi
            FROM fact_investasi
            WHERE id_politik IS NOT NULL
            GROUP BY id_politik
        ) inv ON pol.id_politik = inv.id_politik
        """

        counts = {}
        counts["mart_kinerja_klien"] = recreate_and_load_table(src, tgt, mart_conn, "mart_kinerja_klien", q_kinerja)
        counts["mart_volatilitas_saham"] = recreate_and_load_table(src, tgt, mart_conn, "mart_volatilitas_saham", q_vol)
        counts["mart_saham_harian"] = recreate_and_load_table(src, tgt, mart_conn, "mart_saham_harian", q_harian)
        counts["mart_dampak_politik"] = recreate_and_load_table(src, tgt, mart_conn, "mart_dampak_politik", q_politik)

        logger.info("=" * 60)
        for k, v in counts.items():
            logger.info(f"{k:30} - {v:>8} rows")
        logger.info("=" * 60)
        logger.info("✓ ALL DATA MARTS CREATED")
        logger.info("=" * 60)

        src.close()
        tgt.close()

    except Error as e:
        logger.error(f"Failed to create data marts: {e}")
        raise
    finally:
        try:
            if core_conn and core_conn.is_connected():
                core_conn.close()
        finally:
            if mart_conn and mart_conn.is_connected():
                mart_conn.close()


if __name__ == "__main__":
    main()

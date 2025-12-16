import os
import pandas as pd
import logging
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parents[2]
BRONZE_DIR = BASE_DIR / "data_lake" / "bronze"
SILVER_DIR = BASE_DIR / "data_lake" / "silver"
FAILED_DIR = BASE_DIR / "data_lake" / "failed_rows"

os.makedirs(SILVER_DIR, exist_ok=True)
os.makedirs(FAILED_DIR, exist_ok=True)

SAHAM_COLUMNS = ["tanggal", "open", "high", "low", "close", "adj_close", "volume"]

SCHEMA = {
    "Database_Investor_dan_Portofolio.csv": [
        "id_klien", "nama", "sektor", "tipe_klien", "lokasi", "email", "telepon",
        "loyalitas_score", "tahun_bergabung", "tanggal"
    ],
    "Database_Transaksi_Saham.csv": [
        "id_transaksi", "tanggal", "id_klien", "tipe_transaksi",
        "jumlah_unit", "harga_satuan", "total_nilai", "margin_pct", "metode_bayar"
    ],
    "Data_Investasi.csv": [
        "id_investasi", "tahun", "id_klien", "nominal_investasi",
        "return_rate_pct", "durasi_bulan", "jenis_investasi", "tanggal"
    ]
}

def normalize(df):
    df.columns = (
        df.columns.str.strip().str.lower()
        .str.replace(" ", "_").str.replace("-", "_")
        .str.replace("[^a-zA-Z0-9_]", "", regex=True)
    )
    return df

def auto_fix_dates(df):
    if "tanggal" in df.columns:
        df["tanggal"] = pd.to_datetime(df["tanggal"], errors="coerce")
    elif "date" in df.columns:
        df = df.rename(columns={"date": "tanggal"})
        df["tanggal"] = pd.to_datetime(df["tanggal"], errors="coerce")
    elif "tahun" in df.columns:
        df["tanggal"] = pd.to_datetime(df["tahun"].astype(str) + "-01-01", errors="coerce")
    return df

def enforce_schema(df, filename):
    if filename in SCHEMA:
        required = SCHEMA[filename]
    elif len(filename.replace(".csv", "")) <= 5:
        required = SAHAM_COLUMNS
    else:
        required = df.columns.tolist()

    for col in required:
        if col not in df.columns:
            df[col] = pd.NA

    df = df[required]
    return df

def safe_save(df, file):
    out_path = SILVER_DIR / file
    df.to_csv(out_path, index=False)
    logger.info(f"✓ Saved {file} → silver")

def main():
    if not BRONZE_DIR.exists():
        raise FileNotFoundError(f"BRONZE_DIR tidak ditemukan: {BRONZE_DIR}")

    files = [f.name for f in BRONZE_DIR.glob("*.csv")]
    logger.info(f"Found {len(files)} CSV files in bronze")

    harian_list = []

    for file in files:
        path = BRONZE_DIR / file
        try:
            df = pd.read_csv(path)
            df = normalize(df)
            df = auto_fix_dates(df)
            df = enforce_schema(df, file)

            base_name = file.replace(".csv", "")
            if len(base_name) <= 5:
                kode = base_name.upper()
                if "kode_saham" not in df.columns:
                    df["kode_saham"] = kode

                if "tanggal" in df.columns and "adj_close" in df.columns:
                    tmp = df[["tanggal", "adj_close", "kode_saham"]].copy()
                    harian_list.append(tmp)

            safe_save(df, file)
        except Exception as e:
            logger.error(f"Failed {file}: {e}")
            try:
                raw_df = pd.read_csv(path)
                raw_df.to_csv(FAILED_DIR / f"FAILED_{file}", index=False)
            except Exception:
                pass

    if harian_list:
        df_harian = pd.concat(harian_list, ignore_index=True)
        df_harian = df_harian[["tanggal", "kode_saham", "adj_close"]]
        out_path = SILVER_DIR / "Data_Saham_Harian.csv"
        df_harian.to_csv(out_path, index=False)
        logger.info(f"✓ Built Data_Saham_Harian.csv → {len(df_harian)} rows")

    logger.info("All files transformed successfully")

if __name__ == "__main__":
    main()

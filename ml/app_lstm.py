# ml/app_lstm.py
import os
import json
import re
import pandas as pd
import streamlit as st

try:
    import mysql.connector
    MYSQL_CONNECTOR_AVAILABLE = True
except Exception:
    MYSQL_CONNECTOR_AVAILABLE = False

# =========================
# UI setup
# =========================
st.set_page_config(page_title="BI Models Dashboard (LSTM Forecast)", layout="wide")
st.markdown(
    """
<style>
.block-container { padding-top: 1.25rem; padding-bottom: 2rem; max-width: 1200px; }
h1, h2, h3 { letter-spacing: -0.02em; }
[data-testid="stMetricValue"] { font-size: 1.6rem; }
[data-testid="stMetricLabel"] { font-size: 0.9rem; opacity: 0.85; }
hr { margin: 1rem 0; }
div[data-testid="stDataFrame"] { border: 1px solid rgba(49, 51, 63, 0.12); border-radius: 10px; }
</style>
""",
    unsafe_allow_html=True,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
MODELS_DIR = os.path.join(BASE_DIR, "models")

FORECAST_CSV = os.path.join(DATA_DIR, "forecast_lstm.csv")
LSTM_METRICS = os.path.join(MODELS_DIR, "lstm_close_metrics.json")
FORECAST_METRICS = os.path.join(MODELS_DIR, "forecast_lstm_metrics.json")

# =========================
# DB config (MART)
# =========================
# Di dalam container, ENV dari docker-compose sudah:
#   MYSQL_HOST=mysql_mart, MYSQL_PORT=3306, USER=bi_reader, DB=dwh_project_mart
DB = {
    "host": os.getenv("MYSQL_HOST", "mysql_mart"),
    "port": int(os.getenv("MYSQL_PORT", "3306")),
    "user": os.getenv("MYSQL_USER", "bi_reader"),
    "password": os.getenv("MYSQL_PASSWORD", "bi_read_pass"),
    "database": os.getenv("MYSQL_DB", "dwh_project_mart"),
}

MART_TABLE = os.getenv("MART_TABLE", "mart_saham_harian")
CLOSE_CANDIDATES = ["harga_close", "close", "adj_close", "avg_close"]


# =========================
# Helpers
# =========================
def safe_exists(path: str) -> bool:
    return bool(path) and os.path.exists(path) and os.path.isfile(path)


def normalize_cols(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [str(c).strip().lower() for c in df.columns]
    return df


def fmt_int(x) -> str:
    try:
        return f"{int(x):,}"
    except Exception:
        return "0"


@st.cache_data(show_spinner=False)
def load_metrics(path: str) -> dict:
    if safe_exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def _validate_table_name(name: str) -> str:
    name = str(name).strip()
    if not re.match(r"^[a-zA-Z0-9_]+$", name):
        raise ValueError("Nama tabel tidak valid. Hanya boleh huruf/angka/underscore.")
    return name


def connect_mysql():
    if not MYSQL_CONNECTOR_AVAILABLE:
        raise RuntimeError("Install mysql-connector-python untuk koneksi MySQL.")
    # timeout kecil supaya kalau ada masalah koneksi, nggak nge-hang lama
    return mysql.connector.connect(
        host=DB["host"],
        port=DB["port"],
        user=DB["user"],
        password=DB["password"],
        database=DB["database"],
        connection_timeout=5,
    )


@st.cache_data(show_spinner=False, ttl=120)
def detect_close_col(table: str) -> str:
    table = _validate_table_name(table)
    conn = connect_mysql()
    try:
        cur = conn.cursor()
        cur.execute(f"SHOW COLUMNS FROM `{table}`")
        cols = [r[0].strip().lower() for r in cur.fetchall()]
        for cand in CLOSE_CANDIDATES:
            if cand in cols:
                return cand
        raise ValueError(f"Kolom close tidak ketemu di {table}. Kolom ada: {cols}")
    finally:
        conn.close()


@st.cache_data(show_spinner=False, ttl=120)
def fetch_saham_harian_for_kode(kode: str, tail_n: int = 180) -> pd.DataFrame:
    """
    Ambil actual dari mart_saham_harian untuk 1 kode saham.
    Dipanggil HANYA kalau user minta (checkbox + tombol).
    """
    table = _validate_table_name(MART_TABLE)
    close_col = detect_close_col(table)

    kode = str(kode).upper().strip()

    conn = connect_mysql()
    try:
        cur = conn.cursor()
        q = f"""
        SELECT tanggal, kode_saham, `{close_col}` AS harga_close
        FROM `{table}`
        WHERE UPPER(kode_saham) = %s
        ORDER BY tanggal
        """
        cur.execute(q, (kode,))
        rows = cur.fetchall()
        df = pd.DataFrame(rows, columns=["tanggal", "kode_saham", "harga_close"])
    finally:
        conn.close()

    df = normalize_cols(df)
    if df.empty:
        return df

    df["tanggal"] = pd.to_datetime(df["tanggal"], errors="coerce")
    df["harga_close"] = pd.to_numeric(df["harga_close"], errors="coerce")
    df = df.dropna(subset=["tanggal", "harga_close"])
    return df.tail(int(tail_n)).reset_index(drop=True)


@st.cache_data(show_spinner=False, ttl=120)
def load_forecast_csv() -> pd.DataFrame:
    if not safe_exists(FORECAST_CSV):
        return pd.DataFrame()
    df = normalize_cols(pd.read_csv(FORECAST_CSV))
    if df.empty:
        return df

    if "kode_saham" in df.columns:
        df["kode_saham"] = df["kode_saham"].astype(str).str.upper()
    if "tanggal" in df.columns:
        df["tanggal"] = pd.to_datetime(df["tanggal"], errors="coerce")
    if "pred_harga_close" in df.columns:
        df["pred_harga_close"] = pd.to_numeric(df["pred_harga_close"], errors="coerce")

    df = df.dropna(subset=["kode_saham", "tanggal", "pred_harga_close"]).sort_values(
        ["kode_saham", "tanggal"]
    )
    return df


# =========================
# UI
# =========================
st.title("Business Intelligence Forecast (LSTM)")
st.caption("Forecast LSTM dari CSV; actual (opsional) dari MySQL MART untuk pembanding.")

with st.sidebar.expander("Koneksi", expanded=False):
    st.write(f"Host: `{DB['host']}`")
    st.write(f"DB: `{DB['database']}`")
    st.write(f"Port: `{DB['port']}`")
    st.write(f"User: `{DB['user']}`")
    st.write(f"Actual table: `{MART_TABLE}`")
    st.write(f"Forecast CSV: `{FORECAST_CSV}`")

with st.sidebar.expander("Metrics (opsional)", expanded=False):
    st.json(
        load_metrics(LSTM_METRICS)
        if safe_exists(LSTM_METRICS)
        else {"info": "lstm_close_metrics.json belum ada"}
    )
    st.json(
        load_metrics(FORECAST_METRICS)
        if safe_exists(FORECAST_METRICS)
        else {"info": "forecast_lstm_metrics.json belum ada"}
    )

# --- load forecast (hanya dari CSV, tidak pakai DB) ---
fc = load_forecast_csv()
if fc.empty:
    st.error("forecast_lstm.csv tidak ada / kosong.")
    st.stop()

required_fc = {"kode_saham", "tanggal", "pred_harga_close"}
if not required_fc.issubset(set(fc.columns)):
    st.error(f"Kolom forecast tidak sesuai. Wajib: {sorted(required_fc)} | Ada: {fc.columns.tolist()}")
    st.stop()

kode_list = sorted(fc["kode_saham"].unique().tolist())
kode = st.selectbox("Pilih kode saham", kode_list)

dfk = fc[fc["kode_saham"] == kode].sort_values("tanggal")

c1, c2, c3 = st.columns(3)
c1.metric("Rows forecast", fmt_int(len(dfk)))
c2.metric("Tanggal awal", dfk["tanggal"].min().strftime("%Y-%m-%d") if len(dfk) else "-")
c3.metric("Tanggal akhir", dfk["tanggal"].max().strftime("%Y-%m-%d") if len(dfk) else "-")

st.divider()

# Default: JANGAN langsung call DB
show_actual = st.checkbox(f"Tampilkan actual dari {MART_TABLE} (MySQL MART)", value=False)

if show_actual:
    if st.button("Muat actual dari database"):
        try:
            actual = fetch_saham_harian_for_kode(kode, tail_n=180)
        except Exception as e:
            actual = pd.DataFrame()
            st.warning(f"Gagal load actual: {e}")

        if not actual.empty:
            merged = (
                pd.merge(
                    actual[["tanggal", "harga_close"]].rename(columns={"harga_close": "actual_close"}),
                    dfk[["tanggal", "pred_harga_close"]],
                    on="tanggal",
                    how="outer",
                )
                .sort_values("tanggal")
                .set_index("tanggal")
            )
            st.markdown("### Grafik Actual vs Forecast")
            st.line_chart(merged[["actual_close", "pred_harga_close"]])
        else:
            st.info("Actual tidak tersedia untuk kode ini atau tabel mart kosong.")

st.markdown("### Grafik Forecast (Prediksi Close)")
st.line_chart(dfk.set_index("tanggal")[["pred_harga_close"]])

st.markdown("### Tabel Forecast")
cols_show = ["kode_saham", "tanggal", "pred_harga_close"]
for extra in ["horizon", "model_name", "generated_at"]:
    if extra in dfk.columns:
        cols_show.append(extra)

st.dataframe(dfk[cols_show], use_container_width=True, hide_index=True)

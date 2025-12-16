# ml/app_rf.py
import os
import json
import re
import joblib
import pandas as pd
import streamlit as st

try:
    from sqlalchemy import create_engine, text
    SQLALCHEMY_AVAILABLE = True
except Exception:
    SQLALCHEMY_AVAILABLE = False

try:
    import mysql.connector
    MYSQL_CONNECTOR_AVAILABLE = True
except Exception:
    MYSQL_CONNECTOR_AVAILABLE = False


# =========================
# UI config
# =========================
st.set_page_config(page_title="BI Models Dashboard (RF)", layout="wide")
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
MODELS_DIR = os.path.join(BASE_DIR, "models")

MODEL_LOYAL = os.path.join(MODELS_DIR, "client_loyalty_model.pkl")
MODEL_VOL = os.path.join(MODELS_DIR, "volatility_model.pkl")

METRICS_LOYAL = os.path.join(MODELS_DIR, "client_loyalty_metrics.json")
METRICS_VOL = os.path.join(MODELS_DIR, "volatility_metrics.json")

# =========================
# DB config (MART)
# =========================
DB_CONFIG = {
    "host": os.getenv("MYSQL_HOST", "mysql_mart"),  # docker service name
    "port": int(os.getenv("MYSQL_PORT", "3306")),
    "user": os.getenv("MYSQL_USER", "bi_reader"),
    "password": os.getenv("MYSQL_PASSWORD", "bi_read_pass"),
    "database": os.getenv("MYSQL_DB", "dwh_project_mart"),
}

MART_KINERJA_TABLE = os.getenv("MART_KINERJA_TABLE", "mart_kinerja_klien")
MART_VOL_TABLE = os.getenv("MART_VOL_TABLE", "mart_volatilitas_saham")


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


def fmt_float(x, nd=3) -> str:
    try:
        return f"{float(x):.{nd}f}"
    except Exception:
        return f"{0:.{nd}f}"


def norm_str(s) -> str:
    return str(s).strip().lower()


def _validate_table_name(name: str) -> str:
    name = str(name).strip()
    if not re.match(r"^[a-zA-Z0-9_]+$", name):
        raise ValueError("Nama tabel tidak valid. Hanya boleh huruf/angka/underscore.")
    return name


# =========================
# DB connection
# =========================
@st.cache_resource(show_spinner=False)
def get_engine_or_conn():
    """
    Prefer SQLAlchemy engine if available (and mysql-connector installed),
    otherwise fallback to mysql.connector connection.
    """
    if SQLALCHEMY_AVAILABLE and MYSQL_CONNECTOR_AVAILABLE:
        uri = (
            f"mysql+mysqlconnector://{DB_CONFIG['user']}:{DB_CONFIG['password']}"
            f"@{DB_CONFIG['host']}:{DB_CONFIG['port']}/{DB_CONFIG['database']}"
        )
        engine = create_engine(uri, pool_pre_ping=True)
        return ("engine", engine)

    if not MYSQL_CONNECTOR_AVAILABLE:
        raise RuntimeError("Install mysql-connector-python (dan opsional sqlalchemy).")

    conn = mysql.connector.connect(
        host=DB_CONFIG["host"],
        port=DB_CONFIG["port"],
        user=DB_CONFIG["user"],
        password=DB_CONFIG["password"],
        database=DB_CONFIG["database"],
    )
    return ("conn", conn)


@st.cache_data(show_spinner=False, ttl=120)
def load_df(query: str) -> pd.DataFrame:
    kind, obj = get_engine_or_conn()
    if kind == "engine":
        with obj.connect() as c:
            return pd.read_sql(text(query), c)
    return pd.read_sql(query, obj)


# =========================
# Model + metrics loader
# =========================
@st.cache_resource(show_spinner=False)
def load_model(path: str):
    if not safe_exists(path):
        raise FileNotFoundError(f"Model file tidak ditemukan: {path}")
    return joblib.load(path)


@st.cache_data(show_spinner=False)
def load_metrics(path: str) -> dict:
    if safe_exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


# =========================
# MART fetchers
# =========================
@st.cache_data(show_spinner=False, ttl=120)
def fetch_kinerja_klien() -> pd.DataFrame:
    table = _validate_table_name(MART_KINERJA_TABLE)
    return normalize_cols(load_df(f"SELECT * FROM `{table}`"))


@st.cache_data(show_spinner=False, ttl=120)
def fetch_volatilitas_saham() -> pd.DataFrame:
    table = _validate_table_name(MART_VOL_TABLE)
    return normalize_cols(load_df(f"SELECT * FROM `{table}`"))


# =========================
# UI
# =========================
st.title("Business Intelligence Models (RF)")
st.caption("Prediksi Loyalitas Klien & Prediksi Volatilitas Saham (RandomForest) dari MySQL MART.")

with st.sidebar.expander("Koneksi", expanded=False):
    st.write(f"Host: `{DB_CONFIG['host']}`")
    st.write(f"DB: `{DB_CONFIG['database']}`")
    st.write(f"Port: `{DB_CONFIG['port']}`")
    st.write(f"User: `{DB_CONFIG['user']}`")
    st.write(f"Mart kinerja: `{MART_KINERJA_TABLE}`")
    st.write(f"Mart volatilitas: `{MART_VOL_TABLE}`")

st.sidebar.markdown("### Navigasi")
page = st.sidebar.radio("Halaman", ("Ringkasan", "Prediksi Loyalitas Klien", "Prediksi Volatilitas Saham"))

st.sidebar.markdown("### Pengaturan Loyalitas")
only_investor = st.sidebar.checkbox("Hanya Investor (konsisten training)", value=True)

metrics_loyal = load_metrics(METRICS_LOYAL)
metrics_vol = load_metrics(METRICS_VOL)

if page == "Ringkasan":
    c1, c2 = st.columns(2)
    with c1:
        st.subheader("Loyalitas (RF)")
        st.json(metrics_loyal if metrics_loyal else {"info": "metrics loyalitas belum ada"})
    with c2:
        st.subheader("Volatilitas (RF)")
        st.json(metrics_vol if metrics_vol else {"info": "metrics volatilitas belum ada"})
    st.divider()

    k, v = st.columns(2, vertical_alignment="top")
    with k:
        st.subheader(f"Preview {MART_KINERJA_TABLE}")
        try:
            dfk = fetch_kinerja_klien()
            st.dataframe(dfk.head(50), use_container_width=True)
        except Exception as e:
            st.error(f"Gagal load {MART_KINERJA_TABLE}: {e}")

    with v:
        st.subheader(f"Preview {MART_VOL_TABLE}")
        try:
            dfv = fetch_volatilitas_saham()
            st.dataframe(dfv.head(50), use_container_width=True)
        except Exception as e:
            st.error(f"Gagal load {MART_VOL_TABLE}: {e}")

    st.stop()


# =========================
# Loyalty prediction
# =========================
if page == "Prediksi Loyalitas Klien":
    st.subheader("Prediksi Loyalitas Klien (RF)")
    st.caption("Mode: pilih dari data mart (tanpa input manual).")

    try:
        df_loyal = fetch_kinerja_klien()
    except Exception as e:
        st.error(f"Gagal load {MART_KINERJA_TABLE}: {e}")
        st.stop()

    if df_loyal.empty:
        st.error(f"{MART_KINERJA_TABLE} kosong.")
        st.stop()

    if only_investor and "tipe_klien" in df_loyal.columns:
        df_loyal["tipe_klien"] = df_loyal["tipe_klien"].astype(str)
        df_loyal = df_loyal[df_loyal["tipe_klien"].apply(norm_str) == "investor"].copy()

    # Pastikan fitur sesuai training kamu.
    # Kalau nama kolom mart kamu beda, samakan di create_marts atau mapping di sini.
    need = [
        "nama", "lokasi", "tahun",
        "jumlah_investasi", "total_nominal_investasi",
        "avg_return_rate", "min_return_rate", "max_return_rate",
        "jumlah_transaksi", "total_nilai_transaksi", "avg_harga_beli",
    ]
    missing = [c for c in need if c not in df_loyal.columns]
    if missing:
        st.error(f"Kolom fitur tidak lengkap di {MART_KINERJA_TABLE}: {missing}")
        st.stop()

    try:
        model_loyal = load_model(MODEL_LOYAL)
    except Exception as e:
        st.error(f"Gagal load model loyalitas: {e}")
        st.stop()

    df_loyal["tahun"] = pd.to_numeric(df_loyal["tahun"], errors="coerce")
    df_loyal = df_loyal.dropna(subset=["nama", "lokasi", "tahun"]).copy()

    nama_list = sorted(df_loyal["nama"].dropna().astype(str).unique().tolist())
    if not nama_list:
        st.error("Tidak ada nama klien yang valid.")
        st.stop()

    left, right = st.columns([1.15, 0.85], vertical_alignment="top")
    with left:
        selected_name = st.selectbox("Nama klien", nama_list)
        df_client = df_loyal[df_loyal["nama"].astype(str) == str(selected_name)].copy()
        if df_client.empty:
            st.warning("Data klien tidak ditemukan.")
            st.stop()

        df_client = df_client.sort_values("tahun")
        tahun_list = sorted(df_client["tahun"].dropna().unique().tolist())
        selected_year = st.selectbox("Tahun", tahun_list) if tahun_list else None
        row = df_client[df_client["tahun"] == selected_year].iloc[0] if selected_year is not None else df_client.iloc[-1]

        cols_show = [
            "id_klien", "nama", "tipe_klien", "lokasi", "tahun",
            "jumlah_investasi", "total_nominal_investasi",
            "avg_return_rate", "min_return_rate", "max_return_rate",
            "jumlah_transaksi", "total_nilai_transaksi", "avg_harga_beli",
            "loyalitas_score",
        ]
        cols_show = [c for c in cols_show if c in df_loyal.columns]
        st.dataframe(row[cols_show].to_frame().T, use_container_width=True, hide_index=True)

    with right:
        st.markdown("### Prediksi")
        input_data = pd.DataFrame([{
            "tahun": float(row["tahun"]) if pd.notna(row["tahun"]) else 0.0,
            "jumlah_investasi": float(row["jumlah_investasi"]) if pd.notna(row["jumlah_investasi"]) else 0.0,
            "total_nominal_investasi": float(row["total_nominal_investasi"]) if pd.notna(row["total_nominal_investasi"]) else 0.0,
            "avg_return_rate": float(row["avg_return_rate"]) if pd.notna(row["avg_return_rate"]) else 0.0,
            "min_return_rate": float(row["min_return_rate"]) if pd.notna(row["min_return_rate"]) else 0.0,
            "max_return_rate": float(row["max_return_rate"]) if pd.notna(row["max_return_rate"]) else 0.0,
            "jumlah_transaksi": float(row["jumlah_transaksi"]) if pd.notna(row["jumlah_transaksi"]) else 0.0,
            "total_nilai_transaksi": float(row["total_nilai_transaksi"]) if pd.notna(row["total_nilai_transaksi"]) else 0.0,
            "avg_harga_beli": float(row["avg_harga_beli"]) if pd.notna(row["avg_harga_beli"]) else 0.0,
            "lokasi": row["lokasi"],
        }])

        if st.button("Jalankan prediksi", use_container_width=True):
            try:
                proba = model_loyal.predict_proba(input_data)[0]
                pred = int(model_loyal.predict(input_data)[0])
                st.metric("Kategori", "Loyalitas Tinggi" if pred == 1 else "Loyalitas Rendah")
                c1, c2 = st.columns(2)
                c1.metric("Probabilitas kelas 0", fmt_float(proba[0], 3))
                c2.metric("Probabilitas kelas 1", fmt_float(proba[1], 3))
            except Exception as e:
                st.error(f"Gagal prediksi loyalitas: {e}")

    st.stop()


# =========================
# Volatility prediction
# =========================
if page == "Prediksi Volatilitas Saham":
    st.subheader("Prediksi Volatilitas Saham (RF)")
    st.caption("Mode: pilih dari data mart (tanpa input manual).")

    try:
        df_vol = fetch_volatilitas_saham()
    except Exception as e:
        st.error(f"Gagal load {MART_VOL_TABLE}: {e}")
        st.stop()

    if df_vol.empty:
        st.error(f"{MART_VOL_TABLE} kosong.")
        st.stop()

    need = [
        "kode_saham", "sektor", "kategori_indeks", "tahun",
        "avg_harga_open", "avg_harga_close", "total_volume", "avg_return_tahunan",
    ]
    missing = [c for c in need if c not in df_vol.columns]
    if missing:
        st.error(f"Kolom fitur tidak lengkap di {MART_VOL_TABLE}: {missing}")
        st.stop()

    try:
        model_vol = load_model(MODEL_VOL)
    except Exception as e:
        st.error(f"Gagal load model volatilitas: {e}")
        st.stop()

    df_vol["tahun"] = pd.to_numeric(df_vol["tahun"], errors="coerce")
    df_vol = df_vol.dropna(subset=["kode_saham", "sektor", "kategori_indeks", "tahun"]).copy()

    kode_list = sorted(df_vol["kode_saham"].dropna().astype(str).unique().tolist())
    if not kode_list:
        st.error("Tidak ada kode_saham yang valid.")
        st.stop()

    left, right = st.columns([1.15, 0.85], vertical_alignment="top")
    with left:
        selected_kode = st.selectbox("Kode saham", kode_list)
        df_saham = df_vol[df_vol["kode_saham"].astype(str) == str(selected_kode)].copy()
        if df_saham.empty:
            st.warning("Data saham tidak ditemukan.")
            st.stop()

        df_saham = df_saham.sort_values("tahun")
        tahun_list = sorted(df_saham["tahun"].dropna().unique().tolist())
        selected_year = st.selectbox("Tahun", tahun_list) if tahun_list else None
        row = df_saham[df_saham["tahun"] == selected_year].iloc[0] if selected_year is not None else df_saham.iloc[-1]

        cols_show = [
            "kode_saham", "nama_perusahaan", "sektor", "kategori_indeks",
            "tahun", "avg_harga_open", "avg_harga_close",
            "total_volume", "avg_return_tahunan", "avg_volatilitas",
        ]
        cols_show = [c for c in cols_show if c in df_vol.columns]
        st.dataframe(row[cols_show].to_frame().T, use_container_width=True, hide_index=True)

    with right:
        st.markdown("### Prediksi")
        input_data = pd.DataFrame([{
            "avg_harga_open": float(row["avg_harga_open"]) if pd.notna(row["avg_harga_open"]) else 0.0,
            "avg_harga_close": float(row["avg_harga_close"]) if pd.notna(row["avg_harga_close"]) else 0.0,
            "total_volume": float(row["total_volume"]) if pd.notna(row["total_volume"]) else 0.0,
            "avg_return_tahunan": float(row["avg_return_tahunan"]) if pd.notna(row["avg_return_tahunan"]) else 0.0,
            "tahun": float(row["tahun"]) if pd.notna(row["tahun"]) else 0.0,
            "kode_saham": str(row["kode_saham"]),
            "sektor": str(row["sektor"]),
            "kategori_indeks": str(row["kategori_indeks"]),
        }])

        if st.button("Jalankan prediksi", use_container_width=True):
            try:
                proba = model_vol.predict_proba(input_data)[0]
                pred = int(model_vol.predict(input_data)[0])
                st.metric("Kategori", "Volatilitas Tinggi" if pred == 1 else "Volatilitas Rendah")
                c1, c2 = st.columns(2)
                c1.metric("Probabilitas kelas 0", fmt_float(proba[0], 3))
                c2.metric("Probabilitas kelas 1", fmt_float(proba[1], 3))
            except Exception as e:
                st.error(f"Gagal prediksi volatilitas: {e}")

    st.stop()

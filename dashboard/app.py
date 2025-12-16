import os
import streamlit as st
import pandas as pd

try:
    from sqlalchemy import create_engine, text
    SQLALCHEMY_AVAILABLE = True
except Exception:
    SQLALCHEMY_AVAILABLE = False

try:
    import mysql.connector
except Exception:
    mysql = None

st.set_page_config(page_title="DWH OLAP Dashboard", layout="wide")

st.markdown("""
<style>
.block-container { padding-top: 1.25rem; padding-bottom: 2rem; }
h1, h2, h3 { letter-spacing: -0.02em; }
[data-testid="stMetricValue"] { font-size: 1.6rem; }
[data-testid="stMetricLabel"] { font-size: 0.9rem; opacity: 0.85; }
hr { margin: 1rem 0; }
</style>
""", unsafe_allow_html=True)


# --------------------------------------------------------------------------------------
# DB Config (OLAP!)
# - Streamlit container pakai service name di docker network:
#   mysql_dwh_olap, db: dwh_project_olap
# - Bisa dioverride via environment variables
# --------------------------------------------------------------------------------------
DB_CONFIG = {
    "host": os.getenv("MYSQL_HOST", "mysql_dwh_olap"),
    "port": int(os.getenv("MYSQL_PORT", "3306")),
    "user": os.getenv("MYSQL_USER", "root"),
    "password": os.getenv("MYSQL_PASSWORD", "root"),
    "database": os.getenv("MYSQL_DB", "dwh_project_olap"),
}


@st.cache_resource(show_spinner=False)
def get_engine_or_conn():
    """
    Return SQLAlchemy engine if available, else mysql.connector connection.
    Cached as resource.
    """
    if SQLALCHEMY_AVAILABLE:
        # mysql+mysqlconnector requires mysql-connector-python installed (kamu sudah pakai mysql.connector)
        uri = (
            f"mysql+mysqlconnector://{DB_CONFIG['user']}:{DB_CONFIG['password']}"
            f"@{DB_CONFIG['host']}:{DB_CONFIG['port']}/{DB_CONFIG['database']}"
        )
        engine = create_engine(uri, pool_pre_ping=True)
        return ("engine", engine)

    # Fallback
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
    """
    Cached query -> DataFrame.
    ttl biar UI responsif dan ga nembak DB terus.
    """
    kind, obj = get_engine_or_conn()
    if kind == "engine":
        with obj.connect() as c:
            return pd.read_sql(text(query), c)
    else:
        return pd.read_sql(query, obj)


def fmt_int(x) -> str:
    try:
        return f"{int(x):,}"
    except Exception:
        return "0"


def fmt_money(x) -> str:
    try:
        return f"{float(x):,.0f}"
    except Exception:
        return "0"


def fmt_float(x, nd=2) -> str:
    try:
        return f"{float(x):.{nd}f}"
    except Exception:
        return f"{0:.{nd}f}"


# --------------------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------------------
def page_kinerja_klien():
    st.title("Kinerja Portofolio Klien")
    st.caption("Sumber: OLAP cube_kinerja_klien")

    df = load_df("SELECT * FROM cube_kinerja_klien")
    if df.empty:
        st.warning("Tidak ada data di cube_kinerja_klien.")
        return

    # Sidebar filters (dibikin rapi + apply button biar ga rerun terus)
    st.sidebar.subheader("Filter")
    tahun_list = sorted(df["tahun"].dropna().unique())
    tipe_list = sorted(df["tipe_klien"].dropna().unique())
    lokasi_list = sorted(df["lokasi"].dropna().unique())

    with st.sidebar.form("filter_kinerja"):
        tahun_selected = st.multiselect("Tahun", tahun_list, default=tahun_list)
        tipe_selected = st.multiselect("Tipe Klien", tipe_list, default=tipe_list)
        lokasi_selected = st.multiselect("Lokasi", lokasi_list, default=lokasi_list)
        submitted = st.form_submit_button("Terapkan")

    # kalau belum submit, tetap pakai default (supaya UX enak)
    dff = df[
        df["tahun"].isin(tahun_selected)
        & df["tipe_klien"].isin(tipe_selected)
        & df["lokasi"].isin(lokasi_selected)
    ]

    if dff.empty:
        st.warning("Filter tidak menghasilkan data.")
        return

    # KPI
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Jumlah Klien", fmt_int(dff["id_klien"].nunique()))
    c2.metric("Total Nominal Investasi", fmt_money(dff["total_nominal_investasi"].sum()))
    c3.metric("Total Nilai Transaksi", fmt_money(dff["total_nilai_transaksi"].sum()))
    c4.metric("Rata-rata Return Investasi", f"{fmt_float(dff['avg_return_rate'].mean(), 2)}%")

    st.divider()

    # Fokus Investor (kalau ada)
    investor_df = dff[dff["tipe_klien"].astype(str).str.lower() == "investor"]

    left, right = st.columns([1.1, 1.0], vertical_alignment="top")

    with left:
        st.subheader("Total Investasi Investor per Tahun")
        if investor_df.empty:
            st.info("Tidak ada data investor untuk filter saat ini.")
        else:
            pivot = (
                investor_df.groupby("tahun", as_index=False)["total_nominal_investasi"]
                .sum()
                .sort_values("tahun")
            )
            st.bar_chart(pivot, x="tahun", y="total_nominal_investasi")

    with right:
        st.subheader("Total Investasi Investor per Lokasi")
        if investor_df.empty:
            st.info("Tidak ada data investor untuk filter saat ini.")
        else:
            pivot = (
                investor_df.groupby("lokasi", as_index=False)["total_nominal_investasi"]
                .sum()
                .sort_values("total_nominal_investasi", ascending=False)
            )
            st.bar_chart(pivot, x="lokasi", y="total_nominal_investasi")

    st.divider()

    st.subheader("Top 20 Investor berdasarkan Total Investasi")
    if investor_df.empty:
        st.info("Tidak ada data investor untuk ditampilkan.")
        return

    # Perbaikan: avg_return_rate itu average, bukan dijumlahkan.
    top_klien = (
        investor_df.groupby(["id_klien", "nama", "tipe_klien", "lokasi"], as_index=False)
        .agg(
            total_nominal_investasi=("total_nominal_investasi", "sum"),
            total_nilai_transaksi=("total_nilai_transaksi", "sum"),
            avg_return_rate=("avg_return_rate", "mean"),
            jumlah_transaksi=("jumlah_transaksi", "sum") if "jumlah_transaksi" in investor_df.columns else ("id_klien", "size"),
        )
        .sort_values("total_nominal_investasi", ascending=False)
        .head(20)
    )

    st.dataframe(top_klien, use_container_width=True, hide_index=True)

    st.download_button(
        "Download Top 20 (CSV)",
        data=top_klien.to_csv(index=False).encode("utf-8"),
        file_name="top_investor.csv",
        mime="text/csv",
    )


def page_volatilitas_saham():
    st.title("Volatilitas & Kinerja Saham (Tahunan)")
    st.caption("Sumber: OLAP cube_volatilitas_saham")

    df = load_df("SELECT * FROM cube_volatilitas_saham")
    if df.empty:
        st.warning("Tidak ada data di cube_volatilitas_saham.")
        return

    # Normalisasi null
    for col in ["sektor", "kategori_indeks"]:
        if col in df.columns:
            df[col] = df[col].fillna("Unknown")

    st.sidebar.subheader("Filter")
    tahun_list = sorted(df["tahun"].dropna().unique()) if "tahun" in df.columns else []
    sektor_list = sorted(df["sektor"].unique()) if "sektor" in df.columns else []
    kategori_list = sorted(df["kategori_indeks"].unique()) if "kategori_indeks" in df.columns else []

    with st.sidebar.form("filter_vol"):
        tahun_selected = st.multiselect("Tahun", tahun_list, default=tahun_list)
        sektor_selected = st.multiselect("Sektor", sektor_list, default=sektor_list)
        kategori_selected = st.multiselect("Kategori Indeks", kategori_list, default=kategori_list)
        top_n = st.slider("Tampilkan Top-N saham (bar chart)", 10, 100, 30, step=5)
        st.form_submit_button("Terapkan")

    mask = pd.Series(True, index=df.index)
    if tahun_selected and "tahun" in df.columns:
        mask &= df["tahun"].isin(tahun_selected)
    if sektor_selected and "sektor" in df.columns:
        mask &= df["sektor"].isin(sektor_selected)
    if kategori_selected and "kategori_indeks" in df.columns:
        mask &= df["kategori_indeks"].isin(kategori_selected)

    dff = df[mask]
    if dff.empty:
        st.warning("Filter tidak menghasilkan data.")
        return

    avg_ret = dff["avg_return_tahunan"].dropna().mean() if "avg_return_tahunan" in dff.columns else 0.0
    avg_vol = dff["avg_volatilitas"].dropna().mean() if "avg_volatilitas" in dff.columns else 0.0

    c1, c2, c3 = st.columns(3)
    c1.metric("Jumlah Saham", fmt_int(dff["kode_saham"].nunique() if "kode_saham" in dff.columns else 0))
    c2.metric("Rata-rata Return Tahunan", f"{fmt_float(avg_ret, 2)}%")
    c3.metric("Rata-rata Volatilitas", fmt_float(avg_vol, 4))

    st.divider()

    left, right = st.columns([1.05, 0.95], vertical_alignment="top")

    with left:
        st.subheader("Return Tahunan Rata-rata per Saham (Top-N)")
        if "kode_saham" not in dff.columns or "avg_return_tahunan" not in dff.columns:
            st.info("Kolom yang dibutuhkan tidak tersedia.")
        else:
            pivot_return = (
                dff.groupby("kode_saham", as_index=False)["avg_return_tahunan"]
                .mean()
                .sort_values("avg_return_tahunan", ascending=False)
                .head(top_n)
            )
            st.bar_chart(pivot_return, x="kode_saham", y="avg_return_tahunan")

    with right:
        st.subheader("Scatter: Return vs Volatilitas")
        needed = {"avg_return_tahunan", "avg_volatilitas"}
        if not needed.issubset(set(dff.columns)):
            st.info("Kolom yang dibutuhkan tidak tersedia.")
        else:
            scatter_df = dff[["kode_saham", "avg_return_tahunan", "avg_volatilitas"]].dropna()
            if scatter_df.empty:
                st.info("Tidak cukup data untuk scatter chart.")
            else:
                st.scatter_chart(scatter_df, x="avg_volatilitas", y="avg_return_tahunan")

    st.divider()

    st.subheader("Detail Data")
    cols_drop = [c for c in ["nama_indeks"] if c in dff.columns]
    detail = dff.drop(columns=cols_drop).copy()
    sort_cols = [c for c in ["tahun", "kode_saham"] if c in detail.columns]
    if sort_cols:
        detail = detail.sort_values(sort_cols).reset_index(drop=True)

    st.dataframe(detail, use_container_width=True, hide_index=True)
    st.download_button(
        "Download Data (CSV)",
        data=detail.to_csv(index=False).encode("utf-8"),
        file_name="cube_volatilitas_saham_filtered.csv",
        mime="text/csv",
    )


def page_trend_harga_harian():
    st.title("Trend Harga Saham Harian")
    st.caption("Sumber: OLAP cube_saham_harian")

    df = load_df("SELECT * FROM cube_saham_harian")
    if df.empty:
        st.warning("Tidak ada data di cube_saham_harian.")
        return

    if "tanggal" in df.columns:
        df["tanggal"] = pd.to_datetime(df["tanggal"], errors="coerce")

    st.sidebar.subheader("Filter")
    kode_list = sorted(df["kode_saham"].dropna().unique()) if "kode_saham" in df.columns else []
    kode_selected = st.sidebar.selectbox("Kode Saham", kode_list)

    dff = df[df["kode_saham"] == kode_selected].sort_values("tanggal")
    if dff.empty:
        st.warning("Tidak ada data untuk saham yang dipilih.")
        return

    # KPI ringkas
    if "harga_close" in dff.columns:
        harga = dff["harga_close"].dropna()
    else:
        st.error("Kolom harga_close tidak ditemukan di cube_saham_harian.")
        return

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Jumlah Hari", fmt_int(len(harga)))
    c2.metric("Min", fmt_float(harga.min(), 2))
    c3.metric("Max", fmt_float(harga.max(), 2))
    c4.metric("Rata-rata", fmt_float(harga.mean(), 2))

    st.divider()

    st.subheader(f"Trend Harga Penutupan: {kode_selected}")
    line_df = dff[["tanggal", "harga_close"]].dropna()
    st.line_chart(line_df, x="tanggal", y="harga_close")

    st.divider()

    st.subheader("Data Detail")
    show_cols = [c for c in ["tanggal", "kode_saham", "nama_perusahaan", "harga_close"] if c in dff.columns]
    detail = dff[show_cols].dropna(subset=["tanggal"]).sort_values("tanggal").reset_index(drop=True)
    st.dataframe(detail, use_container_width=True, hide_index=True)

    st.download_button(
        "Download Detail (CSV)",
        data=detail.to_csv(index=False).encode("utf-8"),
        file_name=f"trend_{kode_selected}.csv",
        mime="text/csv",
    )


def page_dampak_politik():
    st.title("Dampak Politik terhadap Keuangan & Investasi")
    st.caption("Sumber: OLAP cube_dampak_politik")

    df = load_df("SELECT * FROM cube_dampak_politik")
    if df.empty:
        st.warning("Tidak ada data di cube_dampak_politik.")
        return

    st.sidebar.subheader("Filter")
    tahun_list = sorted(df["tahun"].dropna().unique()) if "tahun" in df.columns else []
    era_list = sorted(df["era"].dropna().unique()) if "era" in df.columns else []

    with st.sidebar.form("filter_politik"):
        tahun_selected = st.multiselect("Tahun", tahun_list, default=tahun_list)
        era_selected = st.multiselect("Era Politik", era_list, default=era_list)
        st.form_submit_button("Terapkan")

    dff = df.copy()
    if tahun_selected and "tahun" in dff.columns:
        dff = dff[dff["tahun"].isin(tahun_selected)]
    if era_selected and "era" in dff.columns:
        dff = dff[dff["era"].isin(era_selected)]

    if dff.empty:
        st.warning("Filter tidak menghasilkan data.")
        return

    # KPI
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Rata-rata Laba Bersih", fmt_money(dff["avg_laba_bersih"].mean() if "avg_laba_bersih" in dff.columns else 0))
    c2.metric("Rata-rata Margin Laba", f"{fmt_float(dff['avg_margin_laba'].mean() if 'avg_margin_laba' in dff.columns else 0, 2)}%")
    c3.metric("Rata-rata Return Saham", f"{fmt_float(dff['avg_return_saham_tahunan'].mean() if 'avg_return_saham_tahunan' in dff.columns else 0, 2)}%")
    c4.metric("Total Nominal Investasi", fmt_money(dff["total_nominal_investasi"].sum() if "total_nominal_investasi" in dff.columns else 0))

    st.divider()

    left, right = st.columns([1, 1], vertical_alignment="top")

    with left:
        st.subheader("Return Saham Tahunan per Tahun")
        if "tahun" in dff.columns and "avg_return_saham_tahunan" in dff.columns:
            tmp = dff.copy()
            
            tmp["tahun"] = pd.to_numeric(tmp["tahun"], errors="coerce")
            tmp = tmp.dropna(subset=["tahun"])
            tmp["tahun"] = tmp["tahun"].astype(int)

            ret_tahun = (
                tmp.groupby("tahun", as_index=False)["avg_return_saham_tahunan"]
                .mean()
                .sort_values("tahun")
            )
            st.line_chart(ret_tahun, x="tahun", y="avg_return_saham_tahunan")
        else:
            st.info("Kolom tidak lengkap untuk chart return.")


    with right:
        st.subheader("Rata-rata Laba Bersih per Tahun")
        if "tahun" in dff.columns and "avg_laba_bersih" in dff.columns:
            laba_tahun = dff.groupby("tahun", as_index=False)["avg_laba_bersih"].mean().sort_values("tahun")
            st.bar_chart(laba_tahun, x="tahun", y="avg_laba_bersih")
        else:
            st.info("Kolom tidak lengkap untuk chart laba.")

    st.divider()

    st.subheader("Detail")
    want_cols = [
        "tahun", "era", "faktor_politik",
        "avg_laba_bersih", "avg_margin_laba",
        "avg_return_saham_tahunan", "avg_volatilitas_saham",
        "jumlah_investasi", "total_nominal_investasi",
    ]
    cols = [c for c in want_cols if c in dff.columns]
    detail = dff[cols].sort_values([c for c in ["tahun", "era"] if c in cols]).reset_index(drop=True)
    st.dataframe(detail, use_container_width=True, hide_index=True)

    st.download_button(
        "Download Detail (CSV)",
        data=detail.to_csv(index=False).encode("utf-8"),
        file_name="cube_dampak_politik_filtered.csv",
        mime="text/csv",
    )


def main():
    st.sidebar.title("DWH OLAP Dashboard")

    # Info koneksi singkat (biar kebukti ambil OLAP)
    with st.sidebar.expander("Koneksi", expanded=False):
        st.write(f"Host: `{DB_CONFIG['host']}`")
        st.write(f"DB: `{DB_CONFIG['database']}`")
        st.write(f"Port: `{DB_CONFIG['port']}`")

    page = st.sidebar.radio(
        "Halaman",
        (
            "Kinerja Portofolio Klien",
            "Volatilitas & Kinerja Saham",
            "Trend Saham Harian",
            "Dampak Politik",
        ),
    )

    if page == "Kinerja Portofolio Klien":
        page_kinerja_klien()
    elif page == "Volatilitas & Kinerja Saham":
        page_volatilitas_saham()
    elif page == "Trend Saham Harian":
        page_trend_harga_harian()
    elif page == "Dampak Politik":
        page_dampak_politik()


if __name__ == "__main__":
    main()

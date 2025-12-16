import os
import json
import pandas as pd
import mysql.connector
from sklearn.preprocessing import OneHotEncoder
from sklearn.compose import ColumnTransformer
from sklearn.pipeline import Pipeline
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import classification_report, confusion_matrix, roc_auc_score
import joblib

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MODELS_DIR = os.path.join(BASE_DIR, "models")

DB_CONFIG = {
    "host": "mysql_dwh_mart",
    "port": 3306,
    "user": "bi_reader",      
    "password": "bi_read_pass",
    "database": "dwh_project_mart",
}

QUERY = "SELECT * FROM mart_kinerja_klien"


def fetch_df():
    conn = mysql.connector.connect(**DB_CONFIG)
    try:
        return pd.read_sql(QUERY, conn)
    finally:
        conn.close()

def train_loyalty():
    df = fetch_df()
    print("===== Preview Data Loyalitas (raw) =====")
    print(df.head())
    print("\nShape:", df.shape)

    # --- cleaning dasar ---
    if "tipe_klien" not in df.columns:
        raise ValueError("Kolom 'tipe_klien' tidak ada di cube_kinerja_klien")

    # Fokus Investor saja (biar fitur investasi ga jadi 0 semua)
    df["tipe_klien"] = df["tipe_klien"].astype(str)
    df = df[df["tipe_klien"].str.strip().str.lower() == "investor"].copy()

    if df.empty:
        raise ValueError("Setelah filter Investor, data kosong. Cek isi cube_kinerja_klien.")

    # tahun -> numerik
    if "tahun" in df.columns:
        df["tahun"] = pd.to_numeric(df["tahun"], errors="coerce").astype("Int64")

    # drop jika loyalitas_score kosong
    if "loyalitas_score" not in df.columns:
        raise ValueError("Kolom 'loyalitas_score' tidak ada di cube_kinerja_klien")
    df = df.dropna(subset=["loyalitas_score"]).copy()

    # --- agregasi untuk menghindari duplikasi per klien-tahun ---
    # (Kalau cube kamu sudah 1 baris per klien-tahun, ini tetap aman)
    group_keys = [c for c in ["id_klien", "nama", "tipe_klien", "lokasi", "tahun"] if c in df.columns]
    if "id_klien" in df.columns and "tahun" in df.columns:
        agg_map = {
            "jumlah_investasi": "sum",
            "total_nominal_investasi": "sum",
            "avg_return_rate": "mean",
            "min_return_rate": "min",
            "max_return_rate": "max",
            "jumlah_transaksi": "sum",
            "total_nilai_transaksi": "sum",
            "avg_harga_beli": "mean",
            "loyalitas_score": "mean",
        }
        # ambil hanya kolom yang memang ada
        agg_map = {k: v for k, v in agg_map.items() if k in df.columns}
        df = df.groupby(group_keys, as_index=False).agg(agg_map)

    # label
    df["high_loyal"] = (df["loyalitas_score"] >= 0.7).astype(int)

    print("\n===== Setelah filter Investor + agregasi =====")
    print("Shape:", df.shape)
    print("\n===== Distribusi loyalitas_score =====")
    print(df["loyalitas_score"].describe())
    print("\n===== Distribusi label high_loyal (0/1) =====")
    print(df["high_loyal"].value_counts())

    if df["high_loyal"].nunique() < 2:
        raise ValueError("Label high_loyal hanya punya 1 kelas setelah filter. Coba turunkan threshold atau cek datanya.")

    # fitur (tahun jadi numerik, bukan kategori)
    numeric_features = [
        "tahun",
        "jumlah_investasi",
        "total_nominal_investasi",
        "avg_return_rate",
        "min_return_rate",
        "max_return_rate",
        "jumlah_transaksi",
        "total_nilai_transaksi",
        "avg_harga_beli",
    ]
    numeric_features = [c for c in numeric_features if c in df.columns]

    categorical_features = ["lokasi"]  # tipe_klien konstan Investor, jadi ga perlu
    categorical_features = [c for c in categorical_features if c in df.columns]

    feature_cols = numeric_features + categorical_features
    missing = [c for c in feature_cols if c not in df.columns]
    if missing:
        raise ValueError(f"Kolom fitur hilang: {missing}")

    df_model = df.dropna(subset=feature_cols).copy()
    if df_model.empty:
        raise ValueError("Data kosong setelah dropna fitur. Cek kolom-kolom fitur kamu.")

    X = df_model[feature_cols]
    y = df_model["high_loyal"]

    numeric_transformer = Pipeline(steps=[
        ("imputer", SimpleImputer(strategy="median")),
    ])

    categorical_transformer = Pipeline(steps=[
        ("imputer", SimpleImputer(strategy="most_frequent")),
        ("onehot", OneHotEncoder(handle_unknown="ignore")),
    ])

    preprocess = ColumnTransformer(
        transformers=[
            ("num", numeric_transformer, numeric_features),
            ("cat", categorical_transformer, categorical_features),
        ],
        remainder="drop",
    )

    clf = RandomForestClassifier(
        n_estimators=300,
        random_state=42,
        n_jobs=-1,
        class_weight="balanced_subsample",
        min_samples_leaf=3,
    )

    model = Pipeline(steps=[
        ("preprocess", preprocess),
        ("model", clf),
    ])

    # split time-based (kalau tahun ada dan valid)
    if "tahun" in df_model.columns and df_model["tahun"].notna().any():
        df_model = df_model.sort_values("tahun").reset_index(drop=True)
        split_idx = int(len(df_model) * 0.8)
        X_train = df_model.iloc[:split_idx][feature_cols]
        y_train = df_model.iloc[:split_idx]["high_loyal"]
        X_test = df_model.iloc[split_idx:][feature_cols]
        y_test = df_model.iloc[split_idx:]["high_loyal"]
    else:
        # fallback random split stratify
        from sklearn.model_selection import train_test_split
        X_train, X_test, y_train, y_test = train_test_split(
            X, y, test_size=0.2, random_state=42, stratify=y
        )

    print("\n===== Training Loyalitas =====")
    model.fit(X_train, y_train)

    print("\n===== Evaluation Loyalitas =====")
    y_pred = model.predict(X_test)
    print(classification_report(y_test, y_pred))
    print(confusion_matrix(y_test, y_pred))

    y_proba = model.predict_proba(X_test)[:, 1]
    auc = roc_auc_score(y_test, y_proba)
    print("ROC AUC:", round(auc, 4))

    os.makedirs(MODELS_DIR, exist_ok=True)
    model_path = os.path.join(MODELS_DIR, "client_loyalty_model.pkl")
    joblib.dump(model, model_path)

    metrics_path = os.path.join(MODELS_DIR, "client_loyalty_metrics.json")
    metrics = {
        "roc_auc": float(auc),
        "confusion_matrix": confusion_matrix(y_test, y_pred).tolist(),
        "label_distribution": y.value_counts().to_dict(),
        "rows": int(len(df_model)),
        "feature_cols": feature_cols,
        "filters": {"tipe_klien": "Investor", "threshold": 0.7},
    }
    with open(metrics_path, "w") as f:
        json.dump(metrics, f, indent=2)

    print(f"\nModel loyalitas saved to: {model_path}")
    print(f"Metrics saved to: {metrics_path}")

if __name__ == "__main__":
    train_loyalty()

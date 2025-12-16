import os
import json
import pandas as pd
import mysql.connector
import joblib
from sklearn.model_selection import train_test_split
from sklearn.ensemble import RandomForestClassifier
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import OneHotEncoder
from sklearn.pipeline import Pipeline
from sklearn.impute import SimpleImputer
from sklearn.metrics import classification_report, confusion_matrix, roc_auc_score

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MODELS_DIR = os.path.join(BASE_DIR, "models")

DB_CONFIG = {
    "host": "mysql_dwh_mart",
    "port": 3306,
    "user": "bi_reader",
    "password": "bi_read_pass",
    "database": "dwh_project_mart",
}

QUERY = "SELECT * FROM mart_volatilitas_saham"


def fetch_df():
    conn = mysql.connector.connect(**DB_CONFIG)
    try:
        return pd.read_sql(QUERY, conn)
    finally:
        conn.close()

def train_volatility():
    df = fetch_df()
    print("===== Preview Data Volatilitas =====")
    print(df.head())
    print("\nShape:", df.shape)

    df = df.dropna(subset=["avg_volatilitas"]).copy()

    threshold = df["avg_volatilitas"].quantile(0.7)
    df["high_volatility"] = (df["avg_volatilitas"] >= threshold).astype(int)

    print("\n===== Distribusi avg_volatilitas =====")
    print(df["avg_volatilitas"].describe())
    print("\nThreshold (q=0.7):", float(threshold))
    print("\n===== Distribusi label high_volatility (0/1) =====")
    print(df["high_volatility"].value_counts())

    if df["high_volatility"].nunique() < 2:
        raise ValueError("Label high_volatility hanya punya 1 kelas.")

    numeric_features = [
        "avg_harga_open",
        "avg_harga_close",
        "total_volume",
        "avg_return_tahunan",
        "tahun",
    ]

    categorical_features = [
        "kode_saham",
        "sektor",
        "kategori_indeks",
    ]

    feature_cols = numeric_features + categorical_features
    df_model = df.dropna(subset=[c for c in feature_cols if c in df.columns]).copy()

    X = df_model[feature_cols]
    y = df_model["high_volatility"]

    numeric_transformer = Pipeline(steps=[
        ("imputer", SimpleImputer(strategy="median"))
    ])

    preprocess = ColumnTransformer(
        transformers=[
            ("num", numeric_transformer, numeric_features),
            ("cat", OneHotEncoder(handle_unknown="ignore"), categorical_features),
        ]
    )

    clf = RandomForestClassifier(
        n_estimators=300,
        random_state=42,
        n_jobs=-1,
        class_weight="balanced"
    )

    model = Pipeline(steps=[
        ("preprocess", preprocess),
        ("clf", clf),
    ])

    if "tahun" in X.columns:
        df_model = df_model.sort_values("tahun")
        split_idx = int(len(df_model) * 0.8)
        X_train = df_model.iloc[:split_idx][feature_cols]
        y_train = df_model.iloc[:split_idx]["high_volatility"]
        X_test = df_model.iloc[split_idx:][feature_cols]
        y_test = df_model.iloc[split_idx:]["high_volatility"]
    else:
        X_train, X_test, y_train, y_test = train_test_split(
            X, y, test_size=0.2, stratify=y, random_state=42
        )

    print("\n===== Training Volatilitas =====")
    model.fit(X_train, y_train)

    print("\n===== Evaluation Volatilitas =====")
    y_pred = model.predict(X_test)
    print(classification_report(y_test, y_pred))
    print(confusion_matrix(y_test, y_pred))
    y_proba = model.predict_proba(X_test)[:, 1]
    auc = roc_auc_score(y_test, y_proba)
    print("ROC AUC:", round(auc, 4))

    os.makedirs(MODELS_DIR, exist_ok=True)
    model_path = os.path.join(MODELS_DIR, "volatility_model.pkl")
    joblib.dump(model, model_path)

    metrics_path = os.path.join(MODELS_DIR, "volatility_metrics.json")
    metrics = {
        "roc_auc": float(auc),
        "threshold_quantile": 0.7,
        "threshold_value": float(threshold),
        "confusion_matrix": confusion_matrix(y_test, y_pred).tolist(),
        "label_distribution": y.value_counts().to_dict(),
        "rows": int(len(df_model)),
    }
    with open(metrics_path, "w") as f:
        json.dump(metrics, f, indent=2)

    print(f"\nModel volatilitas saved to: {model_path}")
    print(f"Metrics saved to: {metrics_path}")

if __name__ == "__main__":
    train_volatility()

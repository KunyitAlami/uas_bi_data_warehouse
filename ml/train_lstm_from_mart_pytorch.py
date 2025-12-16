# ml/train_lstm_from_mart_pytorch.py
import os
import json
import numpy as np
import pandas as pd
from datetime import datetime

import torch
from torch import nn
from torch.utils.data import Dataset, DataLoader

import mysql.connector

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MODELS_DIR = os.path.join(BASE_DIR, "models")
DATA_DIR = os.path.join(BASE_DIR, "data")
os.makedirs(MODELS_DIR, exist_ok=True)
os.makedirs(DATA_DIR, exist_ok=True)

DB = {
    "host": os.getenv("MYSQL_HOST", "127.0.0.1"),
    "port": int(os.getenv("MYSQL_PORT", "3308")),
    "user": os.getenv("MYSQL_USER", "bi_reader"),
    "password": os.getenv("MYSQL_PASSWORD", "bi_read_pass"),
    "database": os.getenv("MYSQL_DB", "dwh_project_mart"),
}

TABLE = os.getenv("MART_TABLE", "mart_saham_harian")
CLOSE_CANDIDATES = ["harga_close", "close", "adj_close", "avg_close"]

MODEL_PATH = os.path.join(MODELS_DIR, "lstm_close_global.pt")
METRICS_PATH = os.path.join(MODELS_DIR, "lstm_close_metrics.json")
EXPORT_CSV = os.path.join(DATA_DIR, "mart_saham_harian.csv")

LOOKBACK = int(os.getenv("LOOKBACK", "30"))
MIN_HISTORY = int(os.getenv("MIN_HISTORY", "90"))
BATCH_SIZE = int(os.getenv("BATCH_SIZE", "256"))
EPOCHS = int(os.getenv("EPOCHS", "20"))
LR = float(os.getenv("LR", "0.001"))
HIDDEN = int(os.getenv("HIDDEN", "64"))
NUM_LAYERS = int(os.getenv("NUM_LAYERS", "2"))
DROPOUT = float(os.getenv("DROPOUT", "0.1"))
VAL_RATIO = float(os.getenv("VAL_RATIO", "0.2"))
SEED = int(os.getenv("SEED", "42"))

# batasi evaluasi per-epoch biar nggak berat (0 = evaluasi semua val)
MAX_EVAL_BATCHES = int(os.getenv("MAX_EVAL_BATCHES", "0"))

torch.manual_seed(SEED)
np.random.seed(SEED)


def connect_mysql():
    return mysql.connector.connect(
        host=DB["host"],
        port=DB["port"],
        user=DB["user"],
        password=DB["password"],
        database=DB["database"],
    )


def detect_close_col(df_cols):
    cols = [c.strip().lower() for c in df_cols]
    for cand in CLOSE_CANDIDATES:
        if cand in cols:
            return cand
    return None


def fetch_mart_df():
    conn = connect_mysql()
    try:
        cur = conn.cursor()
        cur.execute(f"SHOW COLUMNS FROM {TABLE}")
        cols = [r[0] for r in cur.fetchall()]
        close_col = detect_close_col(cols)
        if close_col is None:
            raise ValueError(f"Kolom close tidak ketemu di {TABLE}. Kolom ada: {cols}")

        q = f"SELECT kode_saham, tanggal, `{close_col}` AS harga_close FROM {TABLE}"
        df = pd.read_sql(q, conn)
        return df, close_col
    finally:
        conn.close()


def clean_ts_df(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [str(c).strip().lower() for c in df.columns]
    needed = {"kode_saham", "tanggal", "harga_close"}
    if not needed.issubset(df.columns):
        raise ValueError(f"Kolom wajib {needed} tidak lengkap. Ada: {df.columns.tolist()}")

    df["kode_saham"] = df["kode_saham"].astype(str).str.upper()
    df["tanggal"] = pd.to_datetime(df["tanggal"], errors="coerce")
    df["harga_close"] = pd.to_numeric(df["harga_close"], errors="coerce")
    df = df.dropna(subset=["kode_saham", "tanggal", "harga_close"]).sort_values(["kode_saham", "tanggal"])
    return df


def compute_scaler_global(series_all: np.ndarray):
    mu = float(np.mean(series_all))
    sigma = float(np.std(series_all))
    if sigma < 1e-9:
        sigma = 1.0
    return {"mean": mu, "std": sigma}


def scale(x: np.ndarray, mu: float, sigma: float) -> np.ndarray:
    return (x - mu) / (sigma + 1e-8)


def unscale(x: np.ndarray, mu: float, sigma: float) -> np.ndarray:
    return x * (sigma + 1e-8) + mu


class WindowDataset(Dataset):
    def __init__(self, X, y):
        self.X = torch.from_numpy(X).float()  # (N, T, 1)
        self.y = torch.from_numpy(y).float()  # (N,)

    def __len__(self):
        return int(self.X.shape[0])

    def __getitem__(self, idx):
        return self.X[idx], self.y[idx]


class LSTMRegressor(nn.Module):
    def __init__(self, hidden=64, num_layers=2, dropout=0.1):
        super().__init__()
        self.lstm = nn.LSTM(
            input_size=1,
            hidden_size=hidden,
            num_layers=num_layers,
            dropout=dropout if num_layers > 1 else 0.0,
            batch_first=True,
        )
        self.head = nn.Sequential(
            nn.Linear(hidden, hidden // 2),
            nn.ReLU(),
            nn.Linear(hidden // 2, 1),
        )

    def forward(self, x):
        out, _ = self.lstm(x)
        last = out[:, -1, :]
        y = self.head(last)
        return y.squeeze(-1)


def rmse(y_true, y_pred) -> float:
    y_true = np.asarray(y_true)
    y_pred = np.asarray(y_pred)
    return float(np.sqrt(np.mean((y_true - y_pred) ** 2))) if len(y_true) else 0.0


def mae(y_true, y_pred) -> float:
    y_true = np.asarray(y_true)
    y_pred = np.asarray(y_pred)
    return float(np.mean(np.abs(y_true - y_pred))) if len(y_true) else 0.0


def mape(y_true, y_pred, eps=1e-8) -> float:
    y_true = np.asarray(y_true)
    y_pred = np.asarray(y_pred)
    if len(y_true) == 0:
        return 0.0
    denom = np.maximum(np.abs(y_true), eps)
    return float(np.mean(np.abs((y_true - y_pred) / denom)) * 100.0)


def build_windows_time_split(
    df: pd.DataFrame,
    lookback: int,
    min_history: int,
    mu: float,
    sigma: float,
    val_ratio: float,
):
    X_tr, y_tr, X_va, y_va = [], [], [], []
    used_codes = 0

    for _, d in df.groupby("kode_saham"):
        d = d.sort_values("tanggal")
        hist = d["harga_close"].to_numpy(dtype="float32")
        if len(hist) < min_history or len(hist) <= lookback:
            continue

        s = scale(hist, mu, sigma).astype("float32")
        n = len(s)
        split_point = int(n * (1.0 - val_ratio))
        split_point = max(split_point, lookback + 1)

        for i in range(lookback, n):
            x = s[i - lookback:i].reshape(-1, 1)
            if i < split_point:
                X_tr.append(x)
                y_tr.append(s[i])
            else:
                X_va.append(x)
                y_va.append(s[i])

        used_codes += 1

    if used_codes < 2:
        raise ValueError("Saham yang memenuhi syarat terlalu sedikit. Turunkan MIN_HISTORY/LOOKBACK atau cek data mart.")

    return (
        np.stack(X_tr).astype("float32"),
        np.array(y_tr, dtype="float32"),
        np.stack(X_va).astype("float32"),
        np.array(y_va, dtype="float32"),
        used_codes,
    )


@torch.no_grad()
def eval_epoch_metrics_original_scale(model, dl_va, device, mu: float, sigma: float, max_batches: int = 0):
    model.eval()
    y_true_s, y_pred_s = [], []
    batches = 0

    for xb, yb in dl_va:
        xb = xb.to(device)
        pred = model(xb).detach().cpu().numpy()
        y_pred_s.extend(pred.tolist())
        y_true_s.extend(yb.numpy().tolist())

        batches += 1
        if max_batches and batches >= max_batches:
            break

    y_true = unscale(np.array(y_true_s, dtype="float32"), mu, sigma)
    y_pred = unscale(np.array(y_pred_s, dtype="float32"), mu, sigma)
    return {
        "rmse": rmse(y_true, y_pred),
        "mae": mae(y_true, y_pred),
        "mape": mape(y_true, y_pred),
        "n_points": int(len(y_true)),
    }


def train():
    print("Loading mart data...")
    df_raw, close_col = fetch_mart_df()
    df = clean_ts_df(df_raw)

    df.to_csv(EXPORT_CSV, index=False)
    print(f"Exported mart CSV -> {EXPORT_CSV} rows={len(df)} (close_col={close_col})")

    scaler = compute_scaler_global(df["harga_close"].to_numpy(dtype="float32"))
    mu, sigma = scaler["mean"], scaler["std"]

    X_tr, y_tr, X_va, y_va, used_codes = build_windows_time_split(
        df, LOOKBACK, MIN_HISTORY, mu, sigma, VAL_RATIO
    )

    ds_tr = WindowDataset(X_tr, y_tr)
    ds_va = WindowDataset(X_va, y_va)
    dl_tr = DataLoader(ds_tr, batch_size=BATCH_SIZE, shuffle=True, drop_last=False)
    dl_va = DataLoader(ds_va, batch_size=BATCH_SIZE, shuffle=False, drop_last=False)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = LSTMRegressor(hidden=HIDDEN, num_layers=NUM_LAYERS, dropout=DROPOUT).to(device)

    opt = torch.optim.Adam(model.parameters(), lr=LR)
    loss_fn = nn.MSELoss()

    best_val = float("inf")
    patience = 5
    bad = 0

    history = {
        "train_loss_scaled": [],
        "val_loss_scaled": [],
        "val_metrics_original_scale": [],  # per-epoch
    }

    print(
        f"Training on device={device} | train_samples={len(y_tr)} | val_samples={len(y_va)} | codes={used_codes}"
    )

    for epoch in range(1, EPOCHS + 1):
        model.train()
        tr_losses = []

        for xb, yb in dl_tr:
            xb, yb = xb.to(device), yb.to(device)
            opt.zero_grad()
            pred = model(xb)
            loss = loss_fn(pred, yb)
            loss.backward()
            opt.step()
            tr_losses.append(float(loss.item()))

        model.eval()
        va_losses = []
        with torch.no_grad():
            for xb, yb in dl_va:
                xb, yb = xb.to(device), yb.to(device)
                pred = model(xb)
                loss = loss_fn(pred, yb)
                va_losses.append(float(loss.item()))

        tr_loss = float(np.mean(tr_losses)) if tr_losses else 0.0
        va_loss = float(np.mean(va_losses)) if va_losses else 0.0

        # metrik interpretatif (original scale)
        val_m = eval_epoch_metrics_original_scale(
            model, dl_va, device, mu, sigma, max_batches=MAX_EVAL_BATCHES
        )

        history["train_loss_scaled"].append(tr_loss)
        history["val_loss_scaled"].append(va_loss)
        history["val_metrics_original_scale"].append(val_m)

        print(
            f"Epoch {epoch:02d}/{EPOCHS} | "
            f"train_loss={tr_loss:.6f} | val_loss={va_loss:.6f} | "
            f"val_RMSE={val_m['rmse']:.4f} | val_MAE={val_m['mae']:.4f} | val_MAPE={val_m['mape']:.2f}%"
        )

        if va_loss < best_val - 1e-6:
            best_val = va_loss
            bad = 0

            payload = {
                "model_state_dict": model.state_dict(),
                "cfg": {
                    "lookback": LOOKBACK,
                    "hidden": HIDDEN,
                    "num_layers": NUM_LAYERS,
                    "dropout": DROPOUT,
                    "lr": LR,
                    "epochs": EPOCHS,
                    "batch_size": BATCH_SIZE,
                    "min_history": MIN_HISTORY,
                    "val_ratio": VAL_RATIO,
                    "seed": SEED,
                },
                "scaler": scaler,
                "close_col": "harga_close",
                "source": {
                    "type": "mysql_mart",
                    "db": DB["database"],
                    "table": TABLE,
                    "detected_close_col": close_col,
                    "host": DB["host"],
                    "port": DB["port"],
                    "user": DB["user"],
                },
                "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
            torch.save(payload, MODEL_PATH)
        else:
            bad += 1
            if bad >= patience:
                print("Early stopping triggered.")
                break

    # ambil metrik final (epoch terakhir yang jalan)
    final_val_m = history["val_metrics_original_scale"][-1] if history["val_metrics_original_scale"] else {}
    metrics = {
        "model_name": "pytorch_lstm_global",
        "source": "mart",
        "table": TABLE,
        "lookback": LOOKBACK,
        "min_history": MIN_HISTORY,
        "rows_total": int(len(df)),
        "train_samples": int(len(y_tr)),
        "val_samples": int(len(y_va)),
        "codes_used": int(used_codes),
        "scaler": scaler,
        "train": {
            "epochs_ran": int(len(history["train_loss_scaled"])),
            "best_val_loss_scaled": float(best_val),
            "final_train_loss_scaled": float(history["train_loss_scaled"][-1]) if history["train_loss_scaled"] else None,
            "final_val_loss_scaled": float(history["val_loss_scaled"][-1]) if history["val_loss_scaled"] else None,
        },
        "val_metrics_original_scale": {
            "rmse": float(final_val_m.get("rmse", 0.0)),
            "mae": float(final_val_m.get("mae", 0.0)),
            "mape": float(final_val_m.get("mape", 0.0)),
            "n_val_points_used": int(final_val_m.get("n_points", 0)),
            "note": "Per-epoch metrics dihitung dari val set (original scale).",
        },
        "history": history,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }

    with open(METRICS_PATH, "w", encoding="utf-8") as f:
        json.dump(metrics, f, indent=2)

    print(f"Saved model   : {MODEL_PATH}")
    print(f"Saved metrics : {METRICS_PATH}")


if __name__ == "__main__":
    train()

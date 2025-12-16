# ml/generate_forecast_offline.py
import os
import json
import numpy as np
import pandas as pd
from datetime import datetime

import torch

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INPUT_CSV = os.path.join(BASE_DIR, "data", "mart_saham_harian.csv")

OUT_CSV = os.path.join(BASE_DIR, "data", "forecast_lstm.csv")
OUT_METRICS = os.path.join(BASE_DIR, "models", "forecast_lstm_metrics.json")

MODEL_PATH = os.path.join(BASE_DIR, "models", "lstm_close_global.pt")

HORIZON_DAYS = 7
LOOKBACK = 30
MIN_HISTORY = 90

TEST_RATIO = 0.2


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


class LSTMRegressor(torch.nn.Module):
    def __init__(self, input_size=1, hidden=64, num_layers=2, dropout=0.1):
        super().__init__()
        self.lstm = torch.nn.LSTM(
            input_size=input_size,
            hidden_size=hidden,
            num_layers=num_layers,
            dropout=dropout if num_layers > 1 else 0.0,
            batch_first=True,
        )
        self.head = torch.nn.Sequential(
            torch.nn.Linear(hidden, hidden // 2),
            torch.nn.ReLU(),
            torch.nn.Linear(hidden // 2, 1),
        )

    def forward(self, x):
        out, _ = self.lstm(x)
        last = out[:, -1, :]
        return self.head(last)


def load_model():
    if not os.path.exists(MODEL_PATH):
        raise FileNotFoundError(f"Model tidak ditemukan: {MODEL_PATH}")

    payload = torch.load(MODEL_PATH, map_location="cpu")
    cfg = payload["cfg"]
    scaler = payload["scaler"]
    close_col = payload.get("close_col", "harga_close")

    model = LSTMRegressor(
        hidden=int(cfg.get("hidden", 64)),
        num_layers=int(cfg.get("num_layers", 2)),
        dropout=float(cfg.get("dropout", 0.1)),
    )
    model.load_state_dict(payload["model_state_dict"])
    model.eval()

    return model, scaler, close_col, cfg


def scale(x: np.ndarray, mean: float, std: float) -> np.ndarray:
    return (x - mean) / (std + 1e-8)

def unscale(x: np.ndarray, mean: float, std: float) -> np.ndarray:
    return x * (std + 1e-8) + mean


@torch.no_grad()
def predict_next(model, hist_scaled: np.ndarray) -> float:
    """
    hist_scaled: shape (LOOKBACK,) already scaled
    returns: 1 value (scaled)
    """
    x = torch.from_numpy(hist_scaled.reshape(1, -1, 1)).float()  # (1, T, 1)
    y = model(x).numpy().reshape(-1)[0]
    return float(y)


def generate_forecast(
    input_csv: str = INPUT_CSV,
    out_csv: str = OUT_CSV,
    horizon_days: int = HORIZON_DAYS,
    lookback: int = LOOKBACK,
    min_history: int = MIN_HISTORY,
) -> str:
    if not os.path.exists(input_csv):
        raise FileNotFoundError(f"Input tidak ada: {input_csv}")

    model, scaler, close_col, cfg = load_model()
    mu = float(scaler["mean"])
    sigma = float(scaler["std"])

    df = pd.read_csv(input_csv)
    df.columns = [c.strip().lower() for c in df.columns]

    if close_col not in df.columns:
        if "harga_close" in df.columns:
            close_col = "harga_close"
        elif "adj_close" in df.columns:
            close_col = "adj_close"
        else:
            raise ValueError("Kolom close tidak ada. Butuh `harga_close` atau `adj_close`.")

    needed = {"kode_saham", "tanggal", close_col}
    if not needed.issubset(df.columns):
        raise ValueError(f"Kolom wajib harus ada: {needed}, tapi ketemu: {df.columns.tolist()}")

    df["kode_saham"] = df["kode_saham"].astype(str).str.upper()
    df["tanggal"] = pd.to_datetime(df["tanggal"], errors="coerce")
    df[close_col] = pd.to_numeric(df[close_col], errors="coerce")
    df = df.dropna(subset=["kode_saham", "tanggal", close_col]).sort_values(["kode_saham", "tanggal"])

    rows = []
    run_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    y_true_all, y_pred_all = [], []
    per_code_metrics = {}

    for code, d in df.groupby("kode_saham"):
        d = d.sort_values("tanggal")
        hist = d[close_col].to_numpy(dtype="float32")
        if len(hist) < min_history:
            continue

        n = len(hist)
        split = int(n * (1.0 - TEST_RATIO))
        start = max(lookback, split)
        y_true_c, y_pred_c = [], []

        hist_scaled_all = scale(hist, mu, sigma)

        for i in range(start, n):
            window = hist_scaled_all[i - lookback:i]
            pred_s = predict_next(model, window)
            pred = unscale(np.array([pred_s], dtype="float32"), mu, sigma)[0]
            y_true_c.append(float(hist[i]))
            y_pred_c.append(float(pred))

        if len(y_true_c):
            per_code_metrics[code] = {
                "rmse": rmse(y_true_c, y_pred_c),
                "mae": mae(y_true_c, y_pred_c),
                "mape": mape(y_true_c, y_pred_c),
                "n_test_points": int(len(y_true_c)),
            }
            y_true_all.extend(y_true_c)
            y_pred_all.extend(y_pred_c)

        # ---- forecasting future H days (recursive) ----
        last_date = d["tanggal"].iloc[-1]
        cur_hist = hist.astype("float32").copy()

        for h in range(1, horizon_days + 1):
            window = cur_hist[-lookback:]
            if len(window) < lookback:
                break
            window_s = scale(window, mu, sigma)
            pred_s = predict_next(model, window_s)
            pred = unscale(np.array([pred_s], dtype="float32"), mu, sigma)[0]

            future_date = (last_date + pd.Timedelta(days=h)).date()
            rows.append({
                "kode_saham": code,
                "tanggal": str(future_date),
                "pred_harga_close": float(pred),
                "horizon": h,
                "model_name": "pytorch_lstm_global",
                "generated_at": run_ts
            })

            cur_hist = np.append(cur_hist, float(pred))

    out = pd.DataFrame(rows)
    os.makedirs(os.path.dirname(out_csv), exist_ok=True)
    out.to_csv(out_csv, index=False)

    os.makedirs(os.path.dirname(OUT_METRICS), exist_ok=True)
    metrics = {
        "model_name": "pytorch_lstm_global",
        "close_col": close_col,
        "lookback": lookback,
        "horizon_days": horizon_days,
        "min_history": min_history,
        "test_ratio": TEST_RATIO,
        "global": {
            "rmse": rmse(y_true_all, y_pred_all),
            "mae": mae(y_true_all, y_pred_all),
            "mape": mape(y_true_all, y_pred_all),
            "n_test_points": int(len(y_true_all)),
            "n_codes_tested": int(len(per_code_metrics)),
        },
        "per_code": per_code_metrics,
        "generated_at": run_ts,
    }
    with open(OUT_METRICS, "w", encoding="utf-8") as f:
        json.dump(metrics, f, indent=2)

    print(f"Saved forecast to: {out_csv} | rows={len(out)}")
    print(f"Saved metrics  to: {OUT_METRICS}")
    return out_csv


def main():
    generate_forecast()


if __name__ == "__main__":
    main()

from train_loyalty_from_mysql import train_loyalty
from train_volatility_from_mysql import train_volatility

def main():
    print("=== TRAINING MODEL LOYALITAS (FROM OLAP MYSQL - RandomForest) ===")
    train_loyalty()

    print("\n=== TRAINING MODEL VOLATILITAS (FROM OLAP MYSQL - RandomForest) ===")
    train_volatility()

    print("\n=== SELESAI: LOYALTY + VOLATILITY (RF) ===")
    print("Catatan: LSTM dijalankan terpisah di venv (Windows).")

if __name__ == "__main__":
    main()

import os
import shutil
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]

RAW_DIR = BASE_DIR / "data_lake" / "raw"
BRONZE_DIR = BASE_DIR / "data_lake" / "bronze"


def extract_raw_to_bronze():
    if not RAW_DIR.exists():
        raise FileNotFoundError(f"RAW_DIR tidak ditemukan: {RAW_DIR}")

    os.makedirs(BRONZE_DIR, exist_ok=True)

    for file in os.listdir(RAW_DIR):
        raw_path = RAW_DIR / file
        bronze_path = BRONZE_DIR / file

        if raw_path.is_file():
            shutil.copy(raw_path, bronze_path)
            print(f"Copied {file} → bronze")


if __name__ == "__main__":
    extract_raw_to_bronze()

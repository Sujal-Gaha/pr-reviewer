#!/usr/bin/env python3
"""Reset the database files and vector storage."""

from __future__ import annotations

import shutil
from pathlib import Path

API_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = API_DIR / "data"


def reset_db() -> None:
    if DATA_DIR.exists():
        print(f"Removing data directory: {DATA_DIR}...")
        shutil.rmtree(DATA_DIR)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    print("Database and storage reset successfully.")


if __name__ == "__main__":
    reset_db()

#!/usr/bin/env python3
"""Set up the API environment: uv sync, .env creation, and secure file permissions."""

from __future__ import annotations

import subprocess
from pathlib import Path

API_DIR = Path(__file__).resolve().parent.parent


def setup_env() -> None:
    env_file = API_DIR / ".env"
    example_file = API_DIR / ".env.example"

    print("Syncing Python dependencies with uv...")
    subprocess.run(["uv", "sync"], cwd=API_DIR, check=True)

    if not env_file.exists():
        if example_file.exists():
            print("Creating apps/api/.env from .env.example...")
            env_file.write_text(example_file.read_text())
        else:
            env_file.touch()

    # Restrict permissions: 0o600
    env_file.chmod(0o600)

    # Ensure data directory exists
    data_dir = API_DIR / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    print("API setup completed successfully.")


if __name__ == "__main__":
    setup_env()

"""Recreate the shop database from shop/shop.sql.

Usage: .venv/bin/python scripts/reset_db.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agent.db import reset_db  # noqa: E402
from app.config import get_settings  # noqa: E402

if __name__ == "__main__":
    path = get_settings().db_path
    reset_db(path)
    print(f"БД пересоздана: {path}")

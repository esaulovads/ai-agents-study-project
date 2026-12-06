"""SQLite helpers: the shop database is rebuilt from shop/shop.sql."""

import sqlite3
from pathlib import Path

from app.config import ROOT

SHOP_SQL = ROOT / "shop" / "shop.sql"


def reset_db(path: str | Path) -> None:
    """Recreate the database file from shop.sql.

    The agent mutates data (refunds, certificates), so eval and tests start
    every run from a fresh file. Same loading method as in the header of shop.sql.
    """
    path = Path(path)
    if not path.is_absolute():
        path = ROOT / path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.executescript(SHOP_SQL.read_text(encoding="utf-8"))
    finally:
        conn.close()


def connect(path: str | Path) -> sqlite3.Connection:
    """Open the database; rows are accessible by column name."""
    path = Path(path)
    if not path.is_absolute():
        path = ROOT / path
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn

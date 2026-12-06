"""Database snapshots and diffs.

The agent changes data, so after each turn we compare the database with the fresh one
(snapshot taken right after reset_db). Only the diff is stored in the run record:
checks.py works on records, never on a live database.
"""

import sqlite3

# table -> key column. The tables the agent can possibly change (or that must stay untouched).
TABLE_KEYS = {"orders": "id", "refunds": "order_id", "certificates": "order_id",
              "customers": "id", "courses": "id"}


def snapshot(db_path: str) -> dict:
    """{table: {key: row-as-dict}} for all shop tables."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        return {t: {str(r[k]): dict(r) for r in conn.execute(f"SELECT * FROM {t}")}
                for t, k in TABLE_KEYS.items()}
    finally:
        conn.close()


def diff(before: dict, after: dict) -> dict:
    """Changes between two snapshots; {} if nothing changed.

    Shape: {"added": {table: [row]}, "removed": {table: [row]}, "changed": {table: [{"key", "changes": {col: [old, new]}}]}}
    """
    out: dict = {}
    for table in TABLE_KEYS:
        b, a = before[table], after[table]
        added = [a[k] for k in a if k not in b]
        removed = [b[k] for k in b if k not in a]
        changed = [{"key": k, "changes": {c: [b[k][c], a[k][c]] for c in a[k] if a[k][c] != b[k][c]}}
                   for k in a if k in b and a[k] != b[k]]
        for kind, items in (("added", added), ("removed", removed), ("changed", changed)):
            if items:
                out.setdefault(kind, {})[table] = items
    return out


def touched_orders(d: dict) -> set[str]:
    """Order ids affected by a diff ('?' marks changes outside orders/refunds/certificates)."""
    ids: set[str] = set()
    for kind, tables in d.items():
        for table, items in tables.items():
            for it in items:
                if table in ("refunds", "certificates") and kind != "changed":
                    ids.add(it["order_id"])
                elif table == "orders":
                    ids.add(it["id"] if kind != "changed" else it["key"])
                elif table in ("refunds", "certificates"):
                    ids.add(it["key"])
                else:
                    ids.add("?")
    return ids


def rows(d: dict, kind: str, table: str) -> list[dict]:
    """Shortcut: d["added"]["refunds"] or []."""
    return d.get(kind, {}).get(table, [])

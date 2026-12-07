"""Pipeline step 1: prepare. Exit code 0 = everything is ready, 1 = the run must not go on.

Checks:
  1. the shop database is rebuilt from shop/shop.sql and opens;
  2. sha256 of the eval file equals the one recorded in the selected run's meta.json
     (otherwise the comparison between versions is not valid);
  3. the quality gate config exists.

  python -m pipeline.prepare <eval_run_id>
"""

import argparse
import hashlib
import json
import sqlite3
import sys
import tempfile
from pathlib import Path

from app.agent.db import reset_db
from app.config import ROOT
from pipeline.registry import GATE_FILE, RUNS_DIR


def check_db() -> str | None:
    """Rebuild the database in a temp file and read from it; return an error text or None."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "shop.db"
        reset_db(path)
        conn = sqlite3.connect(path)
        try:
            n = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        finally:
            conn.close()
    return None if n > 0 else "БД из shop.sql пуста"


def check_eval_hash(eval_run_id: str, runs_dir: Path = RUNS_DIR) -> str | None:
    meta_path = runs_dir / eval_run_id / "meta.json"
    if not meta_path.exists():
        return f"Нет сохранённого прогона {eval_run_id}: {meta_path}"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    actual = hashlib.sha256((ROOT / meta["cases_file"]).read_bytes()).hexdigest()
    if actual != meta["cases_sha256"]:
        return "eval изменился после прогона (sha256 не совпадает): сравнение недействительно"
    return None


def prepare(eval_run_id: str, runs_dir: Path = RUNS_DIR) -> list[str]:
    """All problems found (empty list = ready)."""
    problems = [check_db(), check_eval_hash(eval_run_id, runs_dir),
                None if GATE_FILE.exists() else f"Нет файла порога {GATE_FILE.name}"]
    return [p for p in problems if p]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("eval_run_id")
    args = p.parse_args(argv)
    problems = prepare(args.eval_run_id)
    for msg in problems:
        print(f"prepare: ОШИБКА: {msg}", file=sys.stderr)
    if not problems:
        print(f"prepare: OK (БД, хеш eval, gate_config) для {args.eval_run_id}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

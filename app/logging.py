"""One JSON line per request: stdout + a file (logs/requests.jsonl).

Only technical fields are written (see FIELDS). The message text, the answer, emails, order ids,
the API key and request headers are never passed here: `log_request` takes a whitelist, so a new
sensitive field cannot slip in by accident.
"""

import json
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

from app.config import ROOT

FIELDS = ("request_id", "endpoint", "http_status", "agent_status", "error_code", "agent_version",
          "registry_version", "model_id", "tokens", "model_calls", "retries", "latency_ms")
_lock = threading.Lock()


def log_request(log_file: str, **fields) -> dict:
    record = {"ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds")}
    record.update({k: fields.get(k) for k in FIELDS})  # whitelist: unknown keys are dropped
    line = json.dumps(record, ensure_ascii=False)
    with _lock:
        print(line, file=sys.stdout, flush=True)
        try:
            path = Path(log_file) if Path(log_file).is_absolute() else ROOT / log_file
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:  # read-only filesystem etc.: stdout still has the line
            pass
    return record

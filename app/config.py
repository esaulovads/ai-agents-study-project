"""Application settings, read from environment variables (and .env if present).

Every setting has a default in code except the provider ones (key, model, URL),
so the mock adapter and the tests work without any .env file.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    model_adapter: str = "real"  # "real" | "mock"
    llm_base_url: str = ""
    # repr=False: the key must never appear in logs, tracebacks or print(settings).
    llm_api_key: str = field(default="", repr=False)
    llm_model: str = ""
    llm_timeout_s: float = 60.0
    llm_max_retries: int = 3
    llm_temperature: float = 0.0
    llm_max_tokens: int = 1024
    # Pause between model calls, set from the free-tier RPM (60 / RPM, with a margin). 0 = no pause.
    llm_min_interval_s: float = 0.0
    agent_max_steps: int = 8
    agent_version: str = "v1"  # "v1" | "v2": picks the prompt and the tool set (app/agent/versions.py)
    db_path: str = "data/shop.db"
    shop_today: str = "2026-12-15"  # "today" of the shop; all deadlines in rules.md count from it
    mlflow_tracking_uri: str = f"sqlite:///{ROOT / 'mlflow.db'}"  # SQLite: the Model Registry needs a DB backend
    # --- service (app/api.py) ---
    max_input_chars: int = 2000          # longer messages are rejected with 422 before any model call
    session_ttl_s: int = 1800            # an idle session is forgotten after 30 minutes
    max_sessions: int = 200              # the oldest session is dropped when the store is full
    max_history_messages: int = 60       # a longer dialog is refused (protects tokens and memory)
    log_file: str = "logs/requests.jsonl"
    service_commit: str = "unknown"      # git commit baked into the image (build-arg GIT_COMMIT)


def get_settings() -> Settings:
    """Build Settings from the current environment.

    Called at use time (not import time) so tests can change env variables.
    load_dotenv() does not override variables that are already set.
    """
    load_dotenv(ROOT / ".env")
    e = os.environ.get
    return Settings(
        model_adapter=e("MODEL_ADAPTER", "real"),
        llm_base_url=e("LLM_BASE_URL", ""),
        llm_api_key=e("LLM_API_KEY", ""),
        llm_model=e("LLM_MODEL", ""),
        llm_timeout_s=float(e("LLM_TIMEOUT_S", "60")),
        llm_max_retries=int(e("LLM_MAX_RETRIES", "3")),
        llm_temperature=float(e("LLM_TEMPERATURE", "0")),
        llm_max_tokens=int(e("LLM_MAX_TOKENS", "1024")),
        llm_min_interval_s=float(e("LLM_MIN_INTERVAL_S", "0")),
        agent_max_steps=int(e("AGENT_MAX_STEPS", "8")),
        agent_version=e("AGENT_VERSION", "v1"),
        db_path=e("DB_PATH", "data/shop.db"),
        shop_today=e("SHOP_TODAY", "2026-12-15"),
        mlflow_tracking_uri=e("MLFLOW_TRACKING_URI", f"sqlite:///{ROOT / 'mlflow.db'}"),
        max_input_chars=int(e("MAX_INPUT_CHARS", "2000")),
        session_ttl_s=int(e("SESSION_TTL_S", "1800")),
        max_sessions=int(e("MAX_SESSIONS", "200")),
        max_history_messages=int(e("MAX_HISTORY_MESSAGES", "60")),
        log_file=e("LOG_FILE", "logs/requests.jsonl"),
        service_commit=e("GIT_COMMIT", "unknown"),
    )

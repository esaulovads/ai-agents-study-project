"""`.env.example` must list every environment variable that app/config.py reads, and contain no secrets."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_env_example_covers_config_and_has_no_secrets():
    config = (ROOT / "app" / "config.py").read_text(encoding="utf-8")
    read_by_config = set(re.findall(r'\be\("([A-Z_]+)"', config))
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    # a variable counts as documented if it appears as NAME= (also in a commented-out line)
    documented = set(re.findall(r"^#?\s*([A-Z_]+)=", example, flags=re.M))
    assert read_by_config, "config.py parsing found nothing: the regex is stale"
    assert read_by_config <= documented, f"missing in .env.example: {sorted(read_by_config - documented)}"
    assert "AI" + "za" not in example  # split so the test file itself does not match a key scan
    assert re.search(r"^LLM_API_KEY=\s*$", example, flags=re.M), "LLM_API_KEY must be empty in .env.example"

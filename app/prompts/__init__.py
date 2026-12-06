"""Prompt loader: templates live in files with the version in the name (v1.md, v2.md...)."""

from pathlib import Path

from app.config import ROOT

PROMPTS_DIR = Path(__file__).resolve().parent


def load_prompt(version: str, today: str) -> str:
    """Read prompts/<version>.md and fill {today} and {rules} (text of shop/rules.md)."""
    template = (PROMPTS_DIR / f"{version}.md").read_text(encoding="utf-8")
    rules = (ROOT / "shop" / "rules.md").read_text(encoding="utf-8")
    # str.replace instead of str.format: rules text may contain braces.
    return template.replace("{today}", today).replace("{rules}", rules)

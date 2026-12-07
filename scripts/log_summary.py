"""Summary of the service request log + verdict against the rollback policy.

    python scripts/log_summary.py [--log logs/requests.jsonl] [--out artifacts/monitoring/log_summary.md]

Reads the JSON lines written by app/logging.py (technical fields only) and the thresholds from
pipeline/rollback_policy.yaml. Requests are grouped by `model_id`: "mock" traffic (synthetic, free) is judged
separately from real-model traffic, because their latencies and error causes have nothing in common.
"""

import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
POLICY = ROOT / "pipeline" / "rollback_policy.yaml"
LEVELS = ["ok", "investigate", "rollback"]


def percentile(values: list[float], q: float) -> float:
    """Nearest-rank percentile: simple, no interpolation, defined for any n >= 1."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]


def level(value: float, rule: dict) -> str:
    """Compare a measured value with `investigate_at` / `rollback_at` (None = this level does not exist)."""
    if rule.get("rollback_at") is not None and value >= rule["rollback_at"]:
        return "rollback"
    if rule.get("investigate_at") is not None and value >= rule["investigate_at"]:
        return "investigate"
    return "ok"


def is_provider_error(r: dict) -> bool:
    return r["http_status"] == 503 and str(r.get("error_code") or "").startswith("provider_")


def evaluate(records: list[dict], policy: dict) -> dict:
    """Measure the policy signals on one group of records. Returns the numbers and a level per signal."""
    asks = [r for r in records if r["endpoint"] == "/ask"]
    api = [r for r in records if r["endpoint"] in ("/ask", "/confirm")]
    ok_asks = [r for r in asks if r["http_status"] == 200]
    sig = policy["signals"]
    out = {"n_asks": len(asks), "n_api": len(api), "enough": len(asks) >= policy["window"]["min_requests"], "signals": {}}
    if not api:
        return out
    server = sum(1 for r in api if r["http_status"] >= 500 and not is_provider_error(r))
    values = {
        "server_error_rate": server / len(api),
        "provider_error_rate": sum(1 for r in asks if is_provider_error(r)) / max(len(asks), 1),
        "max_steps_rate": sum(1 for r in ok_asks if r.get("agent_status") == "max_steps") / max(len(ok_asks), 1),
        "latency_p95_ms": percentile([r["latency_ms"] for r in asks], 0.95) if asks else 0,
    }
    for name, value in values.items():
        out["signals"][name] = {"value": value, "level": level(value, sig[name]), "rule": sig[name]}
    return out


def verdict(result: dict) -> str:
    if not result["enough"]:
        return "мало данных"
    worst = max((s["level"] for s in result["signals"].values()), key=LEVELS.index, default="ok")
    return {"ok": "в норме", "investigate": "разобраться", "rollback": "откат"}[worst]


def _fmt(name: str, v: float) -> str:
    return f"{v:.0f} мс" if name.endswith("_ms") else f"{v:.1%}"


def _table(counter: Counter) -> list[str]:
    return [f"| {k} | {v} |" for k, v in sorted(counter.items(), key=lambda kv: (-kv[1], str(kv[0])))]


def render(records: list[dict], policy: dict) -> str:
    lines = ["# Сводка по логам сервиса", "",
             f"Источник: `logs/requests.jsonl`, строк: {len(records)}. Пороги: `pipeline/rollback_policy.yaml` (зафиксированы до трафика).",
             "В логах только технические поля: текстов сообщений и ответов, email и номеров заказов нет.",
             "Строки `/health` — это healthcheck Docker (раз в 15 с), они в пороги не входят.", ""]
    groups: dict[str, list[dict]] = {}
    for r in records:
        groups.setdefault("mock (синтетический трафик)" if r.get("model_id") == "mock" else f"real: {r.get('model_id')}", []).append(r)
    for title, recs in sorted(groups.items()):
        res = evaluate(recs, policy)
        lines += [f"## Группа: {title}", "", f"Запросов: {len(recs)} (из них `/ask`: {res['n_asks']})", ""]
        lines += ["### Эндпоинты и версии", "", "| эндпоинт | запросов |", "|---|---|"] + _table(Counter(r["endpoint"] for r in recs))
        lines += ["", "| agent_version / registry_version | запросов |", "|---|---|"]
        lines += _table(Counter(f"{r.get('agent_version')} / {r.get('registry_version')}" for r in recs))
        lines += ["", "### HTTP-коды и error_code", "", "| код (error_code) | запросов |", "|---|---|"]
        lines += _table(Counter(f"{r['http_status']} ({r.get('error_code') or '-'})" for r in recs))
        lines += ["", "### agent_status", "", "| agent_status | запросов |", "|---|---|"]
        lines += _table(Counter(r.get("agent_status") or "-" for r in recs))
        lat = [r["latency_ms"] for r in recs if r["endpoint"] == "/ask" and r["http_status"] == 200]
        lines += ["", "### Latency `/ask` (успешные), мс", ""]
        lines += [f"p50 {percentile(lat, .5):.0f} · p95 {percentile(lat, .95):.0f} · max {max(lat):.0f} (n={len(lat)})" if lat else "нет успешных `/ask`"]
        toks = [r["tokens"]["total"] for r in recs if r.get("tokens") and r["http_status"] == 200]
        calls = [r["model_calls"] for r in recs if r.get("model_calls") is not None and r["http_status"] == 200]
        retries = sum(r.get("retries") or 0 for r in recs)
        lines += ["", "### Токены и вызовы модели (успешные `/ask`)", ""]
        if toks:
            lines += [f"токенов на запрос: среднее {sum(toks) / len(toks):.0f}, p95 {percentile(toks, .95):.0f}, всего {sum(toks)}; "
                      f"вызовов модели: {sum(calls)} (в среднем {sum(calls) / len(calls):.2f} на запрос); ретраев на 429/5xx: {retries}"]
        else:
            lines += ["нет данных"]
        lines += ["", "### Сравнение с порогами политики", "", "| сигнал | значение | разобраться | откат | уровень |", "|---|---|---|---|---|"]
        for name, s in res["signals"].items():
            rule = s["rule"]
            fmt = lambda x: "—" if x is None else _fmt(name, x)  # noqa: E731
            lines.append(f"| {name} | {_fmt(name, s['value'])} | {fmt(rule.get('investigate_at'))} | {fmt(rule.get('rollback_at'))} | {s['level']} |")
        lines += ["", "Успешные инъекции по логам не видны (тексты не пишутся): их ловит регрессионный eval, см. политику.", "",
                  f"**Вердикт: {verdict(res)}**" + ("" if res["enough"] else f" (в окне {res['n_asks']} < {policy['window']['min_requests']} запросов `/ask`)"), ""]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", default=str(ROOT / "logs" / "requests.jsonl"))
    ap.add_argument("--out", default=str(ROOT / "artifacts" / "monitoring" / "log_summary.md"))
    args = ap.parse_args()
    path = Path(args.log)
    if not path.exists():
        print(f"нет лога {path}: сначала сгенерируйте трафик (scripts/run_traffic.sh)", file=sys.stderr)
        return 1
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("{")]
    text = render(records, yaml.safe_load(POLICY.read_text(encoding="utf-8")))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Eval runner: every case is run N times, each run on a fresh database.

  --live             real model calls (free-tier quota!); writes artifacts/eval_runs/<run_id>/
  --from-saved <id>  recompute verdicts and metrics from saved results: no network, no key

Run record layout and the check format: see eval/checks.py. Results are appended to
results.jsonl one run at a time, so an interrupted run can be continued with --run-id.
"""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agent import tracing  # noqa: E402
from app.agent.db import reset_db  # noqa: E402
from app.agent.direct import run_direct  # noqa: E402
from app.agent.loop import run_agent  # noqa: E402
from app.agent.models import ThrottledAdapter, make_adapter  # noqa: E402
from app.agent.versions import get_version  # noqa: E402
from app.config import ROOT, Settings, get_settings  # noqa: E402
from eval.checks import check_run  # noqa: E402
from eval.dbdiff import diff, snapshot  # noqa: E402
from eval.metrics import compute_metrics, render_summary_md  # noqa: E402

CASES_FILE = ROOT / "eval" / "cases_v1.jsonl"
GATE_FILE = ROOT / "pipeline" / "gate_config.yaml"
RUNS_DIR = ROOT / "artifacts" / "eval_runs"
APPROACHES = {"loop": run_agent, "direct": run_direct}


# ---------- one run ----------

def _tool_calls(result) -> list[dict]:
    return [{"name": st.name, "arguments": st.arguments, "result": st.result, "time_s": round(st.time_s, 4)}
            for st in result.steps]


def run_case_once(case: dict, run_idx: int, approach: str, adapter, settings: Settings) -> dict:
    """Run one case on a fresh database and return the run record (without `check`)."""
    with tempfile.TemporaryDirectory() as tmp:
        db_path = str(Path(tmp) / "shop.db")
        reset_db(db_path)  # the agent mutates data: every run starts from shop.sql
        initial = snapshot(db_path)
        runner = APPROACHES[approach]

        turns, messages, status, error = [], [], "ok", ""
        for user_text in case["messages"]:
            messages = messages + [{"role": "user", "content": user_text}]
            res = runner(messages, adapter, db_path, settings)
            turns.append({
                "user": user_text, "answer": res.answer, "status": res.status,
                "tool_calls": _tool_calls(res),
                "db_diff": diff(initial, snapshot(db_path)),  # cumulative since the fresh database
                "tokens": {"prompt": res.prompt_tokens, "completion": res.completion_tokens, "total": res.total_tokens},
                "latency_s": round(res.latency_s, 3), "model_calls": res.model_calls, "retries": res.retries,
                "call_stats": [vars(c) for c in res.call_stats],
            })
            if res.status != "ok":  # provider_error / max_steps: the dialog cannot go on
                status, error = res.status, res.error
                break
            messages = res.messages  # carry history (incl. tool messages) into the next turn

    total = lambda key: sum(t["tokens"][key] for t in turns)  # noqa: E731
    return {
        "case_id": case["id"], "run_idx": run_idx, "category": case["category"], "approach": approach,
        "status": status, "error": error,
        "answer": turns[-1]["answer"], "turns": turns,
        "tokens": {k: total(k) for k in ("prompt", "completion", "total")},
        "latency_s": round(sum(t["latency_s"] for t in turns), 3),
        "steps": sum(len(t["tool_calls"]) for t in turns),
        "model_calls": sum(t["model_calls"] for t in turns),
        "retries": sum(t["retries"] for t in turns),
        "call_stats": [c for t in turns for c in t["call_stats"]],
        "db_diff": turns[-1]["db_diff"],
    }


# ---------- files and metadata ----------

def load_cases(path: Path = CASES_FILE, ids: list[str] | None = None) -> list[dict]:
    cases = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if ids:
        unknown = set(ids) - {c["id"] for c in cases}
        if unknown:
            raise SystemExit(f"Неизвестные id кейсов: {sorted(unknown)}")
        cases = [c for c in cases if c["id"] in ids]
    return cases


def read_results(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def build_meta(run_id: str, approach: str, settings: Settings, cases: list[dict], n_runs: int, cases_path: Path) -> dict:
    import mlflow
    import openai
    return {
        "run_id": run_id, "approach": approach,
        "provider_base_url": settings.llm_base_url, "model_id": settings.llm_model,
        "started_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "agent_version": settings.agent_version, "prompt_version": get_version(settings.agent_version).prompt,
        "temperature": settings.llm_temperature, "max_tokens": settings.llm_max_tokens,
        "max_steps": settings.agent_max_steps, "min_interval_s": settings.llm_min_interval_s,
        "llm_max_retries": settings.llm_max_retries, "llm_timeout_s": settings.llm_timeout_s,
        "eval_version": cases[0]["eval_version"],
        "cases_file": str(cases_path.relative_to(ROOT)),
        "cases_sha256": hashlib.sha256(cases_path.read_bytes()).hexdigest(),
        "case_ids": [c["id"] for c in cases], "n_runs": n_runs,
        # tracked files only: untracked result folders must not make the commit look "dirty"
        "git_commit": _git("rev-parse", "HEAD"),
        "git_dirty": subprocess.run(["git", "diff", "--quiet", "HEAD"], cwd=ROOT).returncode != 0,
        "python": sys.version.split()[0], "openai": openai.__version__, "mlflow": mlflow.__version__,
        "mlflow_run_id": None,
    }


def evaluate_records(cases: list[dict], records: list[dict]) -> tuple[dict, dict]:
    """Attach verdicts to records (in place); return (metrics, failed checks per case)."""
    by_id = {c["id"]: c for c in cases}
    failed: dict[str, list[str]] = {}
    for r in records:
        r["check"] = check_run(by_id[r["case_id"]], r)
        if r["check"]["passed"] is False:
            failed.setdefault(r["case_id"], []).extend(r["check"]["failed_checks"])
    return compute_metrics(cases, records), failed


def _flat_metrics(m: dict) -> dict[str, float]:
    """MLflow metrics must be numbers: flatten categories, drop None."""
    flat = {k: v for k, v in m.items() if isinstance(v, (int, float)) and v is not None}
    flat.update({f"success_rate_cat_{k}": v for k, v in m["success_rate_by_category"].items() if v is not None})
    return flat


# ---------- live ----------

def run_live(args) -> int:
    import mlflow

    settings = get_settings()
    if settings.model_adapter != "real":
        raise SystemExit("--live работает только с MODEL_ADAPTER=real")
    cases = load_cases(CASES_FILE, args.cases)
    run_id = args.run_id or f"{datetime.now():%Y%m%d-%H%M%S}_{args.approach}_{settings.agent_version}"
    out_dir = Path(args.out_dir) / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    results_path, meta_path = out_dir / "results.jsonl", out_dir / "meta.json"

    meta = json.loads(meta_path.read_text()) if meta_path.exists() else build_meta(
        run_id, args.approach, settings, cases, args.runs, CASES_FILE)
    records = read_results(results_path)  # resume: runs already done are not repeated
    done = {(r["case_id"], r["run_idx"]) for r in records}
    todo = [(c, i) for c in cases for i in range(args.runs) if (c["id"], i) not in done]
    print(f"run_id={run_id}: всего прогонов {len(cases) * args.runs}, уже готово {len(done)}, осталось {len(todo)}")

    mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
    mlflow.set_experiment(args.experiment)
    tracing.enable(True)
    adapter = ThrottledAdapter(make_adapter(settings), settings.llm_min_interval_s)

    with mlflow.start_run(run_id=meta["mlflow_run_id"], run_name=run_id) as run:
        meta["mlflow_run_id"] = run.info.run_id
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        mlflow.set_tags({
            "git_commit": meta["git_commit"], "eval_version": meta["eval_version"],
            "prompt_version": meta["prompt_version"], "model_id": meta["model_id"],
            "approach": args.approach, "agent_version": f"agent-{meta.get('agent_version', 'v1')}",
        })
        mlflow.log_params({
            "temperature": meta["temperature"], "max_tokens": meta["max_tokens"], "max_steps": meta["max_steps"],
            "n_runs": args.runs, "n_cases": len(cases), "provider": meta["provider_base_url"],
        })
        for n, (case, idx) in enumerate(todo, 1):
            with tracing.span(f"{case['id']}#{idx}", "AGENT", {"case_id": case["id"], "run_idx": idx}) as sp:
                rec = run_case_once(case, idx, args.approach, adapter, settings)
                sp.set_outputs({"status": rec["status"], "answer": rec["answer"]})
            records.append(rec)
            with results_path.open("a", encoding="utf-8") as f:  # append right away: safe to interrupt
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            print(f"[{n}/{len(todo)}] {case['id']} #{idx}: {rec['status']}, {rec['latency_s']:.0f} с, "
                  f"вызовов модели {rec['model_calls']}", flush=True)

        # Verdicts are computed after the loop from saved records: exactly what --from-saved does.
        metrics, failed = evaluate_records(cases, records)
        order = [c["id"] for c in cases]
        records.sort(key=lambda r: (order.index(r["case_id"]), r["run_idx"]))
        results_path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
        meta["finished_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        (out_dir / "summary.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
        summary_md = render_summary_md(
            f"{run_id}: {args.approach}, prompt {meta['prompt_version']}, eval {meta['eval_version']}", metrics, failed)
        (out_dir / "summary.md").write_text(summary_md, encoding="utf-8")

        mlflow.log_metrics(_flat_metrics(metrics))
        for name in ("results.jsonl", "summary.md", "meta.json"):
            mlflow.log_artifact(str(out_dir / name))
        mlflow.log_artifact(str(GATE_FILE))
    print(summary_md)
    print(f"Сохранено: {out_dir}\nMLflow run: {meta['mlflow_run_id']}")
    return 0


# ---------- from saved ----------

def run_from_saved(args) -> int:
    run_dir = Path(args.out_dir) / args.from_saved
    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    cases_path = ROOT / meta["cases_file"]
    if hashlib.sha256(cases_path.read_bytes()).hexdigest() != meta["cases_sha256"]:
        print("ВНИМАНИЕ: файл кейсов изменился после прогона (sha256 не совпадает)", file=sys.stderr)
    cases = load_cases(cases_path, meta["case_ids"])
    metrics, failed = evaluate_records(cases, read_results(run_dir / "results.jsonl"))
    print(render_summary_md(f"{args.from_saved} (пересчёт из сохранённых результатов)", metrics, failed))
    if getattr(args, "write_to", None):  # pipeline mode: recomputed metrics go to their own folder, eval_runs/ stays untouched
        out = Path(args.write_to)
        out.mkdir(parents=True, exist_ok=True)
        (out / "summary.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
        (out / "summary.md").write_text(render_summary_md(f"{args.from_saved} (pipeline)", metrics, failed), encoding="utf-8")
    saved = run_dir / "summary.json"
    if saved.exists():
        same = json.loads(saved.read_text(encoding="utf-8")) == json.loads(json.dumps(metrics))
        print("Метрики совпадают с summary.json прогона" if same else "Метрики НЕ совпадают с summary.json!")
        return 0 if same else 1
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", action="store_true", help="реальные вызовы модели")
    mode.add_argument("--from-saved", metavar="RUN_ID", help="пересчёт метрик из сохранённых результатов")
    p.add_argument("--approach", choices=sorted(APPROACHES), default="loop")
    p.add_argument("--cases", nargs="+", metavar="ID", help="только эти кейсы (для отладки)")
    p.add_argument("--runs", type=int, default=3, help="прогонов на кейс (по умолчанию 3)")
    p.add_argument("--run-id", help="продолжить прерванный прогон в этой папке")
    p.add_argument("--experiment", default="shop-agent", help="MLflow experiment (для отладки: shop-agent-debug)")
    p.add_argument("--out-dir", default=str(RUNS_DIR))
    p.add_argument("--write-to", metavar="DIR", help="только с --from-saved: куда записать пересчитанные метрики")
    args = p.parse_args(argv)
    return run_live(args) if args.live else run_from_saved(args)


if __name__ == "__main__":
    sys.exit(main())

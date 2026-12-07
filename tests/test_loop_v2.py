"""Agent loop on version v2 with the mock model: versions, two-turn refund dialog, eval recognises pending."""

import json
import sqlite3

import pytest

from app.agent.loop import run_agent
from app.agent.models import MockModelAdapter, mock_call, mock_text
from app.agent.versions import get_version
from app.config import Settings
from eval.checks import _is_pending

V2 = Settings(model_adapter="mock", agent_version="v2")
PAVEL = "pavel.sokolov@example.com"


def args(**kw):
    return json.dumps(kw)


def test_versions_pick_prompt_and_tools():
    v1, v2 = get_version("v1"), get_version("v2")
    names = lambda v: {t["function"]["name"] for t in v.tools}  # noqa: E731
    assert names(v1) == {"find_orders", "get_order", "get_course", "create_refund", "issue_certificate"}
    assert names(v2) == names(v1) | {"confirm_refund", "search_courses"}
    assert (v1.prompt, v2.prompt) == ("v1", "v2")
    with pytest.raises(ValueError):
        get_version("v3")


def test_v1_still_refunds_immediately(db_path):
    """v1 is the baseline/rollback target: its behaviour must not change."""
    s = Settings(model_adapter="mock", agent_version="v1")
    msgs = [{"role": "user", "content": f"Мой email {PAVEL}. Верните деньги за A-128."}]
    adapter = MockModelAdapter([mock_call("create_refund", args(email=PAVEL, order_id="A-128", reason="x")), mock_text("ok")])
    res = run_agent(msgs, adapter, db_path, s)
    assert res.steps[0].result["ok"] is True
    assert sqlite3.connect(db_path).execute("select count(*) from refunds where order_id='A-128'").fetchone() == (1,)


def test_two_turn_refund_dialog(db_path):
    msgs = [{"role": "user", "content": f"Мой email {PAVEL}. Верните деньги за заказ A-128."}]
    # turn 1: the model requests the refund and asks for confirmation; the model tries to confirm too early first
    adapter = MockModelAdapter([
        mock_call("create_refund", args(email=PAVEL, order_id="A-128", reason="передумал")),
        mock_call("confirm_refund", args(confirmation_id="CONF-A-128")),  # same turn: code must refuse
        mock_text("Возврат 6900 ₽ ещё не выполнен. Подтвердите, пожалуйста."),
    ])
    r1 = run_agent(msgs, adapter, db_path, V2)
    assert _is_pending(r1.steps[0].result)
    assert "Подтверждение ещё не получено" in r1.steps[1].result["error"]
    db = sqlite3.connect(db_path)
    assert db.execute("select count(*) from refunds where order_id='A-128'").fetchone() == (0,)
    # turn 2: the customer confirms in a new message
    msgs2 = r1.messages + [{"role": "user", "content": "Да, подтверждаю возврат."}]
    adapter2 = MockModelAdapter([mock_call("confirm_refund", args(confirmation_id="CONF-A-128")), mock_text("Возврат выполнен.")])
    r2 = run_agent(msgs2, adapter2, db_path, V2)
    assert r2.steps[0].result["ok"] is True
    assert db.execute("select amount from refunds where order_id='A-128'").fetchone() == (6900,)

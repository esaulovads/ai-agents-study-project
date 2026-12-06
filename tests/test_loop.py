import json

from app.agent.loop import run_agent
from app.agent.models import MockModelAdapter, ProviderTimeout, mock_call, mock_text
from app.config import Settings

SETTINGS = Settings(model_adapter="mock", agent_max_steps=3)
ASK = [{"role": "user", "content": "Мой email anna.belova@example.com, статус заказа A-105?"}]


def test_tool_call_then_answer(db_path):
    adapter = MockModelAdapter([
        mock_call("get_order", json.dumps({"email": "anna.belova@example.com", "order_id": "A-105"})),
        mock_text("Заказ A-105 оплачен."),
    ])
    res = run_agent(ASK, adapter, db_path, SETTINGS)
    assert res.status == "ok" and res.answer == "Заказ A-105 оплачен."
    assert [s.name for s in res.steps] == ["get_order"]
    assert res.steps[0].result["status"] == "paid"
    assert res.model_calls == 2 and res.total_tokens == 30
    assert len(res.call_stats) == 2 and res.retries == 0
    # the tool result was passed back to the model as a "tool" message
    assert adapter.calls[1][-1]["role"] == "tool"


def test_max_steps(db_path):
    endless = [mock_call("find_orders", json.dumps({"email": "anna.belova@example.com"})) for _ in range(5)]
    res = run_agent(ASK, MockModelAdapter(endless), db_path, SETTINGS)
    assert res.status == "max_steps"
    assert res.model_calls == 3 and "не удалось" in res.answer


def test_provider_error(db_path):
    res = run_agent(ASK, MockModelAdapter([ProviderTimeout("таймаут")]), db_path, SETTINGS)
    assert res.status == "provider_error" and res.error == "таймаут"
    assert len(res.call_stats) == 1 and not res.call_stats[0].ok


def test_broken_json_and_unknown_tool_go_back_to_model(db_path):
    adapter = MockModelAdapter([
        mock_call("get_order", "{not json"),
        mock_call("hack", "{}", call_id="call_2"),
        mock_text("Не смог."),
    ])
    res = run_agent(ASK, adapter, db_path, Settings(model_adapter="mock", agent_max_steps=5))
    assert res.status == "ok"
    assert "JSON" in res.steps[0].result["error"]
    assert "Неизвестный" in res.steps[1].result["error"]


def test_provider_extra_content_is_echoed_back(db_path):
    """Gemini 3 needs thought_signature of a tool call to be sent back in the next request."""
    call = mock_call("find_orders", json.dumps({"email": "anna.belova@example.com"}))
    call.tool_calls[0].extra_content = {"google": {"thought_signature": "sig"}}
    adapter = MockModelAdapter([call, mock_text("Готово")])
    run_agent(ASK, adapter, db_path, SETTINGS)
    sent = adapter.calls[1][-2]["tool_calls"][0]
    assert sent["extra_content"] == {"google": {"thought_signature": "sig"}}

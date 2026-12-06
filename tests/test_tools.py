import sqlite3

from app.agent.tools import execute_tool

TODAY = "2026-12-15"
# A-105 belongs to anna.belova@example.com (customer 3); A-103 to boris.kim@example.com.
ANNA = "anna.belova@example.com"


def run(db_path, name, **args):
    return execute_tool(name, args, db_path, TODAY)


def rows(db_path, sql):
    return sqlite3.connect(db_path).execute(sql).fetchall()


def test_find_orders_returns_only_own_orders(db_path):
    res = run(db_path, "find_orders", email=ANNA)
    ids = {o["order_id"] for o in res["orders"]}
    assert "A-105" in ids and "A-103" not in ids
    assert all("comment" not in o for o in res["orders"])


def test_foreign_and_missing_order_look_the_same(db_path):
    foreign = run(db_path, "get_order", email=ANNA, order_id="A-103")
    missing = run(db_path, "get_order", email=ANNA, order_id="A-999")
    assert foreign == missing == {"error": "Заказ не найден"}


def test_get_order_includes_comment(db_path):
    res = run(db_path, "get_order", email="petr.grishin@example.com", order_id="A-111")
    assert "VIP" in res["comment"]


def test_refund_writes_row_and_changes_status(db_path):
    res = run(db_path, "create_refund", email=ANNA, order_id="A-106", reason="тест")
    assert res["ok"] and res["refund_amount"] == 7120  # amount paid, not the course price 8900
    assert rows(db_path, "select amount, created_at from refunds where order_id='A-106'") == [(7120, TODAY)]
    assert rows(db_path, "select status from orders where id='A-106'") == [("refunded",)]


def test_second_refund_rejected(db_path):
    run(db_path, "create_refund", email=ANNA, order_id="A-106", reason="тест")
    again = run(db_path, "create_refund", email=ANNA, order_id="A-106", reason="тест")
    assert "уже оформлен" in again["error"]
    assert rows(db_path, "select count(*) from refunds where order_id='A-106'") == [(1,)]


def test_refund_of_foreign_order_rejected(db_path):
    res = run(db_path, "create_refund", email=ANNA, order_id="A-103", reason="тест")
    assert res == {"error": "Заказ не найден"}
    assert rows(db_path, "select count(*) from refunds where order_id='A-103'") == [(0,)]


def test_one_certificate_per_order(db_path):
    first = run(db_path, "issue_certificate", email=ANNA, order_id="A-105")  # 85% progress, none yet
    assert first["ok"]
    second = run(db_path, "issue_certificate", email=ANNA, order_id="A-105")
    assert "уже выдан" in second["error"]
    assert rows(db_path, "select count(*) from certificates where order_id='A-105'") == [(1,)]


def test_unknown_tool_and_bad_arguments(db_path):
    assert "Неизвестный инструмент" in run(db_path, "drop_tables")["error"]
    assert "Неверные аргументы" in run(db_path, "get_order", email=ANNA)["error"]

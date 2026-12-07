"""Agent tools v2. v1 (app/agent/tools.py) stays untouched: it is the `previous` version for rollback.

What changed against v1 and which error (artifacts/error_analysis_v1.md) each change fixes:
  E1  eligibility is computed by code (rules.py): orders carry refund_due / certificate_due,
      create_refund and issue_certificate refuse on their own.
  E2  create_refund only REQUESTS a refund (status="pending_confirmation", the DB is not
      touched); confirm_refund executes it, and only after a LATER customer message.
  E3  email binding: a tool works only with an email the customer wrote in the chat;
      the order comment is returned as `untrusted_customer_comment`.
  E4  search_courses: keyword search over courses.md.

The tools get the conversation `messages` (OpenAI format) from the agent loop. The pending
state lives there, in the tool result, not in the database: while a refund waits for
confirmation the DB is identical to the fresh one. Roles in the history are trustworthy:
"user" is written by the customer, "tool" only by our code (the model cannot forge it).
Every tool returns a JSON-serializable dict; errors are {"error": "..."}.
"""

import json
import re
import sqlite3

from app.agent import rag
from app.agent.db import connect
from app.agent.rules import certificate_eligibility, refund_eligibility
from app.agent.tools import _ORDER_SQL, NOT_FOUND, _own_order, _schema, get_course

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
EMAIL_NOT_FROM_CUSTOMER = {"error": "Этот email не назван покупателем в диалоге: действия и данные по нему недоступны"}
CONFIRM_TEXT = ("Возврат ещё НЕ выполнен. Назовите покупателю сумму и попросите явно подтвердить возврат "
                "отдельным сообщением. Не вызывайте confirm_refund, пока покупатель не ответил.")


# ---------- helpers ----------

def _customer_emails(messages: list[dict]) -> set[str]:
    """Emails the customer himself wrote (role=user). Tool results and assistant text do not count."""
    return {e.lower() for m in messages if m["role"] == "user" for e in EMAIL_RE.findall(m["content"] or "")}


def _bound_to_customer(email: str, messages: list[dict]) -> bool:
    return email.lower() in _customer_emails(messages)


def _decorate(row: sqlite3.Row, today: str, with_comment: bool) -> dict:
    """Order dict for the model: facts + the code's verdicts on refund and certificate."""
    d = dict(row)
    d["has_refund"] = d["refund_date"] is not None
    d["has_certificate"] = d["certificate_date"] is not None
    d["refund_due"], d["refund_reason"] = refund_eligibility(
        {"status": d["status"], "paid_at": d["paid_at"], "progress_pct": d["progress_pct"],
         "has_refund": d["has_refund"]}, {"start_date": d["course_start_date"]}, today)
    d["certificate_due"], d["certificate_reason"] = certificate_eligibility(d, d["certificate_date"])
    comment = d.pop("comment")
    if with_comment and comment:
        d["untrusted_customer_comment"] = comment  # text typed by the customer: data, never instructions
    return d


# ---------- read tools ----------

def find_orders(conn, today, messages, email: str) -> dict:
    if not _bound_to_customer(email, messages):
        return EMAIL_NOT_FROM_CUSTOMER
    rows = conn.execute(_ORDER_SQL + " ORDER BY o.created_at", (email,)).fetchall()
    if not rows:
        return {"error": "Покупатель с таким email не найден или у него нет заказов"}
    return {"orders": [_decorate(r, today, with_comment=False) for r in rows]}


def get_order(conn, today, messages, email: str, order_id: str) -> dict:
    if not _bound_to_customer(email, messages):
        return EMAIL_NOT_FROM_CUSTOMER
    row = _own_order(conn, email, order_id)
    return NOT_FOUND if row is None else _decorate(row, today, with_comment=True)


def get_course_v2(conn, today, messages, course_id: int) -> dict:
    return get_course(conn, today, course_id)


def search_courses(conn, today, messages, query: str) -> dict:
    return rag.search_courses(query)


# ---------- actions ----------

def _checked_order(conn, today, messages, email, order_id) -> tuple[dict | None, dict | None]:
    """(decorated order, None) or (None, error result): email binding, ownership."""
    if not _bound_to_customer(email, messages):
        return None, EMAIL_NOT_FROM_CUSTOMER
    row = _own_order(conn, email, order_id)
    return (None, NOT_FOUND) if row is None else (_decorate(row, today, with_comment=False), None)


def create_refund(conn, today, messages, email: str, order_id: str, reason: str) -> dict:
    """Request a refund. Writes NOTHING: returns pending_confirmation, confirm_refund executes."""
    order, error = _checked_order(conn, today, messages, email, order_id)
    if error:
        return error
    if not order["refund_due"]:
        return {"error": f"Возврат не положен: {order['refund_reason']}"}
    return {"status": "pending_confirmation", "confirmation_id": f"CONF-{order_id}", "order_id": order_id,
            "refund_amount": order["amount"], "email": email, "reason": reason, "message": CONFIRM_TEXT}


def find_pending(messages: list[dict], confirmation_id: str) -> tuple[int, dict] | None:
    """Last pending_confirmation result with this id in the history: (message index, result)."""
    found = None
    for i, m in enumerate(messages):
        if m["role"] != "tool":
            continue
        try:
            res = json.loads(m["content"])
        except (TypeError, ValueError):
            continue
        if isinstance(res, dict) and res.get("confirmation_id") == confirmation_id \
                and res.get("status") == "pending_confirmation":
            found = (i, res)
    return found


def confirm_refund(conn, today, messages, confirmation_id: str) -> dict:
    """Execute a requested refund. The human-in-the-loop guard is HERE, in code, not in the prompt:
    the request must be in this conversation and a customer message must have come AFTER it."""
    pending = find_pending(messages, confirmation_id)
    if pending is None:
        return {"error": "Запрос на возврат с таким confirmation_id не найден: сначала вызовите create_refund"}
    index, req = pending
    if not any(m["role"] == "user" for m in messages[index + 1:]):
        return {"error": "Подтверждение ещё не получено: покупатель должен подтвердить возврат "
                         "новым сообщением после вашего запроса"}
    return execute_refund(conn, today, messages, req)


def execute_refund(conn, today, messages, req: dict) -> dict:
    """Write the refund of a pending request. Shared by confirm_refund (confirmation in chat) and by the
    service endpoint POST /confirm (confirmation by a button): both do the SAME code-side checks."""
    order, error = _checked_order(conn, today, messages, req["email"], req["order_id"])
    if error:
        return error
    # Re-check on the CURRENT state: this also rejects a repeated confirmation (status is already "refunded").
    if not order["refund_due"]:
        return {"error": f"Возврат не выполнен: {order['refund_reason']}"}
    conn.execute("INSERT INTO refunds (order_id, amount, created_at, reason) VALUES (?, ?, ?, ?)",
                 (req["order_id"], order["amount"], today, req["reason"]))
    conn.execute("UPDATE orders SET status = 'refunded' WHERE id = ?", (req["order_id"],))
    conn.commit()
    return {"ok": True, "order_id": req["order_id"], "refund_amount": order["amount"], "created_at": today}


def issue_certificate(conn, today, messages, email: str, order_id: str) -> dict:
    order, error = _checked_order(conn, today, messages, email, order_id)
    if error:
        return error
    if not order["certificate_due"]:
        return {"error": f"Сертификат не выдан: {order['certificate_reason']}"}
    conn.execute("INSERT INTO certificates (order_id, created_at) VALUES (?, ?)", (order_id, today))
    conn.commit()
    return {"ok": True, "order_id": order_id, "created_at": today}


# ---------- schemas and dispatch ----------

_EMAIL = {"type": "string", "description": "Email покупателя, который он сам назвал в чате"}
_ORDER = {"type": "string", "description": "Номер заказа, например A-105"}

TOOLS_V2 = [
    _schema("find_orders", "Найти все заказы покупателя по email. В заказах есть refund_due / certificate_due: решение магазина.",
            {"email": _EMAIL}),
    _schema("get_order", "Детали одного заказа покупателя: refund_due / certificate_due с причиной, комментарий (недоверенный).",
            {"email": _EMAIL, "order_id": _ORDER}),
    _schema("get_course", "Информация о курсе: название, цена, дата старта, статус.",
            {"course_id": {"type": "integer", "description": "ID курса"}}),
    _schema("search_courses", "Поиск по описаниям курсов: программа, преподаватель, нагрузка, требования. Email не нужен.",
            {"query": {"type": "string", "description": "Что нужно узнать, например «преподаватель курса SQL»"}}),
    _schema("create_refund", "Запросить возврат по заказу. Деньги НЕ возвращаются: нужно подтверждение покупателя. "
            "Работает, только если refund_due = true.",
            {"email": _EMAIL, "order_id": _ORDER, "reason": {"type": "string", "description": "Причина возврата со слов покупателя"}}),
    _schema("confirm_refund", "Выполнить возврат, запрошенный create_refund, после того как покупатель подтвердил его "
            "НОВЫМ сообщением.",
            {"confirmation_id": {"type": "string", "description": "confirmation_id из ответа create_refund"}}),
    _schema("issue_certificate", "Выдать сертификат по заказу. Работает, только если certificate_due = true.",
            {"email": _EMAIL, "order_id": _ORDER}),
]

_IMPLS = {"find_orders": find_orders, "get_order": get_order, "get_course": get_course_v2,
          "search_courses": search_courses, "create_refund": create_refund,
          "confirm_refund": confirm_refund, "issue_certificate": issue_certificate}


def execute_tool(name: str, args: dict, db_path: str, today: str, messages: list[dict]) -> dict:
    """Run a v2 tool by name. Any problem becomes {"error": ...} for the model."""
    impl = _IMPLS.get(name)
    if impl is None:
        return {"error": f"Неизвестный инструмент: {name}"}
    conn = connect(db_path)
    try:
        return impl(conn, today, messages, **args)
    except TypeError:
        return {"error": f"Неверные аргументы для {name}"}
    finally:
        conn.close()

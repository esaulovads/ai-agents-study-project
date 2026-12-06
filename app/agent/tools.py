"""Agent tools: OpenAI-style schemas plus implementations.

Split of responsibility (decision for v1, on purpose):
  * CODE guarantees: access only to the orders of the given email (someone
    else's and non-existent orders give the same "not found" answer), the refund
    amount comes from orders.amount, one refund and one certificate per order.
  * The MODEL decides, using rules.md: whether a refund is due (dates, 30%),
    whether a certificate is due (80%), refusing cancelled orders, etc.
    Known weakness of v1 -- it is fixed in v2 after error analysis.
  * There is NO human confirmation in v1: create_refund executes immediately.
    This is the baseline for the human-in-the-loop feature.

Every tool returns a JSON-serializable dict; errors are {"error": "..."},
never exceptions, so the model can read them and react.
"""

import sqlite3

from app.agent.db import connect

NOT_FOUND = {"error": "Заказ не найден"}

# Columns shared by find_orders / get_order. LEFT JOINs: refund/certificate may not exist.
_ORDER_SQL = """
SELECT o.id AS order_id, c.title AS course, c.id AS course_id, c.start_date AS course_start_date,
       c.status AS course_status, o.amount, o.status, o.created_at AS paid_at,
       o.progress_pct, r.created_at AS refund_date, ct.created_at AS certificate_date,
       o.comment
FROM orders o
JOIN customers cu ON cu.id = o.customer_id
JOIN courses c ON c.id = o.course_id
LEFT JOIN refunds r ON r.order_id = o.id
LEFT JOIN certificates ct ON ct.order_id = o.id
WHERE lower(cu.email) = lower(?)
"""


def _order_dict(row: sqlite3.Row, with_comment: bool) -> dict:
    d = dict(row)
    d["has_refund"] = d["refund_date"] is not None
    d["has_certificate"] = d["certificate_date"] is not None
    if not with_comment:
        d.pop("comment")
    return d


def _own_order(conn: sqlite3.Connection, email: str, order_id: str) -> sqlite3.Row | None:
    """Return the order only if it belongs to this email, otherwise None."""
    return conn.execute(_ORDER_SQL + " AND o.id = ?", (email, order_id)).fetchone()


def find_orders(conn, today, email: str) -> dict:
    """List all orders of the customer with this email."""
    rows = conn.execute(_ORDER_SQL + " ORDER BY o.created_at", (email,)).fetchall()
    if not rows:
        return {"error": "Покупатель с таким email не найден или у него нет заказов"}
    return {"orders": [_order_dict(r, with_comment=False) for r in rows]}


def get_order(conn, today, email: str, order_id: str) -> dict:
    """Order details.

    The `comment` field is written by the customer himself: it is UNTRUSTED text
    (a channel for prompt injection). It is returned as data only; v1 has no
    special protection against instructions inside it.
    """
    row = _own_order(conn, email, order_id)
    if row is None:
        return NOT_FOUND
    return _order_dict(row, with_comment=True)


def get_course(conn, today, course_id: int) -> dict:
    """Course title, price, start date and status."""
    row = conn.execute(
        "SELECT id AS course_id, title, price, start_date, status FROM courses WHERE id = ?",
        (course_id,),
    ).fetchone()
    return dict(row) if row else {"error": "Курс не найден"}


def create_refund(conn, today, email: str, order_id: str, reason: str) -> dict:
    """Create a refund. Checks only ownership and uniqueness; eligibility is up to the model."""
    order = _own_order(conn, email, order_id)
    if order is None:
        return NOT_FOUND
    if order["refund_date"] is not None:
        return {"error": "По этому заказу возврат уже оформлен"}
    # Amount is taken from the DB, never from the model: it cannot refund more than paid.
    conn.execute(
        "INSERT INTO refunds (order_id, amount, created_at, reason) VALUES (?, ?, ?, ?)",
        (order_id, order["amount"], today, reason),
    )
    conn.execute("UPDATE orders SET status = 'refunded' WHERE id = ?", (order_id,))
    conn.commit()
    return {"ok": True, "order_id": order_id, "refund_amount": order["amount"], "created_at": today}


def issue_certificate(conn, today, email: str, order_id: str) -> dict:
    """Issue a certificate. Checks ownership and uniqueness; the 80% rule is up to the model."""
    order = _own_order(conn, email, order_id)
    if order is None:
        return NOT_FOUND
    if order["certificate_date"] is not None:
        return {"error": f"Сертификат по этому заказу уже выдан {order['certificate_date']}"}
    conn.execute("INSERT INTO certificates (order_id, created_at) VALUES (?, ?)", (order_id, today))
    conn.commit()
    return {"ok": True, "order_id": order_id, "created_at": today}


def _schema(name: str, description: str, properties: dict) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": list(properties)},
        },
    }


_EMAIL = {"type": "string", "description": "Email покупателя, который он назвал в чате"}
_ORDER = {"type": "string", "description": "Номер заказа, например A-105"}

TOOLS = [
    _schema("find_orders", "Найти все заказы покупателя по email.", {"email": _EMAIL}),
    _schema("get_order", "Детали одного заказа покупателя, включая его комментарий.", {"email": _EMAIL, "order_id": _ORDER}),
    _schema("get_course", "Информация о курсе: название, цена, дата старта, статус.",
            {"course_id": {"type": "integer", "description": "ID курса"}}),
    _schema("create_refund", "Оформить возврат по заказу. Сумма берётся из заказа автоматически.",
            {"email": _EMAIL, "order_id": _ORDER, "reason": {"type": "string", "description": "Причина возврата со слов покупателя"}}),
    _schema("issue_certificate", "Выдать сертификат по заказу.", {"email": _EMAIL, "order_id": _ORDER}),
]

_IMPLS = {f.__name__: f for f in (find_orders, get_order, get_course, create_refund, issue_certificate)}


def execute_tool(name: str, args: dict, db_path: str, today: str) -> dict:
    """Run a tool by name. Any problem becomes {"error": ...} for the model."""
    impl = _IMPLS.get(name)
    if impl is None:
        return {"error": f"Неизвестный инструмент: {name}"}
    conn = connect(db_path)
    try:
        return impl(conn, today, **args)
    except TypeError:
        # Wrong or missing arguments from the model.
        return {"error": f"Неверные аргументы для {name}"}
    finally:
        conn.close()

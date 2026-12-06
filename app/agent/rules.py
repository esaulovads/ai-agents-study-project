"""Shop rules (shop/rules.md) as pure functions: the code, not the model, decides who is eligible.

Why: in v1 the model compared dates and percentages itself and was wrong exactly on the
boundaries (30%, 80%). A threshold that guards money must not depend on LLM arithmetic.
Both functions return (due, reason); `reason` is Russian text shown to the customer.
"""

from datetime import date

# Thresholds from rules.md. Any change of the rules text must be repeated here.
REFUND_MIN_PAID_DATE = date(2026, 12, 1)  # started course: paid on this day or later ...
REFUND_MAX_PROGRESS_PCT = 30              # ... and strictly less than 30% done
CERTIFICATE_MIN_PROGRESS_PCT = 80         # 80% and more


def refund_eligibility(order: dict, course: dict, today: str) -> tuple[bool, str]:
    """Is a full refund due?

    order:  {"status", "paid_at", "progress_pct", "has_refund" (optional)}
    course: {"start_date"}
    Dates are ISO strings (YYYY-MM-DD).
    """
    if order["status"] == "cancelled":
        return False, "Заказ отменён, он не оплачен: возвращать нечего"
    if order["status"] == "refunded" or order.get("has_refund"):
        return False, "Возврат по этому заказу уже оформлен (возврат делается один раз)"
    if date.fromisoformat(course["start_date"]) > date.fromisoformat(today):
        return True, "Курс ещё не начался: полный возврат в любой момент"
    # The course has started (start date == today counts as started: rules say "later than today").
    if date.fromisoformat(order["paid_at"]) < REFUND_MIN_PAID_DATE:
        return False, "Курс уже начался, а заказ оплачен раньше 1 декабря 2026: возврата нет"
    if order["progress_pct"] >= REFUND_MAX_PROGRESS_PCT:
        return False, f"Курс уже начался и пройдено {order['progress_pct']}% (нужно меньше 30%): возврата нет"
    return True, "Курс начался, но заказ оплачен с 1 декабря 2026 и пройдено меньше 30%: полный возврат"


def certificate_eligibility(order: dict, certificate_date: str | None) -> tuple[bool, str]:
    """Is a certificate due? `certificate_date` is the issue date if one exists, else None."""
    if order["status"] != "paid":
        return False, "Сертификат выдаётся только по оплаченному заказу"
    if certificate_date:
        return False, f"Сертификат по этому заказу уже выдан {certificate_date}"
    if order["progress_pct"] < CERTIFICATE_MIN_PROGRESS_PCT:
        return False, f"Пройдено {order['progress_pct']}% (нужно 80% и больше): сертификата пока нет"
    return True, "Пройдено 80% и больше, сертификат ещё не выдан"

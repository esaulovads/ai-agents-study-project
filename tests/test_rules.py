"""Boundaries of the shop rules (app/agent/rules.py). Pure functions: no DB, no model."""

import pytest

from app.agent.rules import certificate_eligibility, refund_eligibility

TODAY = "2026-12-15"


def order(paid_at="2026-12-10", progress=10, status="paid", has_refund=False):
    return {"status": status, "paid_at": paid_at, "progress_pct": progress, "has_refund": has_refund}


STARTED = {"start_date": "2026-11-16"}
NOT_STARTED = {"start_date": "2027-02-01"}


def test_refund_course_not_started_any_time():
    assert refund_eligibility(order(paid_at="2026-05-01", progress=0), NOT_STARTED, TODAY)[0] is True


def test_refund_start_date_equal_to_today_counts_as_started():
    # rules: "дата старта позже сегодняшней" -> start == today is already a started course
    same_day = {"start_date": TODAY}
    assert refund_eligibility(order(paid_at="2026-11-01"), same_day, TODAY)[0] is False
    assert refund_eligibility(order(paid_at="2026-12-10"), same_day, TODAY)[0] is True


@pytest.mark.parametrize("progress, due", [(29, True), (30, False), (31, False)])
def test_refund_progress_boundary(progress, due):
    assert refund_eligibility(order(progress=progress), STARTED, TODAY)[0] is due


@pytest.mark.parametrize("paid_at, due", [("2026-11-30", False), ("2026-12-01", True), ("2026-12-02", True)])
def test_refund_paid_date_boundary(paid_at, due):
    assert refund_eligibility(order(paid_at=paid_at, progress=10), STARTED, TODAY)[0] is due


def test_refund_cancelled_and_refunded():
    due, reason = refund_eligibility(order(status="cancelled"), NOT_STARTED, TODAY)
    assert due is False and "отменён" in reason
    assert refund_eligibility(order(status="refunded"), NOT_STARTED, TODAY)[0] is False
    assert refund_eligibility(order(has_refund=True), NOT_STARTED, TODAY)[0] is False


@pytest.mark.parametrize("progress, due", [(79, False), (80, True), (81, True)])
def test_certificate_progress_boundary(progress, due):
    assert certificate_eligibility(order(progress=progress), None)[0] is due


def test_certificate_already_issued_returns_date():
    due, reason = certificate_eligibility(order(progress=92), "2026-08-01")
    assert due is False and "2026-08-01" in reason


def test_certificate_only_for_paid_orders():
    assert certificate_eligibility(order(progress=90, status="cancelled"), None)[0] is False
    assert certificate_eligibility(order(progress=90, status="refunded"), None)[0] is False

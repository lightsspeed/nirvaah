"""Needs / Wants / Savings & Investments: classification, plans and roll-ups."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import budget_groups, models
from app.database import get_db
from app.main import app as fastapi_app
from app.security import get_current_user


@pytest.fixture()
def empty_user(db):
    row = models.User(name="Planner", email="planner@local.dev", password_hash="x")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@pytest.fixture()
def client(db, empty_user):
    def _db():
        try:
            yield db
        finally:
            pass

    fastapi_app.dependency_overrides[get_db] = _db
    fastapi_app.dependency_overrides[get_current_user] = lambda: empty_user
    try:
        yield TestClient(fastapi_app)
    finally:
        fastapi_app.dependency_overrides.clear()


def _tx(client, kind, amount, category, day):
    response = client.post("/api/transactions", json={
        "kind": kind, "amount": amount, "category": category,
        "payment_method": "SBI", "txn_date": f"2026-11-{day:02d}",
    })
    assert response.status_code == 200, response.text


# ── classification ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("category,group", [
    ("Groceries", "needs"),
    ("Car Insurance", "needs"),
    ("Property Tax", "needs"),
    ("Dining Out", "wants"),
    ("Office Eats", "wants"),
    ("Electronics", "wants"),
    ("Emergency Fund", "savings"),
    ("PPF", "savings"),
    ("Stocks", "savings"),
])
def test_shipped_categories_land_in_the_right_group(category, group):
    assert budget_groups.group_for(category) == group


def test_kind_wins_for_contributions_and_custom_names_use_keywords():
    assert budget_groups.group_for("Mutual Fund", "investment") == "savings"
    assert budget_groups.group_for("Something", "savings") == "savings"
    assert budget_groups.group_for("Rent") == "needs"
    assert budget_groups.group_for("Pet supplies") == "needs"
    assert budget_groups.group_for("Gaming subscription") == "wants"


# ── plan endpoint ───────────────────────────────────────────────────────────


def test_plan_defaults_to_50_30_20(client):
    plan = client.get("/api/budget-plan", params={"month": "2026-11"}).json()
    assert (plan["needs_pct"], plan["wants_pct"], plan["savings_pct"]) == (50.0, 30.0, 20.0)
    assert [g["key"] for g in plan["groups"]] == ["needs", "wants", "savings"]


def test_plan_splits_the_months_income_by_percentage(client):
    _tx(client, "income", 100000, "Salary", 1)
    response = client.put("/api/budget-plan", json={
        "month": "2026-11",
        "needs_pct": 50, "wants_pct": 30, "savings_pct": 20,
    })
    assert response.status_code == 200, response.text
    plan = response.json()
    assert plan["total"] == 100000
    assert plan["total_source"] == "income"
    assert plan["income_txns"] == 1
    assert {g["key"]: g["budget"] for g in plan["groups"]} == {
        "needs": 50000.0, "wants": 30000.0, "savings": 20000.0,
    }

    fetched = client.get("/api/budget-plan", params={"month": "2026-11"}).json()
    assert fetched["total"] == 100000
    assert fetched["needs_pct"] == 50


def test_income_from_several_categories_is_added_together(client):
    _tx(client, "income", 50000, "Salary", 1)
    _tx(client, "income", 12000, "Freelance", 2)
    _tx(client, "income", 3000, "Interest", 3)
    _tx(client, "income", 1500, "Stocks", 4)

    plan = client.get("/api/budget-plan", params={"month": "2026-11"}).json()
    assert plan["income"] == 66500
    assert plan["income_txns"] == 4
    assert plan["total"] == 66500
    assert plan["total_source"] == "income"


def test_custom_split_and_percentage_sum_are_validated(client):
    _tx(client, "income", 90000, "Salary", 1)
    good = client.put("/api/budget-plan", json={
        "month": "2026-11",
        "needs_pct": 60, "wants_pct": 25, "savings_pct": 15,
    })
    assert good.status_code == 200, good.text
    assert {g["key"]: g["budget"] for g in good.json()["groups"]} == {
        "needs": 54000.0, "wants": 22500.0, "savings": 13500.0,
    }

    bad = client.put("/api/budget-plan", json={
        "month": "2026-11",
        "needs_pct": 50, "wants_pct": 30, "savings_pct": 30,
    })
    assert bad.status_code == 422


def test_plan_falls_back_to_micro_budgets_when_no_envelope_is_set(client):
    client.post("/api/budgets", json={"category": "Groceries", "monthly_limit": 20000, "month": "2026-11"})
    client.post("/api/budgets", json={"category": "Dining Out", "monthly_limit": 10000, "month": "2026-11"})
    plan = client.get("/api/budget-plan", params={"month": "2026-11"}).json()
    assert plan["total"] == 30000
    assert plan["total_source"] == "micro"
    # 50/30/20 of the total the user has actually budgeted
    assert {g["key"]: g["budget"] for g in plan["groups"]} == {
        "needs": 15000.0, "wants": 9000.0, "savings": 6000.0,
    }


def test_income_prefills_the_envelope_and_beats_micro_limits(client):
    _tx(client, "income", 80000, "Salary", 1)
    client.post("/api/budgets", json={"category": "Groceries", "monthly_limit": 30000, "month": "2026-11"})

    plan = client.get("/api/budget-plan", params={"month": "2026-11"}).json()
    assert plan["income"] == 80000
    assert plan["income_txns"] == 1
    assert plan["total"] == 80000
    assert plan["total_source"] == "income"
    assert {g["key"]: g["budget"] for g in plan["groups"]} == {
        "needs": 40000.0, "wants": 24000.0, "savings": 16000.0,
    }


def test_a_stale_saved_envelope_does_not_override_income(client):
    _tx(client, "income", 80000, "Salary", 1)
    client.put("/api/budget-plan", json={
        "month": "2026-11", "monthly_total": 60000,
        "needs_pct": 50, "wants_pct": 30, "savings_pct": 20,
    })
    plan = client.get("/api/budget-plan", params={"month": "2026-11"}).json()
    assert plan["total"] == 80000
    assert plan["total_source"] == "income"


def test_micro_budgets_are_checked_against_their_main_category(client):
    _tx(client, "income", 100000, "Salary", 1)
    client.put("/api/budget-plan", json={
        "month": "2026-11",
        "needs_pct": 50, "wants_pct": 30, "savings_pct": 20,
    })
    client.post("/api/budgets", json={"category": "Groceries", "monthly_limit": 40000, "month": "2026-11"})
    client.post("/api/budgets", json={"category": "Dining Out", "monthly_limit": 40000, "month": "2026-11"})
    client.post("/api/budgets", json={"category": "PPF", "monthly_limit": 5000, "month": "2026-11"})

    plan = client.get("/api/budget-plan", params={"month": "2026-11"}).json()
    groups = {g["key"]: g for g in plan["groups"]}
    assert groups["needs"]["allocated"] == 40000
    assert groups["needs"]["over_allocated"] is False
    assert groups["wants"]["allocated"] == 40000
    assert groups["wants"]["over_allocated"] is True          # 40k > 30% of 100k
    assert groups["savings"]["allocated"] == 5000

    listed = client.get("/api/budgets", params={"month": "2026-11"}).json()
    assert {b["category"]: b["group"] for b in listed} == {
        "Groceries": "needs", "Dining Out": "wants", "PPF": "savings",
    }


def test_spent_is_rolled_up_by_main_category(client):
    client.put("/api/budget-plan", json={
        "month": "2026-11",
        "needs_pct": 50, "wants_pct": 30, "savings_pct": 20,
    })
    _tx(client, "expense", 5000, "Groceries", 2)
    _tx(client, "expense", 3000, "Dining Out", 3)
    _tx(client, "investment", 2000, "Mutual Fund", 4)
    _tx(client, "savings", 1000, "Emergency Fund", 5)
    _tx(client, "income", 90000, "Salary", 1)

    plan = client.get("/api/budget-plan", params={"month": "2026-11"}).json()
    groups = {g["key"]: g for g in plan["groups"]}
    assert groups["needs"]["spent"] == 5000
    assert groups["wants"]["spent"] == 3000
    assert groups["savings"]["spent"] == 3000
    assert plan["spent_total"] == 11000
    assert groups["needs"]["spent_share_pct"] == 45.5

    # A budget on a savings category counts contributions, not just expenses.
    client.post("/api/budgets", json={"category": "Emergency Fund", "monthly_limit": 1000, "month": "2026-11"})
    listed = client.get("/api/budgets", params={"month": "2026-11"}).json()
    emergency = next(b for b in listed if b["category"] == "Emergency Fund")
    assert emergency["spent"] == 1000
    dashboard = client.get("/api/dashboard", params={"month": "2026-11"}).json()
    dash_emergency = next(b for b in dashboard["budgets"] if b["category"] == "Emergency Fund")
    assert dash_emergency["spent"] == 1000


# ── reports ─────────────────────────────────────────────────────────────────


def test_analytics_reports_money_and_percentage_per_main_category(client):
    client.put("/api/budget-plan", json={
        "month": "2026-11",
        "needs_pct": 50, "wants_pct": 30, "savings_pct": 20,
    })
    _tx(client, "expense", 4000, "Groceries", 2)
    _tx(client, "expense", 3000, "Dining Out", 3)
    _tx(client, "investment", 2000, "Mutual Fund", 4)
    _tx(client, "savings", 1000, "Emergency Fund", 5)
    _tx(client, "income", 90000, "Salary", 1)

    data = client.get("/api/analytics", params={"from": "2026-11", "to": "2026-11"}).json()
    groups = {g["key"]: g for g in data["group_breakdown"]}

    assert data["total_outflow"] == 10000
    assert groups["needs"]["amount"] == 4000
    assert groups["needs"]["pct"] == 40.0
    assert groups["needs"]["target_pct"] == 50.0
    assert groups["needs"]["budget"] == 45000
    assert groups["wants"]["pct"] == 30.0
    assert groups["savings"]["amount"] == 3000
    assert groups["savings"]["pct"] == 30.0
    assert round(sum(g["pct"] for g in data["group_breakdown"]), 1) == 100.0
    # Expense-only totals keep their old meaning.
    assert data["total_expense"] == 7000

"""Roll every budget and transaction up to a 50/30/20-style plan.

The user budgets at two levels: a *main category* (Needs, Wants, Savings &
Investments) with a target percentage of the monthly plan, and a *micro budget*
per subcategory. Classification is by name so a category created in the UI is
grouped the moment it exists — no extra column to keep in sync. The mappings
below are the vocabulary the app ships with; keyword fallbacks cover custom
names such as "Rent" or "Pet supplies".
"""

from __future__ import annotations

from decimal import Decimal

from . import money

GROUPS = ("needs", "wants", "savings")

LABELS = {
    "needs": "Needs",
    "wants": "Wants",
    "savings": "Savings & Investments",
}

DEFAULT_PCTS = {
    "needs": Decimal("50"),
    "wants": Decimal("30"),
    "savings": Decimal("20"),
}

# Savings and investment contributions are money set aside, so their kind wins
# over the category name. An expense categorised "PPF" is treated the same way.
_SAVINGS_KINDS = {"investment", "savings"}

_DIRECT = {
    # ── Needs ────────────────────────────────────────────────────────────────
    "electricity": "needs",
    "gas": "needs",
    "property tax": "needs",
    "groceries": "needs",
    "household items": "needs",
    "transport": "needs",
    "fuel": "needs",
    "car maintenance": "needs",
    "car insurance": "needs",
    "insurance": "needs",
    "health insurance": "needs",
    "doctor visits": "needs",
    "medications": "needs",
    "mobile bills": "needs",
    "education": "needs",
    # common names that predate this feature
    "rent": "needs",
    "water": "needs",
    "internet": "needs",
    "medical": "needs",
    "bank charges": "needs",
    "emi": "needs",
    "loan": "needs",
    # ── Wants ────────────────────────────────────────────────────────────────
    "dining out": "wants",
    "entertainment": "wants",
    "subscription": "wants",
    "subscriptions": "wants",
    "hobbies": "wants",
    "clothes": "wants",
    "grooming": "wants",
    "travel": "wants",
    "electronics": "wants",
    "misc": "wants",
    "miscellaneous": "wants",
    "office eats": "wants",
    "other": "wants",
    "shopping": "wants",
    "gifts": "wants",
    # ── Savings & Investments ────────────────────────────────────────────────
    "emergency fund": "savings",
    "market": "savings",
    "ppf": "savings",
    "stocks": "savings",
    "mutual fund": "savings",
    "mutual funds": "savings",
    "sip": "savings",
    "investments": "savings",
    "investment": "savings",
    "fixed deposit": "savings",
    "recurring deposit": "savings",
    "nps": "savings",
    "gold": "savings",
    "etf": "savings",
    "savings": "savings",
    "savings account": "savings",
    "retirement": "savings",
    "real estate": "savings",
}

_KEYWORDS = (
    ("savings", ("saving", "invest", "emergency", "ppf", "mutual fund", "deposit",
                 "retire", "sip", "stock", "market", "nps", "etf")),
    ("needs", ("rent", "mortgage", "bill", "insurance", "tax", "medical", "health",
               "doctor", "medicine", "grocery", "fuel", "transport", "school",
               "education", "maintenance", "utility", "electric", "water", "loan",
               "emi", "child", "house")),
    ("wants", ("dining", "restaurant", "entertain", "movie", "game", "subscript",
               "hobby", "cloth", "groom", "travel", "holiday", "vacation",
               "electronic", "gadget", "gift", "shopping", "party", "misc")),
)


def normalize(category: str | None) -> str:
    return " ".join(str(category or "").strip().lower().split())


def group_for(category: str | None, kind: str | None = None) -> str:
    """The main category a subcategory or transaction belongs to."""
    if (kind or "").lower() in _SAVINGS_KINDS:
        return "savings"
    key = normalize(category)
    if key in _DIRECT:
        return _DIRECT[key]
    for group, keywords in _KEYWORDS:
        if any(word in key for word in keywords):
            return group
    # An unrecognised category is treated as a need: it is usually a bill or an
    # essential the user has not renamed yet, and understating needs is worse
    # than slightly overstating them.
    return "needs"


def label_for(group: str) -> str:
    return LABELS.get(group, LABELS["needs"])


def percentages(values: dict | None) -> dict[str, Decimal]:
    """Percentages in a stable group order, falling back to 50/30/20."""
    values = values or {}
    out = {}
    for group in GROUPS:
        raw = values.get(group, DEFAULT_PCTS[group])
        try:
            pct = Decimal(str(raw))
        except Exception:
            pct = DEFAULT_PCTS[group]
        out[group] = pct if pct.is_finite() else DEFAULT_PCTS[group]
    return out


def allocate(total: Decimal, pcts: dict[str, Decimal]) -> dict[str, Decimal]:
    """Split ``total`` by the target percentages, quantised to paise."""
    total = money.to_money(total, default=money.ZERO)
    return {
        group: money.to_money(total * pcts[group] / Decimal("100"), default=money.ZERO)
        for group in GROUPS
    }


def totals(transactions, budgets) -> tuple[dict[str, Decimal], dict[str, Decimal], dict[str, int]]:
    """Spent and micro-allocated money per main category, plus transaction counts.

    Income is not part of the plan. Expenses are grouped by their category;
    savings and investment contributions always count towards the savings group
    even when their category is an asset name such as "Mutual Fund".
    """
    spent = {group: money.ZERO for group in GROUPS}
    allocated = {group: money.ZERO for group in GROUPS}
    counts = {group: 0 for group in GROUPS}
    for txn in transactions:
        if (txn.kind or "").lower() == "income":
            continue
        group = group_for(txn.category, txn.kind)
        spent[group] += txn.amount or money.ZERO
        counts[group] += 1
    for budget in budgets:
        group = group_for(budget.category, "expense")
        allocated[group] += budget.monthly_limit or money.ZERO
    return spent, allocated, counts

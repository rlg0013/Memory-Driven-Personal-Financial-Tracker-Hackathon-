"""Cash-flow rules shared by import previews, historical records and reports."""
import re
from collections import Counter
from datetime import date, timedelta

FLOWS = {
    "credit": ("income", "refund", "cashback", "transfer_in", "other_credit"),
    "debit": ("spending", "transfer_out"),
}
REASONS = {
    "manual": "Selected during import",
    "refund": "Refund or reimbursement wording",
    "reward": "Cashback or reward wording",
    "transfer": "Explicit transfer or own-account wording",
    "earnings": "Earnings wording or income category",
    "unknown": "Unidentified credit, excluded from income",
    "purchase": "Debit without a transfer marker",
}


def classify(direction, merchant, category, text="", override=None):
    if override:
        if override not in FLOWS[direction]:
            raise ValueError("invalid_flow")
        return override, "manual"
    words = " ".join((merchant.replace("_", " "), text)).lower()
    credit = direction == "credit"
    if credit and re.search(r"\b(refund(?:ed)?|reimburse(?:ment|d)?)\b", words):
        return "refund", "refund"
    if credit and re.search(r"\b(cash[ -]?back|rewards?)\b", words):
        return "cashback", "reward"
    # Payment rails alone (UPI, IMPS, NEFT) cannot identify a transfer.
    if re.search(r"\b(?:self transfer|own (?:account|a/c)|my (?:account|a/c)|to self|from self)\b", words):
        return ("transfer_in" if credit else "transfer_out"), "transfer"
    if credit and (category == "income" or re.search(r"\b(salary|payroll|wages|freelance|pension|bonus)\b", words)):
        return "income", "earnings"
    if re.search(r"\btransfer(?:s|red)?\b", words):
        return ("transfer_in" if credit else "transfer_out"), "transfer"
    return ("other_credit", "unknown") if credit else ("spending", "purchase")


def annotate(tx, text="", override=None):
    flow, reason = classify(tx["type"], tx["merchant"], tx["category"], text, override)
    tx.update(flow=flow, flow_reason=REASONS[reason])
    return reason


def summarize(rows, month):
    """All amounts stay in integer paise until the JSON boundary."""
    totals = Counter()
    categories = Counter()
    count = 0
    for tx in rows:
        if tx["month"] != month:
            continue
        count += 1
        amount = tx["amount_paise"]
        totals[tx["flow"]] += amount
        totals[tx["type"]] += amount
        if tx["flow"] == "spending":
            categories[tx["category"]] += amount
    return {
        "month": month,
        "transaction_count": count,
        "total_income": totals["income"] / 100,
        "total_spent": totals["spending"] / 100,
        "total_credits": totals["credit"] / 100,
        "total_debits": totals["debit"] / 100,
        "net": (totals["credit"] - totals["debit"]) / 100,
        "income_less_spending": (totals["income"] - totals["spending"]) / 100,
        "by_flow": {key: totals[key] / 100 for flows in FLOWS.values() for key in flows},
        "by_category": {key: value / 100 for key, value in categories.items()},
    }


def spending_change(rows, month):
    """Attribute month-on-month movement to categories, including new and vanished ones."""
    previous = (date.fromisoformat(month + "-01") - timedelta(days=1)).strftime("%Y-%m")
    amounts = {previous: Counter(), month: Counter()}
    for tx in rows:
        if tx["month"] in amounts and tx["flow"] == "spending":
            amounts[tx["month"]][tx["category"]] += tx["amount_paise"]
    before, now = amounts[previous], amounts[month]
    if not before or not now:
        return None
    changes = [(key, now[key] - before[key]) for key in sorted(now.keys() | before.keys())]
    changes.sort(key=lambda item: -abs(item[1]))
    return {
        "previous": previous,
        "delta": (sum(now.values()) - sum(before.values())) / 100,
        "drivers": [{"category": key, "delta": delta / 100} for key, delta in changes if delta],
    }

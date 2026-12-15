"""
agent.py - CatMoney Financial Intelligence Agent

Architecture:
  - Uses OpenRouter when available for AI-powered financial insights.
  - Falls back to deterministic local answers when the upstream model is rate-limited.
"""

from __future__ import annotations

import calendar
import os
import re
import time

import httpx
from config import EXTERNAL_AI

from memory_graph import (
    get_transaction_history,
    get_goals_context,
    get_monthly_summary,
    get_recurring_patterns,
    get_spending_context,
)

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "") if EXTERNAL_AI else ""
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
MODEL = "nvidia/nemotron-3-super-120b-a12b:free"

SYSTEM_PERSONA = (
    "You are CatMoney, a smart and friendly personal finance assistant for Indian users. "
    "You analyze real transaction data from the user's memory graph and give concise, "
    "actionable financial advice. Use Rs for currency. Be warm but direct. "
    "Use bullet points and bold text for clarity. Keep responses under 150 words."
)

RATE_LIMIT_MESSAGE = (
    "The AI provider is rate-limiting requests right now, so I switched to a local answer "
    "based on your stored transactions."
)


def _format_inr(amount: float) -> str:
    return f"Rs {amount:,.2f}"


def _monthly_answer(question):
    """Keep explicit month totals deterministic even if an AI provider is configured."""
    if not re.search(r"\b(spend|spent|spending|income|earn(?:ed)?|cashback|refunds?|transfers?|net|cash flow|credits?|debits?)\b", question, re.I):
        return None
    months = set(re.findall(r"\b(20\d\d-(?:0[1-9]|1[0-2]))\b", question))
    for index in range(1, 13):
        pattern = rf"\b(?:{calendar.month_name[index]}|{calendar.month_abbr[index]})\s+(20\d\d)\b"
        months.update(f"{year}-{index:02d}" for year in re.findall(pattern, question, re.I))
    if len(months) != 1:
        return None
    month = months.pop()
    summary = get_monthly_summary(month)
    if not summary["transaction_count"]:
        return f"No transactions recorded for {month}."
    flows = summary["by_flow"]
    lines = [
        f"**{month} · Recorded totals**",
        f"Spending {_format_inr(summary['total_spent'])} · Income {_format_inr(summary['total_income'])}",
        f"Credits {_format_inr(summary['total_credits'])} · Debits {_format_inr(summary['total_debits'])}",
        f"Net cash flow {_format_inr(summary['net'])}",
    ]
    for key in ("refund", "cashback", "transfer_in", "transfer_out", "other_credit"):
        if flows[key]:
            lines.append(f"{key.replace('_', ' ').capitalize()} {_format_inr(flows[key])}")
    change = summary["spending_change"]
    if change and change["drivers"]:
        top = change["drivers"][0]
        lines.append(f"Largest spending change since {change['previous']}: "
                     f"{top['category'].replace('_', ' ')} {_format_inr(top['delta'])}.")
    return "\n".join(lines)


def _top_categories(transactions: list[dict], limit: int = 3) -> list[tuple[str, float]]:
    totals: dict[str, float] = {}
    for tx in transactions:
        if tx["flow"] != "spending":
            continue
        totals[tx["category"]] = totals.get(tx["category"], 0.0) + tx["amount"]
    return sorted(totals.items(), key=lambda item: item[1], reverse=True)[:limit]


def _top_merchants(transactions: list[dict], limit: int = 3) -> list[tuple[str, float]]:
    totals: dict[str, float] = {}
    for tx in transactions:
        if tx["flow"] != "spending":
            continue
        totals[tx["merchant"]] = totals.get(tx["merchant"], 0.0) + tx["amount"]
    return sorted(totals.items(), key=lambda item: item[1], reverse=True)[:limit]


def _local_finance_answer(question: str, patterns: str) -> str:
    transactions = get_transaction_history()
    for tx in transactions:
        tx["amount"] = tx["amount_paise"] / 100
    total_spent = sum(tx["amount_paise"] for tx in transactions if tx["flow"] == "spending") / 100
    total_income = sum(tx["amount_paise"] for tx in transactions if tx["flow"] == "income") / 100
    net = sum(tx["amount_paise"] * (1 if tx["type"] == "credit" else -1) for tx in transactions) / 100
    top_categories = _top_categories(transactions)
    top_merchants = _top_merchants(transactions)
    q = question.lower()

    lines = ["**All recorded months**"]

    if "most" in q and ("spend" in q or "spent" in q):
        if not top_categories:
            lines.append("No spending recorded.")
        if top_categories:
            category, amount = top_categories[0]
            lines.append(f"**Biggest spending category:** {category.replace('_', ' ')} at {_format_inr(amount)}.")
        if top_merchants:
            merchant, amount = top_merchants[0]
            lines.append(f"**Highest-spend merchant:** {merchant} at {_format_inr(amount)}.")
    elif "income" in q or "earn" in q:
        lines.append(f"**Total income tracked:** {_format_inr(total_income)}.")
        lines.append(f"**Net cash flow:** {_format_inr(net)}.")
    elif "save" in q or "savings" in q or "cut" in q:
        if top_categories:
            formatted = ", ".join(
                f"{category.replace('_', ' ')} ({_format_inr(amount)})"
                for category, amount in top_categories
            )
            lines.append(f"**Best places to cut first:** {formatted}.")
        lines.append("**Fastest win:** reduce repeat debit categories before cutting essentials.")
    else:
        lines.append(
            f"**Tracked summary:** spent {_format_inr(total_spent)}, income {_format_inr(total_income)}, net {_format_inr(net)}."
        )
        if top_categories:
            formatted = ", ".join(
                f"{category.replace('_', ' ')} ({_format_inr(amount)})"
                for category, amount in top_categories
            )
            lines.append(f"**Top categories:** {formatted}.")

    if patterns and patterns != "No dominant patterns found yet.":
        pattern_lines = [line.strip("- ").strip() for line in patterns.splitlines() if line.strip()]
        if pattern_lines:
            lines.append(f"**Recent pattern signal:** {pattern_lines[0]}")

    if not transactions:
        return (
            "I could not build a local answer because there are no stored transaction memories yet."
        )

    return "\n".join(lines)


_last_ai_result = "untested"


def ai_status() -> str:
    if not EXTERNAL_AI:
        return "disabled"
    if not OPENROUTER_API_KEY.strip():
        return "missing_key"
    return _last_ai_result


def _local_notice(error_code):
    return {
        "disabled": "Local mode. External AI is off.",
        "missing_key": "Local mode. OpenRouter needs an API key.",
        "rate_limit": RATE_LIMIT_MESSAGE,
    }.get(error_code, "The AI request failed. Using local records.")


def _call_ai(messages: list[dict], max_tokens: int = 2048) -> tuple[str | None, str | None]:
    global _last_ai_result
    status = ai_status()
    if status in {"disabled", "missing_key"}:
        return None, status
    answer, error = _request_ai(messages, max_tokens)
    _last_ai_result = "success" if answer else ("rate_limit" if error == "rate_limit" else "failed")
    return answer, error


def _request_ai(messages: list[dict], max_tokens: int = 2048) -> tuple[str | None, str | None]:
    """Call the AI model via OpenRouter API.

    Returns `(content, error_code)`. When the upstream is rate-limited, content is `None`
    and error_code is `"rate_limit"` so callers can degrade gracefully.
    """
    if not OPENROUTER_API_KEY:
        return None, "missing_api_key"

    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
        "X-Title": "CatMoney",
    }
    payload = {
        "model": MODEL,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": 0.7,
    }

    for attempt in range(2):
        try:
            response = httpx.post(OPENROUTER_URL, json=payload, headers=headers, timeout=60.0)
            response.raise_for_status()
            data = response.json()
            message = data["choices"][0]["message"]

            content = message.get("content")
            if isinstance(content, str) and content.strip():
                return content, None
            return None, "empty_response"
        except httpx.HTTPStatusError as error:
            status_code = error.response.status_code
            if status_code == 429:
                if attempt == 0:
                    time.sleep(1.5)
                    continue
                print(f"OpenRouter rate limited request: {error.response.text[:300]}")
                return None, "rate_limit"

            print(f"OpenRouter HTTP error {status_code}: {error.response.text[:300]}")
            return None, f"http_{status_code}"
        except Exception as error:
            print(f"OpenRouter API error [{type(error).__name__}]: {error}")
            return None, "network_error"

    return None, "unknown_error"


def generate_monthly_report(month: str) -> dict:
    summary = get_monthly_summary(month)
    spending_context = get_spending_context(month=month)

    prompt = (
        f"Here is the user's financial summary for {month}:\n"
        f"- Total Spent: Rs {summary.get('total_spent', 0)}\n"
        f"- Total Income: Rs {summary.get('total_income', 0)}\n"
        f"- Flow breakdown: {summary['by_flow']}\n"
        "Refunds, rewards and transfers are not earnings. Net includes all credits and debits.\n"
        f"- Net: Rs {summary.get('net', 0)}\n"
        f"- Categories: {summary.get('by_category', {})}\n"
        f"- Transaction Count: {summary.get('transaction_count', 0)}\n\n"
        f"Detailed transactions:\n{spending_context}\n\n"
        "Generate a concise monthly financial report with sections: "
        "OVERVIEW, PATTERNS, and WATCH OUT."
    )

    messages = [
        {"role": "system", "content": SYSTEM_PERSONA},
        {"role": "user", "content": prompt},
    ]
    report, error_code = _call_ai(messages)
    if not report:
        report = (
            f"{_local_notice(error_code)}\n\n"
            f"**Overview:** spent {_format_inr(summary.get('total_spent', 0))}, "
            f"earned {_format_inr(summary.get('total_income', 0))}, "
            f"net {_format_inr(summary.get('net', 0))}.\n"
            f"**Watch out:** top categories were {summary.get('by_category', {}) or 'not available'}."
        )

    return {
        "month": month,
        "summary": summary,
        "report": report,
    }


def detect_and_explain_patterns() -> dict:
    hub_context = get_recurring_patterns()

    prompt = (
        "Here are the user's recent transactions from their memory graph:\n"
        f"{hub_context}\n\n"
        "Analyze these transactions and identify:\n"
        "1. Recurring spending patterns\n"
        "2. Potential savings opportunities\n"
        "3. Any warning signs in their spending behavior\n"
        "Format each insight with a short bold title."
    )

    messages = [
        {"role": "system", "content": SYSTEM_PERSONA},
        {"role": "user", "content": prompt},
    ]
    insights, error_code = _call_ai(messages)
    if not insights:
        local_summary = _local_finance_answer("Summarize my spending patterns", hub_context)
        prefix = _local_notice(error_code)
        insights = f"{prefix}\n\n{local_summary}"

    return {
        "hub_summary": hub_context,
        "insights": insights,
    }


def create_savings_plan(goal_text: str, weeks: int = 6) -> str:
    spending_context = get_spending_context()
    goals_context = get_goals_context()

    prompt = (
        f"The user wants to save for: '{goal_text}' in {weeks} weeks.\n\n"
        f"Their recent spending:\n{spending_context}\n\n"
        f"Their existing goals:\n{goals_context}\n\n"
        "Create a realistic, actionable savings plan with sections:\n"
        "REALITY CHECK, EASY WINS, WEEK-BY-WEEK TARGET, and BIGGEST RISK."
    )

    messages = [
        {"role": "system", "content": SYSTEM_PERSONA},
        {"role": "user", "content": prompt},
    ]
    plan, error_code = _call_ai(messages)
    if plan:
        return plan

    local_plan = _local_finance_answer(f"How can I save for {goal_text}?", "")
    prefix = _local_notice(error_code)
    return f"{prefix}\n\n{local_plan}"


def ask_catmoney(question: str, history: list = None) -> tuple[str, list]:
    spending_context = get_spending_context()
    patterns = get_recurring_patterns()

    system_msg = (
        f"{SYSTEM_PERSONA}\n\n"
        f"The user's recent transaction data:\n{spending_context}\n\n"
        f"Spending patterns:\n{patterns}"
    )

    clean_history = list(history or [])
    messages = [{"role": "system", "content": system_msg}]

    for msg in clean_history:
        messages.append({"role": msg["role"], "content": msg["content"]})

    messages.append({"role": "user", "content": question})

    answer = _monthly_answer(question)
    if not answer:
        answer, error_code = _call_ai(messages)
    if not answer:
        answer = _local_finance_answer(question, patterns)
        answer = f"{_local_notice(error_code)}\n\n{answer}"

    clean_history.append({"role": "user", "content": question})
    clean_history.append({"role": "assistant", "content": answer})

    return answer, clean_history[-10:]


if __name__ == "__main__":
    print("=== CatMoney Agent (OpenRouter with local fallback) ===")

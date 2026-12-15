"""Offline API regression checks using only synthetic SMS and disposable storage."""

import json
import re
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import agent
import main
import memory_graph


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(memory_graph, "LOCAL_DB_FILE", str(tmp_path / "test.json"))
    monkeypatch.setattr(main, "_sessions", {})
    monkeypatch.setattr(agent, "OPENROUTER_API_KEY", "")
    monkeypatch.setitem(sys.modules, "anthropic", None)
    with TestClient(main.app) as api:
        yield api


@pytest.fixture
def seeded(client):
    payload = json.loads((ROOT / "data/mock_sms.json").read_text(encoding="utf-8"))
    response = client.post("/sms/ingest", json=payload)
    response.raise_for_status()
    assert response.json()["parsed"] == response.json()["stored"] == 48
    return payload


def summary(client, month):
    response = client.get(f"/summary/{month}")
    response.raise_for_status()
    return response.json()


def test_sample_import(client, seeded):
    assert len({row["id"] for row in seeded["messages"]}) == 48
    assert sum(summary(client, m)["transaction_count"] for m in ("2026-01", "2026-02")) == 48


@pytest.mark.parametrize("month,spent,credits,net", [
    ("2026-01", 31363, 60300, 28937),
    ("2026-02", 36594, 62450, 25856),
])
def test_monthly_cash_flow(client, seeded, month, spent, credits, net):
    result = summary(client, month)
    assert result["transaction_count"] == 24
    assert result["total_spent"] == sum(result["by_category"].values()) == spent
    assert result["total_credits"] == credits
    assert result["total_income"] == {"2026-01": 58500, "2026-02": 61200}[month]
    assert result["total_debits"] == spent
    assert result["net"] == net


def test_reimport(client, seeded):
    before = [summary(client, m) for m in ("2026-01", "2026-02")]
    for _ in range(9):
        result = client.post("/sms/ingest", json=seeded).raise_for_status().json()
        assert (result["stored"], result["duplicates"]) == (0, 48)
    assert [summary(client, m) for m in ("2026-01", "2026-02")] == before


def test_paise(client):
    client.post("/sms/single", json={
        "text": "INR 12.75 debited at ZOMATO", "date": "2026-03-01"
    }).raise_for_status()
    assert summary(client, "2026-03")["total_spent"] == 12.75


def test_unrelated_sms(client):
    response = client.post("/sms/single", json={"text": "hello", "date": "2026-03-01"})
    if response.status_code not in (400, 422):
        response.raise_for_status()
    assert summary(client, "2026-03")["transaction_count"] == 0


def test_embedded_date(client):
    client.post("/sms/single", json={
        "text": "INR 500 debited at ZOMATO on 2024-01-01"
    }).raise_for_status()
    assert summary(client, "2024-01")["total_spent"] == 500


def test_january_chat(client, seeded):
    response = client.post("/chat", json={"question": "How much did I spend in January 2026?"})
    response.raise_for_status()
    assert re.search(r"\b31,?363\b", response.json()["answer"])

def test_preview_and_conflicting_ids(client):
    msg = {"id": "same", "text": "INR 50 debited at UBER", "date": "2026-02-10"}
    payload = {"messages": [msg, msg, dict(msg, text="INR 60 debited at UBER"), dict(msg, id="other")]}
    preview = client.post("/sms/ingest?preview=true", json=payload).json()
    assert preview["actions"] == ["eligible", "duplicate", "conflict", "eligible"]
    assert preview["stored"] == 0
    assert not Path(memory_graph.LOCAL_DB_FILE).with_suffix(".sqlite3").exists()
    result = client.post("/sms/ingest", json=payload).json()
    assert (result["stored"], result["duplicates"], result["conflicts"]) == (2, 1, 1)
    assert summary(client, "2026-02")["total_spent"] == 100
    assert client.post("/sms/single", json=msg).json()["memory"]["action"] == "duplicate"
    assert client.post("/sms/single", json=payload["messages"][2]).status_code == 409


def test_concurrent_retries(client):
    from concurrent.futures import ThreadPoolExecutor

    def submit(_):
        msg = {"text": "INR 19.99 debited at UBER", "date": "2026-02-10"}
        return client.post("/sms/single", json=msg).raise_for_status().json()["memory"]["action"]

    with ThreadPoolExecutor(max_workers=5) as pool:
        actions = list(pool.map(submit, range(10)))
    assert actions.count("created") == 1
    assert actions.count("duplicate") == 9
    assert summary(client, "2026-02")["total_spent"] == 19.99


@pytest.mark.parametrize("text,reason", [
    ("INR 100 debited at UBER. Transaction failed", "not_completed"),
    ("INR 100 debited at UBER was reversed", "reversal"),
    ("INR 100 credited to USER. Reversal of failed txn", "not_completed"),
    ("INR 50 debited at UBER pending confirmation", "unconfirmed"),
    ("INR 50 debited at UBER on 31/02/2026", "invalid_date"),
    ("INR 50 debited at UBER on 2026-02-12", "conflicting_dates"),
    ("INR 50 debited from A/C XX1234", "missing_merchant"),
    ("INR 50 debited at UBER and INR 20 credited to YOU", "multiple_transactions"),
    ("INR 0 credited to USER", "invalid_amount"),
    ("INR 13.567 debited at UBER", "unrecognized_transaction"),
    ("Debited INR 123,45 at STORE", "unrecognized_transaction"),
    ("Your available balance is INR 200", "unrecognized_transaction"),
])
def test_no_unconfirmed_entries(client, text, reason):
    response = client.post("/sms/single", json={"text": text, "date": "2026-02-10"})
    assert response.status_code == 422
    assert response.json()["detail"]["reason"] == reason
    assert memory_graph._get_transactions() == []


def test_mixed_import_receipt(client):
    messages = [
        "₹1,23,456.78 debited at UBER on 23/01/2026. Avl Bal: INR 500",
        "Received Rs. 0.25 from STORE on 24-Jan-26",
        "INR 50 debited at UBER",
        "INR 50 debited at UBER on 2026-01-02. Reversed.",
        "Hello",
    ]
    payload = {"messages": [{"id": str(i), "text": t} for i, t in enumerate(messages)]}
    result = client.post("/sms/ingest", json=payload).raise_for_status().json()
    assert result["actions"] == ["created", "created", "review", "review", "rejected"]
    assert result["results"][2]["reason"] == "missing_date"
    assert (result["stored"], result["review"], result["rejected"]) == (2, 2, 1)
    assert "Avl Bal" not in json.dumps(result)
    assert summary(client, "2026-01")["net"] == -123456.53
    assert client.get("/memory-graph").is_success
    assert client.get("/overspending").is_success
    assert client.post("/goal/reasoning", json={}).is_success


def test_exact_paise_reconcile(client):
    payload = {"messages": [
        {"id": str(i), "text": "INR 0.10 debited at UBER on 2026-01-12"} for i in range(100)
    ]}
    assert client.post("/sms/ingest", json=payload).json()["stored"] == 100
    assert summary(client, "2026-01")["by_category"] == {"travel": 10}


def test_demo_preview_and_confirmation(client):
    preview = client.post("/sms/demo").raise_for_status().json()
    assert (preview["eligible"], preview["stored"]) == (48, 0)
    assert memory_graph.health_check() == "empty"
    assert client.post("/sms/demo?preview=false").json()["stored"] == 48
    assert client.post("/sms/demo?preview=false").status_code == 409
    assert summary(client, "2026-02")["total_spent"] == 36594


def test_review_indices_and_selection(client):
    rows = [
        {"text": "hello"},
        {"text": "₹450.75 debited at ZOMATO on 2026-03-14"},
        {"text": "INR 2500 credited to SALARY on 2026-03-15"},
        {"text": "Rs 120 paid at UBER"},
    ]
    preview = client.post("/sms/ingest?preview=true", json={"messages": rows}).json()
    assert preview["actions"] == ["rejected", "eligible", "eligible", "review"]
    assert preview["results"][1]["transaction"] == 0
    assert preview["results"][2]["transaction"] == 1
    rows[3].update(date="2026-03-16", category="other")
    preview = client.post("/sms/ingest?preview=true", json={"messages": rows}).json()
    assert preview["eligible"] == 3
    assert client.get("/transactions").json() == []
    selected = {"messages": [rows[1], rows[3]]}
    assert client.post("/sms/ingest", json=selected).json()["stored"] == 2
    assert client.post("/sms/ingest", json=selected).json()["duplicates"] == 2
    history = client.get("/transactions").json()
    assert [t["amount_paise"] for t in history] == [12000, 45075]
    assert history[0]["category"] == "other"
    assert summary(client, "2026-03")["net"] == -570.75


def test_untrusted_category_and_empty_batch(client):
    bad = {"text": "INR 40 spent at STORE on 2026-03-12", "category": "<b>custom</b>"}
    assert client.post("/sms/ingest", json={"messages": [bad]}).json()["review"] == 1
    assert client.post("/sms/ingest", json={"messages": []}).status_code == 422
    assert client.get("/transactions").json() == []


def test_preview_commit_race_and_full_history(client, seeded):
    batch = {"messages": [{"id": str(i), "text": "INR 0.01 paid at CAFE on 2026-04-03"} for i in range(5)]}
    assert client.post("/sms/ingest?preview=true", json=batch).json()["eligible"] == 5
    client.post("/sms/single", json=batch["messages"][0]).raise_for_status()
    result = client.post("/sms/ingest", json=batch).json()
    assert (result["stored"], result["duplicates"]) == (4, 1)
    assert len(client.get("/transactions").json()) == 53
    assert summary(client, "2026-04")["total_spent"] == 0.05


def test_import_survives_a_fresh_python_process(client):
    import subprocess

    payload = {"messages": [
        {"text": "INR 25.35 paid at UBER on 2026-04-01"},
        {"text": "INR 80 credited to STORE on 2026-04-02"},
    ]}
    result = client.post("/sms/ingest", json=payload).raise_for_status().json()
    assert result["stored"] == 2
    probe = """
import json
import sys
import memory_graph as graph
graph.LOCAL_DB_FILE = sys.argv[1]
print(json.dumps([graph.get_transaction_history(), graph.get_monthly_summary("2026-04")]))
"""
    output = subprocess.check_output(
        [sys.executable, "-c", probe, memory_graph.LOCAL_DB_FILE],
        cwd=ROOT / "backend", text=True, timeout=15,
    )
    rows, totals = json.loads(output)
    assert len(rows) == totals["transaction_count"] == 2
    assert [row["amount_paise"] for row in rows] == [8000, 2535]
    assert totals["net"] == 54.65


def test_sample_flow_reconciliation(client, seeded):
    jan, feb = (summary(client, month) for month in ["2026-01", "2026-02"])
    assert jan["by_flow"]["refund"] == 1800
    assert feb["by_flow"]["cashback"] == 1250
    assert jan["income_less_spending"] == 27137
    assert feb["income_less_spending"] == 24606
    assert jan["spending_change"] is None
    changes = feb["spending_change"]
    assert changes["delta"] == sum(d["delta"] for d in changes["drivers"]) == 5231
    assert changes["drivers"][0] == {"category": "travel", "delta": 3780}
    assert client.get("/report/2026-02").json()["summary"] == feb
    goals = client.post("/goal/reasoning", json={}).json()
    assert goals["summary"]["monthly_average_income"] == 59850
    assert summary(client, "2026-03")["spending_change"] is None


def test_transfers_and_other_credits(client):
    inputs = [
        "INR 1000 debited to SELF TRANSFER",
        "INR 1000 credited from OWN ACCOUNT",
        "INR 110.71 debited via UPI to UBER",
        "INR 12.41 credited from STORE. Refund processed.",
        "INR 0.23 credited from BANK. Cashback.",
        "INR 90 credited from FRIEND",
        "INR 500 credited to SALARY",
    ]
    batch = {"messages": [{"text": text, "date": "2026-03-01"} for text in inputs]}
    result = client.post("/sms/ingest", json=batch).json()
    assert result["stored"] == len(inputs)
    assert [tx["flow"] for tx in result["transactions"]] == [
        "transfer_out", "transfer_in", "spending", "refund", "cashback", "other_credit", "income",
    ]
    data = summary(client, "2026-03")
    assert data["total_spent"] == 110.71
    assert data["by_category"] == {"travel": 110.71}
    assert data["total_income"] == 500
    assert data["total_credits"] == 1602.64
    assert data["total_debits"] == 1110.71
    assert data["net"] == 491.93
    assert data["income_less_spending"] == 389.29
    assert client.get("/overspending").json()["monthly_totals"] == [{"month": "2026-03", "amount": 110.71}]
    assert client.post("/goal/reasoning", json={}).json()["summary"]["monthly_average_spend"] == 110.71
    assert len(client.get("/transactions").json()) == len(inputs)


def test_flow_override_and_direction_guard(client):
    message = {"text": "INR 1400 debited to FRIEND on 2026-03-01", "flow": "transfer_out"}
    assert client.post("/sms/ingest?preview=true", json={"messages": [message]}).json()["eligible"] == 1
    assert client.post("/sms/single", json=message).status_code == 200
    assert client.get("/transactions").json()[0]["flow_reason"] == "Selected during import"
    assert summary(client, "2026-03")["total_spent"] == 0
    assert summary(client, "2026-03")["net"] == -1400
    invalid = dict(message, flow="income")
    assert client.post("/sms/single", json=invalid).status_code == 422
    assert client.post("/sms/ingest", json={"messages": [invalid]}).json()["review"] == 1


def test_month_report_uses_ledger_even_with_provider(client, seeded, monkeypatch):
    monkeypatch.setattr(agent, "_call_ai", lambda *args: pytest.fail("Unnecessary AI request"))
    answer = client.post("/chat", json={"question": "Explain my spending for Feb 2026"}).json()["answer"]
    for value in ("36,594.00", "61,200.00", "1,250.00", "25,856.00", "3,780.00"):
        assert value in answer
    assert "No transactions" in client.post("/chat", json={"question": "Income 2025-12"}).json()["answer"]


def test_calendar_boundary_and_missing_month(client):
    for day, merchant in [("2025-12-20", "UBER"), ("2026-01-01", "ZOMATO"), ("2026-03-15", "UBER")]:
        client.post("/sms/single", json={"text": f"Rs 12.34 paid at {merchant}", "date": day}).raise_for_status()
    change = summary(client, "2026-01")["spending_change"]
    assert change["previous"] == "2025-12"
    assert change["delta"] == 0
    assert sorted(row["delta"] for row in change["drivers"]) == [-12.34, 12.34]
    assert summary(client, "2026-03")["spending_change"] is None
    assert client.get("/summary/2026-13").status_code == 422


@pytest.mark.parametrize("clause,flow", [
    ("transferred to FRIEND", "transfer_out"),
    ("transferred from FRIEND", "transfer_in"),
    ("debited via UPI to ZOMATO", "spending"),
    ("credited from FRIEND", "other_credit"),
    ("credited to SALARY REFUND", "refund"),
    ("credited to SALARY CASHBACK", "cashback"),
])
def test_flow_wording(client, clause, flow):
    payload = {"text": f"INR 25.01 {clause} on 2026-03-12"}
    row = client.post("/sms/single", json=payload).raise_for_status().json()["parsed"]
    assert row["flow"] == flow
    assert client.get("/transactions").json()[0]["flow"] == flow

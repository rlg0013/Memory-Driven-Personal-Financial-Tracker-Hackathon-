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
    assert result["total_income"] == credits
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


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="Day 15: offline chat ignores requested month")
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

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


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="Day 6: repeated SMS IDs are stored twice")
def test_reimport(client, seeded):
    before = [summary(client, m) for m in ("2026-01", "2026-02")]
    client.post("/sms/ingest", json=seeded).raise_for_status()
    assert [summary(client, m) for m in ("2026-01", "2026-02")] == before


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="Day 5: storage rounds paise")
def test_paise(client):
    client.post("/sms/single", json={
        "text": "INR 12.75 debited at ZOMATO", "date": "2026-03-01"
    }).raise_for_status()
    assert summary(client, "2026-03")["total_spent"] == 12.75


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="Day 7: unrelated text creates a transaction")
def test_unrelated_sms(client):
    response = client.post("/sms/single", json={"text": "hello", "date": "2026-03-01"})
    if response.status_code not in (400, 422):
        response.raise_for_status()
    assert summary(client, "2026-03")["transaction_count"] == 0


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="Day 7: embedded date is ignored")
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

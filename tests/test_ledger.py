import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import memory_graph as graph


@pytest.fixture
def legacy(tmp_path, monkeypatch):
    path = tmp_path / "local_graph.json"
    monkeypatch.setattr(graph, "LOCAL_DB_FILE", str(path))
    records = [
        {"category": "transaction", "memory_id": "mem_1",
         "content": "Debit of ₹12.75 at STORE on 2026-01-02. Category: other.",
         "tags": ["type.debit", "merchant.store", "category.other", "day.2026-01-02"]},
        {"category": "goal", "memory_id": "mem_2", "content": "User financial goal: Laptop"},
        {"category": "life_event", "memory_id": "mem_3", "content": "Life event: Moving"},
    ]
    path.write_text(json.dumps(records))
    return path


def test_migration_and_snapshot_rollback(legacy):
    snapshot = legacy.read_bytes()
    assert graph.get_monthly_summary("2026-01")["net"] == -12.75
    assert [row["memory_id"] for row in graph._load_db()] == ["mem_1", "mem_2", "mem_3"]
    db = legacy.with_suffix(".sqlite3")
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT amount_paise FROM records WHERE id='mem_1'").fetchone() == (1275,)
        conn.execute("UPDATE records SET content='presentation changed' WHERE id='mem_1'")
    conn.close()
    assert graph.get_monthly_summary("2026-01")["total_spent"] == 12.75
    graph.store_goal("New goal")
    assert len(graph._load_db()) == 4
    assert legacy.read_bytes() == snapshot
    db.rename(db.with_suffix(".archived"))
    assert len(graph._load_db()) == 3
    assert legacy.read_bytes() == snapshot


def test_invalid_migration_rolls_back_and_can_retry(legacy):
    snapshot = legacy.read_bytes()
    records = json.loads(snapshot)
    legacy.write_text(json.dumps(records + [records[0]]))
    assert graph.health_check() == "unreadable"
    legacy.write_bytes(snapshot)
    assert len(graph._load_db()) == 3


def test_legacy_match_is_flagged(legacy):
    from sms_parser import parse_sms

    tx = parse_sms("INR 12.75 debited at STORE on 2026-01-02")
    assert graph.store_transaction(tx)["action"] == "legacy_match"
    assert graph.get_monthly_summary("2026-01")["transaction_count"] == 1


def test_failed_write_is_atomic(legacy):
    from sms_parser import parse_sms

    tx = parse_sms("INR 5 debited at UBER on 2026-01-02")
    with pytest.raises(sqlite3.IntegrityError):
        graph.ingest_transactions([tx, dict(tx, sms_id="bad", type="invalid")])
    assert graph.get_monthly_summary("2026-01")["transaction_count"] == 1
    assert graph.store_transaction(tx)["action"] == "created"


def test_migrate_full_legacy_demo_and_prevent_replay(legacy):
    from sms_parser import parse_sms

    source = Path(__file__).resolve().parents[1] / "data/mock_sms.json"
    messages = json.loads(source.read_text(encoding="utf-8"))["messages"]
    rows = []
    transactions = []
    for i, sms in enumerate(messages):
        tx = parse_sms(sms["text"], sms["date"])
        transactions.append(dict(tx, sms_id=sms["id"]))
        rows.append({
            "memory_id": f"mem_{i+1}", "category": "transaction",
            "content": f"{tx['type'].capitalize()} of ₹{tx['amount']:.0f} at {tx['merchant']} on {tx['date']}.",
            "tags": ["type." + tx["type"], "day." + tx["date"], "category." + tx["category"],
                     "merchant." + tx["merchant"].lower().replace(" ", "_")],
        })
    legacy.write_text(json.dumps(rows))
    assert graph.get_monthly_summary("2026-01")["total_spent"] == 31363
    assert graph.get_monthly_summary("2026-02")["total_spent"] == 36594
    results = graph.ingest_transactions(transactions)
    assert all(row["action"] == "legacy_match" for row in results)
    assert len(graph._get_transactions()) == 48

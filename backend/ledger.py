"""Single-profile ledger. The original JSON remains an untouched migration snapshot."""
import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

SCHEMA = """
CREATE TABLE records (
    id TEXT PRIMARY KEY NOT NULL,
    kind TEXT NOT NULL,
    content TEXT NOT NULL,
    tags TEXT NOT NULL,
    created TEXT NOT NULL,
    amount_paise INTEGER,
    direction TEXT,
    merchant TEXT,
    category TEXT,
    booked TEXT,
    CHECK(kind != 'transaction' OR (
        amount_paise IS NOT NULL AND amount_paise > 0 AND
        direction IS NOT NULL AND direction IN ('debit','credit') AND
        merchant IS NOT NULL AND category IS NOT NULL AND booked IS NOT NULL
    ))
) STRICT
"""


def paise(value):
    amount = Decimal(str(value)) * 100
    if not amount.is_finite() or not 0 < amount <= 999_999_999_999_99 or amount != int(amount):
        raise ValueError("Expected a positive INR amount with at most two decimal places")
    return int(amount)


def _legacy_tx(record):
    tags = record["tags"]

    def tag(prefix):
        return next((t.removeprefix(prefix) for t in tags if t.startswith(prefix)), "")

    match = re.search(r"(?:₹|â‚¹|Rs\.?|INR)\s*([\d,]+(?:\.\d+)?)(?=\s|$)", record["content"])
    if not match or tag("type.") not in ("credit", "debit"):
        raise ValueError("Unrecognized legacy transaction")
    return {
        "amount_paise": paise(match[1].replace(",", "")),
        "type": tag("type."),
        "category": tag("category.") or "other",
        "merchant": tag("merchant.") or "unknown",
        "date": date.fromisoformat(tag("day.")).isoformat(),
    }


def insert(db, record, tx=None):
    tx = tx or {}
    db.execute("""
        INSERT INTO records(id,kind,content,tags,created,amount_paise,direction,merchant,category,booked)
        VALUES(?,?,?,?,?,?,?,?,?,?)
    """, (record["memory_id"], record["category"], record["content"], json.dumps(record["tags"]),
          record["timestamp"], tx.get("amount_paise"), tx.get("type"), tx.get("merchant"),
          tx.get("category"), tx.get("date")))


def _initialize(db, source):
    if db.execute("PRAGMA user_version").fetchone()[0] != 0:
        raise ValueError("Unsupported ledger version")
    records = json.loads(source.read_text(encoding="utf-8-sig")) if source.exists() else []
    if not isinstance(records, list):
        raise ValueError("Expected a list of local records")
    db.execute(SCHEMA)
    for row in records:
        if not isinstance(row, dict) or row.get("category") not in {"goal", "life_event", "transaction"}:
            raise ValueError("Unknown record type")
        row.setdefault("memory_id", "mem_" + uuid4().hex)
        row.setdefault("timestamp", datetime.now().isoformat())
        row.setdefault("content", "")
        tags = row.setdefault("tags", [])
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            raise ValueError("Invalid legacy tags")
        insert(db, row, _legacy_tx(row) if row["category"] == "transaction" else None)
    db.execute("PRAGMA user_version = 1")


@contextmanager
def connect(legacy, *, write=False):
    source = Path(legacy)
    path = source.with_suffix(".sqlite3")
    if not write and not path.exists() and not source.exists():
        if not source.parent.is_dir():
            raise FileNotFoundError(source.parent)
        yield None
        return
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        with db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if write or version == 0:
                db.execute("BEGIN IMMEDIATE")
                version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                _initialize(db, source)
            elif version != 1:
                raise ValueError("Unsupported ledger version")
            yield db
    finally:
        db.close()


def read(legacy):
    with connect(legacy) as db:
        if db is None:
            return []
        records = []
        for row in db.execute("SELECT * FROM records ORDER BY rowid"):
            record = {
                "memory_id": row["id"], "content": row["content"], "category": row["kind"],
                "tags": json.loads(row["tags"]), "timestamp": row["created"],
            }
            if row["kind"] == "transaction":
                record["transaction"] = {
                    "amount_paise": row["amount_paise"], "type": row["direction"],
                    "merchant": row["merchant"], "category": row["category"], "date": row["booked"],
                }
            records.append(record)
        return records

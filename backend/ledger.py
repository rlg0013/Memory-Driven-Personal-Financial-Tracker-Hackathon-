"""Single-profile ledger. The original JSON remains an untouched migration snapshot."""
import hashlib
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
    if not amount.is_finite() or not 0 < amount <= 99_999_999_999_999 or amount != int(amount):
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
        if not all(isinstance(row[k], str) for k in ("content", "timestamp", "memory_id")):
            raise ValueError("Invalid legacy record fields")
        tags = row.setdefault("tags", [])
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            raise ValueError("Invalid legacy tags")
        insert(db, row, _legacy_tx(row) if row["category"] == "transaction" else None)
    db.execute("PRAGMA user_version = 1")


@contextmanager
def connect(legacy, *, write=False, preview=False):
    source = Path(legacy)
    path = source.with_suffix(".sqlite3")
    if not write and not path.exists() and not source.exists():
        if not source.parent.is_dir():
            raise FileNotFoundError(source.parent)
        yield None
        return
    db = sqlite3.connect(":memory:" if preview and not path.exists() else path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    try:
        with db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if write or version < 2:
                db.execute("BEGIN IMMEDIATE")
                version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                _initialize(db, source)
                version = 1
            if version == 1:
                db.execute("""
                    CREATE TABLE imports (
                        owner TEXT NOT NULL,
                        source TEXT NOT NULL,
                        fingerprint TEXT NOT NULL,
                        record_id TEXT UNIQUE NOT NULL REFERENCES records(id),
                        PRIMARY KEY(owner, source)
                    ) STRICT
                """)
                db.execute("PRAGMA user_version = 2")
            elif version != 2:
                raise ValueError("Unsupported ledger version")
            yield db
            if preview:
                db.rollback()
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


def import_record(db, record, fields, tx, *, owner="local"):
    """Run under BEGIN IMMEDIATE so checking and inserting are one operation."""
    normalized = " ".join(tx["raw"].casefold().split())
    digest = hashlib.sha256(f"{fields['date']}|{normalized}".encode()).hexdigest()
    source = "id:" + tx["sms_id"] if tx.get("sms_id") else "hash:" + digest
    previous = db.execute(
        "SELECT record_id, fingerprint FROM imports WHERE owner=? AND source=?", (owner, source)
    ).fetchone()
    if previous:
        action = "duplicate" if previous["fingerprint"] == digest else "conflict"
        return {"action": action, "memory_id": previous["record_id"]}

    # Day 4 JSON did not include SMS IDs. Avoid automatically doubling old totals.
    legacy = db.execute("""
        SELECT id FROM records LEFT JOIN imports ON id=record_id
        WHERE record_id IS NULL AND kind='transaction' AND booked=? AND direction=?
          AND amount_paise=? AND merchant=?
    """, (fields["date"], fields["type"], fields["amount_paise"], fields["merchant"])).fetchone()
    if legacy:
        return {"action": "legacy_match", "memory_id": legacy["id"]}

    insert(db, record, fields)
    db.execute("INSERT INTO imports VALUES (?, ?, ?, ?)", (owner, source, digest, record["memory_id"]))
    return {"action": "created", "memory_id": record["memory_id"], "memory": record}

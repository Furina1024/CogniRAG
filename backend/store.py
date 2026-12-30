import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from fastapi import HTTPException

ROOT = Path(os.getenv("COGNIRAG_DATA", Path(__file__).parent / "data")).resolve()


def now():
    return datetime.now(UTC).isoformat()


def uid(prefix):
    return prefix + "_" + uuid.uuid4().hex


def fail(code, message, status=400):
    raise HTTPException(
        status, dict(code=code, message=message, retryable=status >= 500, details={})
    )


@contextmanager
def db():
    conn = sqlite3.connect(ROOT / "research.sqlite", timeout=10)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init():
    ROOT.mkdir(parents=True, exist_ok=True)
    with db() as c:
        c.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS entities(kind TEXT,id TEXT PRIMARY KEY,owner TEXT,data TEXT);
        CREATE INDEX IF NOT EXISTS owned ON entities(kind,owner);
        CREATE TABLE IF NOT EXISTS events(id TEXT,seq INTEGER,name TEXT,data TEXT,PRIMARY KEY(id,seq));
        """)


def save(c, kind, obj, owner=None):
    c.execute(
        "INSERT INTO entities VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
        (kind, obj["id"], owner, json.dumps(obj)),
    )
    return obj


def get(c, kind, key, required=True):
    row = c.execute(
        "SELECT data FROM entities WHERE kind=? AND id=?", (kind, key)
    ).fetchone()
    if row:
        return json.loads(row[0])
    if required:
        fail(kind.upper() + "_NOT_FOUND", kind.capitalize() + " not found.", 404)


def listing(c, kind, owner=None):
    query = "SELECT data FROM entities WHERE kind=?"
    args = [kind]
    if owner is not None:
        query += " AND owner=?"
        args.append(owner)
    return [json.loads(row[0]) for row in c.execute(query + " ORDER BY rowid", args)]


def emit(c, obj, name, payload):
    obj["seq"] += 1
    evt = {"seq": obj["seq"], "timestamp": now(), "payload": payload}
    evt["run_id" if "mode" in obj else "job_id"] = obj["id"]
    c.execute(
        "INSERT INTO events VALUES(?,?,?,?)",
        (obj["id"], obj["seq"], name, json.dumps(evt)),
    )

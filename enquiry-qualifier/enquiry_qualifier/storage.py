"""Persistence for in-progress enquiries and the CRM.

* File storage: local runs and tests. Lost when a container restarts.
* Postgres storage: used when DATABASE_URL is set (Neon, Supabase, Render Postgres, Azure...).
  Survives restarts and redeploys. Records are stored as JSONB, so the
  Pydantic models stay the single source of truth for the schema.

    store, crm = build_storage(database_url=os.getenv("DATABASE_URL"), data_dir=Path("data"))
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Optional, Protocol

from .crm import JsonFileCRM, crm_payload
from .models import QualificationRecord


class RecordStore(Protocol):
    kind: str
    def save(self, rec: QualificationRecord) -> None: ...
    def get(self, enquiry_id: str) -> Optional[QualificationRecord]: ...
    def all(self, customer_id: Optional[str] = None) -> list[QualificationRecord]: ...
    def clear(self) -> None: ...


def _created(rec: QualificationRecord):
    return rec.audit[0].at.isoformat() if rec.audit else ""


# ---------- files -----------------------------------------------------------------

class FileRecordStore:
    kind = "file"

    def __init__(self, root: Path):
        self.root = Path(root) / "records"
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def save(self, rec: QualificationRecord) -> None:
        with self._lock:
            (self.root / f"{rec.enquiry.enquiry_id}.json").write_text(
                rec.model_dump_json(indent=2), encoding="utf-8")

    def get(self, enquiry_id: str) -> Optional[QualificationRecord]:
        p = self.root / f"{Path(enquiry_id).name}.json"
        return QualificationRecord.model_validate_json(p.read_text(encoding="utf-8")) if p.exists() else None

    def clear(self) -> None:
        for p in self.root.glob("*.json"):
            p.unlink()

    def all(self, customer_id: Optional[str] = None) -> list[QualificationRecord]:
        recs = [QualificationRecord.model_validate_json(p.read_text(encoding="utf-8"))
                for p in self.root.glob("*.json")]
        recs = [r for r in recs if customer_id is None or r.enquiry.customer_id == customer_id]
        return sorted(recs, key=_created, reverse=True)


class FileCRM(JsonFileCRM):
    kind = "file"

    def clear(self) -> None:
        for p in self.root.glob("*/*.json"):
            p.unlink()

    def list_for_customer(self, customer_id: str) -> list[QualificationRecord]:
        folder = self.root / Path(customer_id).name
        if not folder.exists():
            return []
        recs = [QualificationRecord.model_validate_json(p.read_text(encoding="utf-8"))
                for p in folder.glob("*.json")]
        return sorted(recs, key=_created, reverse=True)


# ---------- Postgres ----------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS enquiry_records (
    enquiry_id   text PRIMARY KEY,
    customer_id  text NOT NULL,
    status       text NOT NULL,
    created_at   timestamptz,
    updated_at   timestamptz NOT NULL DEFAULT now(),
    record       jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS enquiry_records_customer_idx ON enquiry_records (customer_id);

CREATE TABLE IF NOT EXISTS crm_qualifications (
    enquiry_id   text PRIMARY KEY,
    customer_id  text NOT NULL,
    decision     text,
    saved_at     timestamptz NOT NULL DEFAULT now(),
    payload      jsonb NOT NULL,       -- compact CRM note (crm_payload)
    record       jsonb NOT NULL        -- full record incl. AI draft and audit trail
);
CREATE INDEX IF NOT EXISTS crm_qualifications_customer_idx ON crm_qualifications (customer_id);
"""


class _Pg:
    def __init__(self, dsn: str):
        import psycopg  # pip install "psycopg[binary]"
        self._psycopg = psycopg
        self.dsn = dsn

    def connect(self):
        return self._psycopg.connect(self.dsn, autocommit=True, connect_timeout=15)

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.execute(SCHEMA)


class PostgresRecordStore:
    kind = "postgres"

    def __init__(self, pg: _Pg):
        self.pg = pg

    def save(self, rec: QualificationRecord) -> None:
        with self.pg.connect() as conn:
            conn.execute(
                """INSERT INTO enquiry_records (enquiry_id, customer_id, status, created_at, record)
                   VALUES (%s, %s, %s, %s, %s::jsonb)
                   ON CONFLICT (enquiry_id) DO UPDATE
                   SET status = EXCLUDED.status, record = EXCLUDED.record, updated_at = now()""",
                (rec.enquiry.enquiry_id, rec.enquiry.customer_id, rec.status.value,
                 _created(rec) or None, rec.model_dump_json()))

    def clear(self) -> None:
        with self.pg.connect() as conn:
            conn.execute("DELETE FROM enquiry_records")

    def get(self, enquiry_id: str) -> Optional[QualificationRecord]:
        with self.pg.connect() as conn:
            row = conn.execute("SELECT record FROM enquiry_records WHERE enquiry_id = %s",
                               (enquiry_id,)).fetchone()
        return _load(row[0]) if row else None

    def all(self, customer_id: Optional[str] = None) -> list[QualificationRecord]:
        sql = "SELECT record FROM enquiry_records"
        args: tuple = ()
        if customer_id:
            sql += " WHERE customer_id = %s"
            args = (customer_id,)
        with self.pg.connect() as conn:
            rows = conn.execute(sql + " ORDER BY created_at DESC NULLS LAST LIMIT 500", args).fetchall()
        return [_load(r[0]) for r in rows]


class PostgresCRM:
    """CRMAdapter backed by Postgres (stand-in for a real CRM such as Dynamics or HubSpot)."""
    kind = "postgres"

    def __init__(self, pg: _Pg):
        self.pg = pg

    def save_qualification(self, record: QualificationRecord) -> str:
        with self.pg.connect() as conn:
            conn.execute(
                """INSERT INTO crm_qualifications (enquiry_id, customer_id, decision, payload, record)
                   VALUES (%s, %s, %s, %s::jsonb, %s::jsonb)
                   ON CONFLICT (enquiry_id) DO UPDATE
                   SET decision = EXCLUDED.decision, payload = EXCLUDED.payload,
                       record = EXCLUDED.record, saved_at = now()""",
                (record.enquiry.enquiry_id, record.enquiry.customer_id,
                 record.decision.outcome.value if record.decision else None,
                 json.dumps(crm_payload(record), ensure_ascii=False), record.model_dump_json()))
        return f"postgres:crm_qualifications/{record.enquiry.enquiry_id}"

    def clear(self) -> None:
        with self.pg.connect() as conn:
            conn.execute("DELETE FROM crm_qualifications")

    def load_qualification(self, customer_id: str, enquiry_id: str) -> QualificationRecord:
        with self.pg.connect() as conn:
            row = conn.execute(
                "SELECT record FROM crm_qualifications WHERE customer_id = %s AND enquiry_id = %s",
                (customer_id, enquiry_id)).fetchone()
        if not row:
            raise KeyError(enquiry_id)
        return _load(row[0])

    def list_for_customer(self, customer_id: str) -> list[QualificationRecord]:
        with self.pg.connect() as conn:
            rows = conn.execute(
                "SELECT record FROM crm_qualifications WHERE customer_id = %s ORDER BY saved_at DESC",
                (customer_id,)).fetchall()
        return [_load(r[0]) for r in rows]


def _load(value) -> QualificationRecord:
    # psycopg returns jsonb as dict; be tolerant of str too
    return (QualificationRecord.model_validate_json(value) if isinstance(value, (str, bytes))
            else QualificationRecord.model_validate(value))


# ---------- factory -------------------------------------------------------------------

def build_storage(database_url: Optional[str], data_dir: Path):
    """Postgres when DATABASE_URL is set, otherwise local files."""
    if database_url:
        pg = _Pg(database_url)
        pg.init_schema()
        return PostgresRecordStore(pg), PostgresCRM(pg)
    return FileRecordStore(data_dir), FileCRM(Path(data_dir) / "crm")

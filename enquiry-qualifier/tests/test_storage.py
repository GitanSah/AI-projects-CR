"""Storage tests. File storage always runs; Postgres runs when TEST_DATABASE_URL is set
(CI starts a postgres service container for this)."""
import importlib
import os
from pathlib import Path

import pytest

from enquiry_qualifier.analyzers import RuleBasedAnalyzer
from enquiry_qualifier.ingest import load_catalogue, load_customers
from enquiry_qualifier.models import DecisionOutcome, EnquiryStatus
from enquiry_qualifier.storage import build_storage
from enquiry_qualifier.workflow import QualificationService
from sample_data.make_sample_email import main as make_email

DATA = Path(__file__).resolve().parent.parent / "sample_data"
PG_URL = os.getenv("TEST_DATABASE_URL")


def _reset_pg():
    import psycopg
    with psycopg.connect(PG_URL, autocommit=True) as conn:
        conn.execute("DROP TABLE IF EXISTS enquiry_records, crm_qualifications")


@pytest.fixture(params=["file", "postgres"])
def storage(request, tmp_path):
    if request.param == "postgres":
        if not PG_URL:
            pytest.skip("TEST_DATABASE_URL not set")
        pytest.importorskip("psycopg")
        _reset_pg()
        return build_storage(PG_URL, tmp_path)
    return build_storage(None, tmp_path)


def test_records_survive_a_new_store_instance(storage, tmp_path):
    store, crm = storage
    svc = QualificationService(RuleBasedAnalyzer(), load_catalogue(DATA / "catalogue.json"),
                               load_customers(DATA / "customers.csv"), crm)
    rec = svc.start("C-1001", make_email(tmp_path / "e.eml"))
    svc.analyse(rec)
    store.save(rec)

    # simulate a restart: build fresh store objects from the same location
    store2, crm2 = build_storage(PG_URL if store.kind == "postgres" else None, tmp_path)
    loaded = store2.get(rec.enquiry.enquiry_id)
    assert loaded is not None and loaded.status == EnquiryStatus.AWAITING_CUSTOMER
    assert [r.enquiry.enquiry_id for r in store2.all("C-1001")] == [rec.enquiry.enquiry_id]
    assert store2.all("C-1002") == []
    assert store2.get("ENQ-NOPE") is None

    svc.decide(loaded, DecisionOutcome.CLOSE, "Outside service area", "anna")
    store2.save(loaded)
    saved = crm2.list_for_customer("C-1001")
    assert len(saved) == 1 and saved[0].status == EnquiryStatus.CLOSED
    assert store2.get(rec.enquiry.enquiry_id).status == EnquiryStatus.CLOSED


@pytest.mark.skipif(not PG_URL, reason="TEST_DATABASE_URL not set")
def test_api_uses_postgres_when_database_url_set(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    pytest.importorskip("psycopg")
    from fastapi.testclient import TestClient
    _reset_pg()
    monkeypatch.setenv("DATABASE_URL", PG_URL)
    monkeypatch.setenv("DATASET", "it_sample")
    monkeypatch.setenv("SEED_DEMO_DATA", "false")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("API_KEY", raising=False)
    import api.app as app_module
    importlib.reload(app_module)
    client = TestClient(app_module.app)
    assert client.get("/health").json()["storage"] == "postgres"
    eid = client.post("/api/enquiries/sample").json()["enquiry"]["enquiry_id"]

    importlib.reload(app_module)            # "restart" the service
    client = TestClient(app_module.app)
    assert client.get(f"/api/enquiries/{eid}").status_code == 200
    assert [e["enquiry_id"] for e in client.get("/api/enquiries").json()] == [eid]

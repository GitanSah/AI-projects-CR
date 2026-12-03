"""API tests (need fastapi + httpx: pip install -r requirements.txt)."""
import importlib

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from sample_data.make_sample_email import ATTACHMENT, BODY  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("API_KEY", raising=False)
    import api.app as app_module
    importlib.reload(app_module)
    return TestClient(app_module.app)


def test_health_and_reference_data(client):
    assert client.get("/health").json()["status"] == "ok"
    assert any(c["customer_id"] == "C-1001" for c in client.get("/api/customers").json())
    assert len(client.get("/api/catalogue").json()) == 6


def test_full_flow_with_pasted_email(client):
    r = client.post("/api/enquiries",
                    data={"customer_id": "C-1001", "email_text": BODY, "subject": "New office",
                          "coordinator": "anna"},
                    files=[("attachments", ("requirements.txt", ATTACHMENT.encode(), "text/plain"))])
    assert r.status_code == 201, r.text
    e = r.json()
    eid = e["enquiry"]["enquiry_id"]
    assert e["customer_name"] == "Nordic Logistics Oy"
    assert e["status"] == "awaiting_customer"
    assert e["can_proceed"] is False
    assert e["current_analysis"]["suggestions"]

    # proceeding is blocked while questions are open
    blocked = client.post(f"/api/enquiries/{eid}/decision",
                          json={"outcome": "proceed_to_quotation", "reason": "Looks good", "coordinator": "anna"})
    assert blocked.status_code == 409

    e = client.post(f"/api/enquiries/{eid}/correction",
                    json={"coordinator": "anna", "service_ids": ["NET-01", "WIFI-02", "MOV-06"],
                          "summary": "Corrected summary"}).json()
    open_keys = [q["key"] for q in e["current_analysis"]["questions"] if not q["answer"]]
    e = client.post(f"/api/enquiries/{eid}/answers",
                    json={"coordinator": "anna", "answers": {k: "confirmed" for k in open_keys}}).json()
    assert e["can_proceed"] is True

    d = client.post(f"/api/enquiries/{eid}/decision",
                    json={"outcome": "proceed_to_quotation", "reason": "Scope clear", "coordinator": "anna"})
    assert d.status_code == 200, d.text
    assert d.json()["crm_record"]["summary"] == "Corrected summary"

    history = client.get("/api/customers/C-1001/crm").json()
    assert [h["enquiry_id"] for h in history] == [eid]
    assert client.get("/api/enquiries", params={"customer_id": "C-1001"}).json()[0]["status"] \
        == "proceeded_to_quotation"


def test_sample_enquiry_and_close(client):
    e = client.post("/api/enquiries/sample").json()
    eid = e["enquiry"]["enquiry_id"]
    r = client.post(f"/api/enquiries/{eid}/decision",
                    json={"outcome": "close_enquiry", "reason": "Outside our area", "coordinator": "anna"})
    assert r.json()["status"] == "closed"


def test_validation_errors(client):
    assert client.post("/api/enquiries", data={"customer_id": "C-1001"}).status_code == 422
    assert client.post("/api/enquiries", data={"customer_id": "NOPE", "email_text": "hi"}).status_code == 409
    assert client.get("/api/enquiries/ENQ-MISSING").status_code == 404
    bad = client.post("/api/enquiries", data={"customer_id": "C-1001"},
                      files=[("email_file", ("x.exe", b"MZ", "application/octet-stream"))])
    assert bad.status_code == 415


def test_api_key(client, monkeypatch):
    monkeypatch.setenv("API_KEY", "secret")
    assert client.get("/api/customers").status_code == 401
    assert client.get("/api/customers", headers={"X-API-Key": "secret"}).status_code == 200
    assert client.get("/health").status_code == 200


def test_cors_allows_lovable(client):
    r = client.options("/api/customers", headers={"Origin": "https://my-app.lovable.app",
                                                   "Access-Control-Request-Method": "GET"})
    assert r.headers.get("access-control-allow-origin") == "https://my-app.lovable.app"

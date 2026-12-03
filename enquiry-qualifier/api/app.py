"""REST API for the enquiry qualifier, used by the Lovable front end.

Run locally:
    pip install -r requirements.txt
    uvicorn api.app:app --reload          # from the enquiry-qualifier/ folder
    open http://127.0.0.1:8000/docs

Environment variables (all optional):
    ANALYZER        rule-based (default, no API key) | gaik | auto
    LLM_PROVIDER    GAIK provider when ANALYZER=gaik: azure | aitta | google | anthropic | openai
    DATA_DIR        where records and the CRM store are written (default ./data)
    CUSTOMERS_FILE  customer list CSV (default sample_data/customers.csv)
    CATALOGUE_FILE  service catalogue JSON/CSV (default sample_data/catalogue.json)
    API_KEY         if set, every /api call must send header X-API-Key with this value
    CORS_ORIGINS    comma-separated extra allowed origins (Lovable and localhost are allowed by default)
"""
from __future__ import annotations

import os
import tempfile
import threading
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from enquiry_qualifier.analyzers import get_analyzer
from enquiry_qualifier.crm import JsonFileCRM, crm_payload
from enquiry_qualifier.ingest import (enquiry_from_eml_bytes, enquiry_from_parts,
                                      load_catalogue, load_customers)
from enquiry_qualifier.models import DecisionOutcome, QualificationRecord
from enquiry_qualifier.workflow import QualificationService, WorkflowError

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DATA_DIR", ROOT / "data"))
CUSTOMERS_FILE = Path(os.getenv("CUSTOMERS_FILE", ROOT / "sample_data" / "customers.csv"))
CATALOGUE_FILE = Path(os.getenv("CATALOGUE_FILE", ROOT / "sample_data" / "catalogue.json"))
ALLOWED_UPLOADS = {".eml", ".txt", ".md", ".pdf", ".docx", ".json", ".csv"}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024


# ---------- record store (in-progress enquiries) ------------------------------

class RecordStore:
    """One JSON file per enquiry. Decided enquiries are also written to the CRM."""

    def __init__(self, root: Path):
        self.root = root / "records"
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def save(self, rec: QualificationRecord) -> None:
        with self._lock:
            (self.root / f"{rec.enquiry.enquiry_id}.json").write_text(
                rec.model_dump_json(indent=2), encoding="utf-8")

    def get(self, enquiry_id: str) -> QualificationRecord:
        p = self.root / f"{Path(enquiry_id).name}.json"
        if not p.exists():
            raise HTTPException(404, f"Enquiry {enquiry_id} not found")
        return QualificationRecord.model_validate_json(p.read_text(encoding="utf-8"))

    def all(self) -> list[QualificationRecord]:
        recs = [QualificationRecord.model_validate_json(p.read_text(encoding="utf-8"))
                for p in self.root.glob("*.json")]
        return sorted(recs, key=lambda r: r.audit[0].at if r.audit else 0, reverse=True)


def _build_service() -> QualificationService:
    analyzer_kind = os.getenv("ANALYZER", "rule-based")
    kwargs = {"provider": os.getenv("LLM_PROVIDER", "azure")} if analyzer_kind != "rule-based" else {}
    return QualificationService(
        analyzer=get_analyzer(analyzer_kind, **kwargs),
        catalogue=load_catalogue(CATALOGUE_FILE),
        customers=load_customers(CUSTOMERS_FILE),
        crm=JsonFileCRM(DATA_DIR / "crm"),
    )


service = _build_service()
store = RecordStore(DATA_DIR)

# ---------- app, CORS, auth ----------------------------------------------------

app = FastAPI(title="Enquiry Qualifier API", version="0.2.0",
              description="Assess customer enquiries and decide whether to proceed to quotation.")

extra_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=extra_origins,
    allow_origin_regex=r"https://([a-z0-9-]+\.)*(lovable\.app|lovableproject\.com|lovable\.dev)"
                       r"|http://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_methods=["*"],
    allow_headers=["*"],
)


def require_api_key(x_api_key: Optional[str] = Header(default=None)) -> None:
    expected = os.getenv("API_KEY")
    if expected and x_api_key != expected:
        raise HTTPException(401, "Missing or wrong X-API-Key header")


def workflow_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except WorkflowError as e:
        raise HTTPException(409, str(e)) from e


def view(rec: QualificationRecord) -> dict:
    """Record plus what the UI needs to enable/disable buttons."""
    blockers = service.proceed_blockers(rec)
    return {
        **rec.model_dump(mode="json"),
        "customer_name": service.customers[rec.enquiry.customer_id].name,
        "can_proceed": not blockers,
        "proceed_blockers": blockers,
        "open_question_count": sum(1 for q in (rec.current_analysis.questions if rec.current_analysis else [])
                                   if not q.answered),
    }


async def read_upload(f: UploadFile) -> tuple[str, bytes]:
    name = Path(f.filename or "upload").name
    if Path(name).suffix.lower() not in ALLOWED_UPLOADS:
        raise HTTPException(415, f"File type not allowed: {name}")
    data = await f.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"{name} is larger than 10 MB")
    return name, data


# ---------- request bodies -------------------------------------------------------

class AnswersIn(BaseModel):
    answers: dict[str, str] = Field(description="question key -> customer's answer")
    coordinator: str = Field(min_length=1)


class CorrectionIn(BaseModel):
    coordinator: str = Field(min_length=1)
    summary: Optional[str] = None
    service_ids: Optional[list[str]] = None


class DecisionIn(BaseModel):
    outcome: DecisionOutcome
    reason: str = Field(min_length=3, max_length=500)
    coordinator: str = Field(min_length=1)
    override_missing_info: bool = False


# ---------- endpoints -------------------------------------------------------------

@app.get("/health")
def health():
    return {"status": "ok", "analyzer": service.analyzer.name,
            "customers": len(service.customers), "catalogue_services": len(service.catalogue)}


@app.get("/api/customers", dependencies=[Depends(require_api_key)])
def list_customers():
    return [c.model_dump() for c in service.customers.values()]


@app.get("/api/catalogue", dependencies=[Depends(require_api_key)])
def get_catalogue():
    return [s.model_dump() for s in service.catalogue]


@app.put("/api/catalogue", dependencies=[Depends(require_api_key)])
async def upload_catalogue(file: UploadFile = File(...)):
    """Step 1: replace the service catalogue (JSON list or CSV)."""
    name, data = await read_upload(file)
    suffix = Path(name).suffix.lower()
    if suffix not in {".json", ".csv"}:
        raise HTTPException(415, "Catalogue must be .json or .csv")
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(data)
    try:
        catalogue = load_catalogue(Path(tmp.name))
    except Exception as e:
        raise HTTPException(422, f"Could not read catalogue: {e}") from e
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    if not catalogue:
        raise HTTPException(422, "Catalogue is empty")
    service.catalogue = catalogue
    return {"services": len(catalogue)}


@app.get("/api/enquiries", dependencies=[Depends(require_api_key)])
def list_enquiries(customer_id: Optional[str] = None):
    recs = [r for r in store.all() if customer_id is None or r.enquiry.customer_id == customer_id]
    return [{
        "enquiry_id": r.enquiry.enquiry_id,
        "customer_id": r.enquiry.customer_id,
        "customer_name": service.customers.get(r.enquiry.customer_id).name
        if r.enquiry.customer_id in service.customers else r.enquiry.customer_id,
        "subject": r.enquiry.subject,
        "status": r.status.value,
        "created_at": r.audit[0].at.isoformat() if r.audit else None,
        "decision": r.decision.outcome.value if r.decision else None,
    } for r in recs]


@app.post("/api/enquiries", dependencies=[Depends(require_api_key)], status_code=201)
async def create_enquiry(
    customer_id: str = Form(...),
    coordinator: str = Form("coordinator"),
    email_file: Optional[UploadFile] = File(None, description=".eml file"),
    email_text: Optional[str] = Form(None, description="pasted email body (if no .eml)"),
    subject: str = Form(""),
    sender: str = Form(""),
    attachments: Optional[list[UploadFile]] = File(None),
    analyse: bool = Form(True),
):
    """Step 1 (+2-3 when analyse=true): upload the email and attachments for a selected customer."""
    files = [await read_upload(f) for f in (attachments or []) if f and f.filename]
    if email_file is not None and email_file.filename:
        _, eml = await read_upload(email_file)
        enquiry = enquiry_from_eml_bytes(customer_id, eml, files)
    elif email_text and email_text.strip():
        enquiry = enquiry_from_parts(customer_id, email_text, subject, sender, files)
    else:
        raise HTTPException(422, "Provide email_file (.eml) or email_text")
    rec = workflow_call(service.start_from_enquiry, enquiry, coordinator)
    if analyse:
        workflow_call(service.analyse, rec)
    store.save(rec)
    return view(rec)


@app.post("/api/enquiries/sample", dependencies=[Depends(require_api_key)], status_code=201)
def create_sample_enquiry(coordinator: str = "demo"):
    """Creates and analyses the built-in demo enquiry (customer C-1001)."""
    from sample_data.make_sample_email import main as make_email
    path = make_email(Path(tempfile.gettempdir()) / "sample_enquiry.eml")
    rec = workflow_call(service.start, "C-1001", path, coordinator=coordinator)
    workflow_call(service.analyse, rec)
    store.save(rec)
    return view(rec)


@app.get("/api/enquiries/{enquiry_id}", dependencies=[Depends(require_api_key)])
def get_enquiry(enquiry_id: str):
    return view(store.get(enquiry_id))


@app.post("/api/enquiries/{enquiry_id}/analyse", dependencies=[Depends(require_api_key)])
def analyse_enquiry(enquiry_id: str):
    """Steps 2-3: (re)run the AI summary, catalogue suggestions and missing-info questions."""
    rec = store.get(enquiry_id)
    workflow_call(service.analyse, rec)
    store.save(rec)
    return view(rec)


@app.post("/api/enquiries/{enquiry_id}/answers", dependencies=[Depends(require_api_key)])
def record_answers(enquiry_id: str, body: AnswersIn):
    """Step 4: the customer's answers to the open questions."""
    rec = store.get(enquiry_id)
    workflow_call(service.record_answers, rec, body.answers, body.coordinator)
    store.save(rec)
    return view(rec)


@app.post("/api/enquiries/{enquiry_id}/correction", dependencies=[Depends(require_api_key)])
def correct(enquiry_id: str, body: CorrectionIn):
    """Step 5a: corrected summary and/or selected catalogue services."""
    rec = store.get(enquiry_id)
    workflow_call(service.correct, rec, body.coordinator, summary=body.summary,
                  service_ids=body.service_ids)
    store.save(rec)
    return view(rec)


@app.post("/api/enquiries/{enquiry_id}/decision", dependencies=[Depends(require_api_key)])
def decide(enquiry_id: str, body: DecisionIn):
    """Steps 5b-6: proceed to quotation or close, then save to the CRM."""
    rec = store.get(enquiry_id)
    location = workflow_call(service.decide, rec, body.outcome, body.reason, body.coordinator,
                             body.override_missing_info)
    store.save(rec)
    return {**view(rec), "crm_location": location, "crm_record": crm_payload(rec)}


@app.get("/api/customers/{customer_id}/crm", dependencies=[Depends(require_api_key)])
def customer_crm_history(customer_id: str):
    """Step 6 view: decided enquiries saved against this customer."""
    if customer_id not in service.customers:
        raise HTTPException(404, f"Customer {customer_id} not found")
    folder = DATA_DIR / "crm" / customer_id
    recs = [QualificationRecord.model_validate_json(p.read_text(encoding="utf-8"))
            for p in folder.glob("*.json")] if folder.exists() else []
    return [crm_payload(r) for r in recs]

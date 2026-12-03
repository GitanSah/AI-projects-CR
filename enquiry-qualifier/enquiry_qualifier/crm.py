"""Step 6: persist the summary and decision against the customer.

`CRMAdapter` is the seam to a real CRM (Dynamics 365, HubSpot, Salesforce,
Lime...). The JSON implementation is for local runs and tests."""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

from .models import QualificationRecord


class CRMAdapter(Protocol):
    def save_qualification(self, record: QualificationRecord) -> str: ...
    def load_qualification(self, customer_id: str, enquiry_id: str) -> QualificationRecord: ...


class JsonFileCRM:
    def __init__(self, root: Path):
        self.root = Path(root)

    def _path(self, customer_id: str, enquiry_id: str) -> Path:
        return self.root / customer_id / f"{enquiry_id}.json"

    def save_qualification(self, record: QualificationRecord) -> str:
        p = self._path(record.enquiry.customer_id, record.enquiry.enquiry_id)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(record.model_dump_json(indent=2), encoding="utf-8")
        return str(p)

    def load_qualification(self, customer_id: str, enquiry_id: str) -> QualificationRecord:
        return QualificationRecord.model_validate_json(
            self._path(customer_id, enquiry_id).read_text(encoding="utf-8"))


def crm_payload(record: QualificationRecord) -> dict:
    """Compact shape for a real CRM 'activity/note' on the account."""
    a = record.current_analysis
    return {
        "customer_id": record.enquiry.customer_id,
        "enquiry_id": record.enquiry.enquiry_id,
        "subject": record.enquiry.subject,
        "status": record.status.value,
        "summary": record.final_summary,
        "services": record.selected_service_ids,
        "decision": record.decision.outcome.value if record.decision else None,
        "decision_reason": record.decision.reason if record.decision else None,
        "decided_by": record.decision.decided_by if record.decision else None,
        "open_questions": [q.question for q in (a.questions if a else []) if not q.answered],
        "facts": {f.key: f.value for f in (a.facts if a else [])},
    }

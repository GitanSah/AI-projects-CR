"""Domain models. Everything the AI produces and everything the coordinator
changes is a typed, validated object, so the CRM record is auditable."""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------- reference data ----------------------------------------------------

class Customer(BaseModel):
    customer_id: str
    name: str
    email_domain: Optional[str] = None
    segment: Optional[str] = None
    type: Optional[str] = None
    city: Optional[str] = None
    main_contact_email: Optional[str] = None
    is_placeholder: bool = False      # e.g. K-NEW "new customer" row


class CatalogueService(BaseModel):
    service_id: str
    name: str
    description: str
    keywords: list[str] = Field(default_factory=list)
    # Facts we must know before quoting this service. Drives the
    # missing-information check deterministically (not left to the LLM).
    required_info: list[str] = Field(default_factory=list)
    required_info_labels: dict[str, str] = Field(default_factory=dict)  # key -> catalogue wording
    name_fi: Optional[str] = None
    eligibility: Optional[str] = None
    indicative_price: Optional[str] = None


# ---------- inputs ------------------------------------------------------------

class SourceDocument(BaseModel):
    name: str            # "email body" or attachment filename
    kind: str            # email | pdf | docx | txt | ...
    text: str


class Enquiry(BaseModel):
    enquiry_id: str
    customer_id: str
    subject: str = ""
    sender: str = ""
    received_at: Optional[str] = None
    documents: list[SourceDocument]

    def full_text(self) -> str:
        return "\n\n".join(f"### {d.name}\n{d.text}" for d in self.documents)


# ---------- AI output ---------------------------------------------------------

class ExtractedFact(BaseModel):
    key: str                    # e.g. "site_count", matches CatalogueService.required_info
    value: str
    evidence: str = ""          # verbatim snippet the value rests on
    source: str = "enquiry"     # enquiry | customer_answer | coordinator


class ServiceSuggestion(BaseModel):
    service_id: str
    service_name: str
    reason: str
    evidence: str = ""
    score: float = 0.0


class MissingInfoQuestion(BaseModel):
    key: str
    question: str
    question_fi: Optional[str] = None     # for the customer email when they write in Finnish
    needed_for: list[str] = Field(default_factory=list)   # service_ids
    answer: Optional[str] = None

    @property
    def answered(self) -> bool:
        return bool(self.answer and self.answer.strip())


class Flag(BaseModel):
    """Deterministic business-rule finding shown to the coordinator."""
    kind: str            # spam | urgent | not_offered | new_customer | sender_mismatch | eligibility | info
    severity: str        # info | warning | blocker
    message: str
    service_id: Optional[str] = None   # set when the flag concerns one service


class EnquiryAnalysis(BaseModel):
    summary: str
    customer_needs: list[str]
    facts: list[ExtractedFact]
    suggestions: list[ServiceSuggestion]
    questions: list[MissingInfoQuestion]
    analyzer: str                       # which backend produced it
    rejected_suggestions: list[str] = Field(default_factory=list)  # ids not in catalogue
    flags: list[Flag] = Field(default_factory=list)
    language: Optional[str] = None      # fi | en, detected from the customer's text
    created_at: datetime = Field(default_factory=utcnow)

    def fact(self, key: str) -> Optional[ExtractedFact]:
        return next((f for f in self.facts if f.key == key), None)


# ---------- coordinator -------------------------------------------------------

class DecisionOutcome(str, Enum):
    PROCEED = "proceed_to_quotation"
    CLOSE = "close_enquiry"


class Decision(BaseModel):
    outcome: DecisionOutcome
    reason: str = Field(min_length=3, max_length=500)
    decided_by: str
    decided_at: datetime = Field(default_factory=utcnow)
    override_missing_info: bool = False


class EnquiryStatus(str, Enum):
    NEW = "new"
    ANALYSED = "analysed"
    AWAITING_CUSTOMER = "awaiting_customer"
    READY_FOR_DECISION = "ready_for_decision"
    PROCEEDED = "proceeded_to_quotation"
    CLOSED = "closed"


class AuditEvent(BaseModel):
    at: datetime = Field(default_factory=utcnow)
    actor: str
    action: str
    detail: str = ""


class QualificationRecord(BaseModel):
    """What gets saved against the customer in the CRM."""
    enquiry: Enquiry
    status: EnquiryStatus = EnquiryStatus.NEW
    ai_analysis: Optional[EnquiryAnalysis] = None          # first AI draft, never edited
    current_analysis: Optional[EnquiryAnalysis] = None     # after answers / re-analysis
    final_summary: Optional[str] = None                    # coordinator-corrected
    selected_service_ids: list[str] = Field(default_factory=list)
    decision: Optional[Decision] = None
    audit: list[AuditEvent] = Field(default_factory=list)

    def log(self, actor: str, action: str, detail: str = "") -> None:
        self.audit.append(AuditEvent(actor=actor, action=action, detail=detail))

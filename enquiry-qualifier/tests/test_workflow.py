from pathlib import Path

import pytest

from enquiry_qualifier.analyzers import AnalysisDraft, RuleBasedAnalyzer, finalize
from enquiry_qualifier.analyzers.base import evidence_is_in_source
from enquiry_qualifier.crm import JsonFileCRM
from enquiry_qualifier.ingest import load_catalogue, load_customers
from enquiry_qualifier.models import (DecisionOutcome, EnquiryStatus, ExtractedFact,
                                      ServiceSuggestion)
from enquiry_qualifier.workflow import QualificationService, WorkflowError
from sample_data.make_sample_email import main as make_email

DATA = Path(__file__).resolve().parent.parent / "sample_data"


@pytest.fixture
def catalogue():
    return load_catalogue(DATA / "catalogue.json")


@pytest.fixture
def svc(tmp_path, catalogue):
    return QualificationService(RuleBasedAnalyzer(), catalogue,
                                load_customers(DATA / "customers.csv"), JsonFileCRM(tmp_path))


@pytest.fixture
def rec(svc, tmp_path):
    r = svc.start("C-1001", make_email(tmp_path / "e.eml"))
    svc.analyse(r)
    return r


def test_email_and_attachment_are_parsed(rec):
    names = [d.name for d in rec.enquiry.documents]
    assert names == ["email body", "requirements.txt"]
    assert rec.current_analysis.fact("user_count").value == "85"   # from attachment


def test_unknown_customer_rejected(svc, tmp_path):
    with pytest.raises(WorkflowError):
        svc.start("C-9999", make_email(tmp_path / "e.eml"))


def test_suggestions_are_grounded_in_catalogue(catalogue):
    draft = AnalysisDraft("s", [], [], [ServiceSuggestion(service_id="NET-01", service_name="x", reason=""),
                                        ServiceSuggestion(service_id="FAKE-99", service_name="AI magic", reason="")])
    a = finalize(draft, catalogue, "test")
    assert [s.service_id for s in a.suggestions] == ["NET-01"]
    assert a.suggestions[0].service_name == "Office Network Design & Installation"
    assert a.rejected_suggestions == ["FAKE-99"]


def test_value_without_real_quote_is_asked_not_assumed(catalogue):
    draft = AnalysisDraft("s", [], [ExtractedFact(key="location", value="Espoo",
                                                  evidence="Our office is in Espoo")], [])
    a = finalize(draft, catalogue, "test", source_text="We need Wi-Fi. Office is in Tampere.")
    assert "location" in [q.key for q in a.questions]


def test_evidence_check():
    assert evidence_is_in_source("ready by 15  March", "work ready by 15 March 2027")
    assert not evidence_is_in_source("budget is 50k", "no money mentioned")


def test_proceed_blocked_until_answers(svc, rec):
    assert rec.status == EnquiryStatus.AWAITING_CUSTOMER
    with pytest.raises(WorkflowError, match="essential information missing"):
        svc.decide(rec, DecisionOutcome.PROCEED, "go", "anna")


def test_full_flow_saves_to_crm(svc, rec, tmp_path):
    svc.correct(rec, "anna", service_ids=["NET-01", "WIFI-02", "MOV-06"])
    open_keys = [q.key for q in rec.current_analysis.questions if not q.answered]
    svc.record_answers(rec, {k: "x" for k in open_keys}, "anna")
    assert rec.status == EnquiryStatus.READY_FOR_DECISION
    svc.correct(rec, "anna", summary="Corrected summary")
    path = svc.decide(rec, DecisionOutcome.PROCEED, "Scope clear", "anna")
    saved = JsonFileCRM(tmp_path).load_qualification("C-1001", rec.enquiry.enquiry_id)
    assert Path(path).exists()
    assert saved.status == EnquiryStatus.PROCEEDED
    assert saved.final_summary == "Corrected summary"
    assert saved.ai_analysis.summary != "Corrected summary"       # original AI draft preserved
    assert saved.audit[-1].action == "saved_to_crm"


def test_selecting_new_service_adds_its_questions(svc, rec):
    svc.correct(rec, "anna", service_ids=["SUP-05"])
    assert "support_hours" in [q.key for q in rec.current_analysis.questions]


def test_close_allowed_with_open_questions(svc, rec):
    svc.decide(rec, DecisionOutcome.CLOSE, "Outside our service area", "anna")
    assert rec.status == EnquiryStatus.CLOSED
    with pytest.raises(WorkflowError):
        svc.decide(rec, DecisionOutcome.PROCEED, "again", "anna")


def test_override_requires_flag_and_is_recorded(svc, rec):
    svc.decide(rec, DecisionOutcome.PROCEED, "Customer will confirm during quote call", "anna",
               override_missing_info=True)
    assert rec.decision.override_missing_info is True


def test_catalogue_service_ids_validated(svc, rec):
    with pytest.raises(WorkflowError, match="Not in catalogue"):
        svc.correct(rec, "anna", service_ids=["NOPE"])

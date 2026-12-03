"""Regression tests on the GAIK hackathon UC9 data (Arvotec Oy).
Each test pins the expected handling of one enquiry, so a change to patterns or rules that
breaks a known case fails CI. Expected outcomes were checked by hand against the catalogue PDF."""
import pytest

from enquiry_qualifier.models import DecisionOutcome, EnquiryStatus
from enquiry_qualifier.seed import build
from enquiry_qualifier.workflow import WorkflowError


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    dataset, service, store = build("arvotec_uc9", None, tmp_path_factory.mktemp("arv"))
    ids = dataset.seed(service, store)
    return service, store, ids


def get(seeded, eid):
    service, store, _ = seeded
    rec = store.get(eid)
    a = rec.current_analysis
    return service, rec, a, {f.key: f.value for f in a.facts}, \
        [q.key for q in a.questions if not q.answered], {f.kind for f in a.flags}


def test_follow_up_is_merged(seeded):
    _, _, ids = seeded
    assert "ENQ-09" not in ids and len(ids) == 9
    _, rec, _, facts, open_q, _ = get(seeded, "ENQ-02")
    assert any("follow-up ENQ-09" in d.name for d in rec.enquiry.documents)
    assert facts["floor_area_m2"].startswith("116")                    # 2 x 58 m2
    assert "2019" in facts["earlier_surveys"]
    assert facts["structural_openings_permission"].startswith("Yes")
    assert open_q == ["address"]                                       # only the street address is missing
    assert rec.selected_service_ids == ["S-MS"]                        # not S-CS: the 2019 survey is history


def test_energy_audit_reads_the_spreadsheet(seeded):
    _, rec, _, facts, open_q, _ = get(seeded, "ENQ-01")
    assert rec.selected_service_ids == ["S-EA", "S-PV"]
    assert facts["energy_consumption_12m"].startswith("12 months")
    assert "789" in facts["annual_electricity"]
    assert set(open_q) == {"roof_area_and_type", "roof_orientation", "grid_connection"}  # PV facts only
    assert "address" not in facts                                      # "Teollisuuskatu 12" is the company name


def test_spam_and_out_of_scope(seeded):
    service, rec, _, _, _, kinds = get(seeded, "ENQ-07")
    assert "spam" in kinds and rec.selected_service_ids == []
    _, rec, _, _, _, kinds = get(seeded, "ENQ-03")
    assert {"urgent", "not_offered"} <= kinds and rec.selected_service_ids == []
    _, rec, _, _, _, kinds = get(seeded, "ENQ-10")
    assert {"not_offered", "new_customer"} <= kinds and rec.selected_service_ids == []


def test_mandatory_asbestos_survey_ready(seeded):
    _, rec, a, facts, open_q, _ = get(seeded, "ENQ-04")
    assert rec.selected_service_ids == ["S-AS"] and open_q == []
    assert rec.status == EnquiryStatus.READY_FOR_DECISION
    assert any("mandatory" in f.message for f in a.flags)


def test_customer_answers_complete_enquiries(seeded):
    _, rec, a, facts, open_q, kinds = get(seeded, "ENQ-05")
    assert rec.selected_service_ids == ["S-TH"] and open_q == []
    assert facts["address"].startswith("Kuusitie 99")
    assert "new_customer" in kinds
    assert any("within the Nov–Mar" in f.message for f in a.flags)
    _, rec, _, facts, open_q, _ = get(seeded, "ENQ-08")
    assert rec.selected_service_ids == ["S-VD"] and open_q == []
    assert facts["last_cleaning_year"] == "2016"


def test_region_rule_blocks_hvac_maintenance_in_turku(seeded):
    service, rec, a, facts, open_q, _ = get(seeded, "ENQ-06")
    assert rec.selected_service_ids == ["S-PV", "S-HM"]
    assert facts["roof_area_and_type"].startswith("flat roof") and open_q == ["response_time"]
    assert any(f.severity == "blocker" and f.service_id == "S-HM" for f in a.flags)
    service.record_answers(rec, {"response_time": "4 h"}, "anna")
    with pytest.raises(WorkflowError, match="Uusimaa and Pirkanmaa"):
        service.decide(rec, DecisionOutcome.PROCEED, "Quote both", "anna")
    service.correct(rec, "anna", service_ids=["S-PV"])                 # drop the ineligible service
    assert service.proceed_blockers(rec) == []
    service.decide(rec, DecisionOutcome.PROCEED, "PV study only; HVAC referred to a local partner", "anna")
    assert rec.status == EnquiryStatus.PROCEEDED


def test_finnish_questions_for_finnish_customers(seeded):
    _, _, a, _, _, _ = get(seeded, "ENQ-02")
    assert a.language == "fi"
    q = next(q for q in a.questions if q.key == "address")
    assert q.question_fi and "osoite" in q.question_fi

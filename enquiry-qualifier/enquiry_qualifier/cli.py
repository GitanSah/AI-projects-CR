"""End-to-end demo of the six steps.

    python -m enquiry_qualifier.cli --analyzer rule-based      # offline
    python -m enquiry_qualifier.cli --analyzer gaik --provider azure
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .analyzers import get_analyzer
from .crm import JsonFileCRM, crm_payload
from .ingest import load_catalogue, load_customers
from .models import DecisionOutcome
from .workflow import QualificationService, WorkflowError

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "sample_data"


def show(title: str, rec) -> None:
    a = rec.current_analysis
    print(f"\n=== {title}  [status: {rec.status.value}] ===")
    print("Summary:", rec.final_summary or a.summary)
    print("Needs:"); [print("  -", n) for n in a.customer_needs]
    print("Suggested services:")
    for s in a.suggestions:
        print(f"  - {s.service_id} {s.service_name}  ({s.reason})")
    print("Known facts:")
    for f in a.facts:
        print(f"  - {f.key} = {f.value}  [{f.source}]")
    print("Questions to ask:")
    for q in a.questions:
        state = f"ANSWERED: {q.answer}" if q.answered else "OPEN"
        print(f"  - ({q.key}) {q.question}  -> {state}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--analyzer", default="rule-based", choices=["rule-based", "gaik", "auto"])
    ap.add_argument("--provider", default="azure")
    ap.add_argument("--crm-dir", default=str(ROOT / "crm_store"))
    args = ap.parse_args()

    from sample_data.make_sample_email import main as make_email
    email_path = make_email()

    kwargs = {"provider": args.provider} if args.analyzer != "rule-based" else {}
    svc = QualificationService(
        analyzer=get_analyzer(args.analyzer, **kwargs),
        catalogue=load_catalogue(DATA / "catalogue.json"),
        customers=load_customers(DATA / "customers.csv"),
        crm=JsonFileCRM(Path(args.crm_dir)),
    )

    # 1. coordinator selects customer + uploads email/attachment/catalogue
    rec = svc.start("C-1001", email_path, coordinator="anna.sales")
    # 2-3. AI summary, catalogue suggestions, missing-info questions
    svc.analyse(rec)
    show("AI draft", rec)

    # Trying to proceed now is blocked because information is missing
    try:
        svc.decide(rec, DecisionOutcome.PROCEED, "Looks good", "anna.sales")
    except WorkflowError as e:
        print("\n[blocked]", e)

    # 4. coordinator calls the customer and records answers
    open_keys = [q.key for q in rec.current_analysis.questions if not q.answered]
    demo_answers = {"site_count": "1", "move_date": "1 March 2027",
                    "contact_person": "Laura Virtanen, IT Manager, +358 40 123 4567",
                    "location": "Keilaranta 10, 02150 Espoo", "user_count": "85",
                    "desired_start_date": "Survey in January 2027, ready by 15 March 2027",
                    "floor_area_m2": "1200"}
    svc.record_answers(rec, {k: v for k, v in demo_answers.items() if k in open_keys}, "anna.sales")

    # 5. coordinator corrects summary/services and decides
    svc.correct(rec, "anna.sales",
                summary=("Nordic Logistics is relocating 85 staff from Helsinki to a 1,200 m² office "
                         "in Espoo (two floors). Needs new LAN + firewall, full Wi-Fi with separate "
                         "guest network, and relocation support. Move 1 March 2027, ready by 15 March. "
                         "Cloud migration explicitly out of scope."),
                service_ids=["NET-01", "WIFI-02", "MOV-06"])
    show("After answers + corrections", rec)

    location = svc.decide(rec, DecisionOutcome.PROCEED,
                          "Clear scope, all essentials confirmed, fits NET/WIFI/MOV packages", "anna.sales")
    # 6. saved against the customer in the CRM
    print(f"\nSaved to CRM: {location}")
    print(json.dumps(crm_payload(rec), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

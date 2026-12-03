"""Datasets the service can run on. Selected with the DATASET environment variable.

* arvotec_uc9 (default): GAIK hackathon UC9 synthetic data – Arvotec Oy, technical building services,
  Finnish/English e-mails, 8-service catalogue, customer list, customer answers.
* it_sample: the small IT-services example used in the first version and in the unit tests.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .domains import Domain
from .domains.arvotec import LABEL_ALIASES, ArvotecDomain
from .ingest import enquiry_from_eml_bytes, load_catalogue, load_customers, sender_address
from .models import CatalogueService, Customer, QualificationRecord

ROOT = Path(__file__).resolve().parent.parent
SEED_USER = "coordinator (demo seed)"


@dataclass
class Dataset:
    name: str
    customers: list[Customer]
    catalogue: list[CatalogueService]
    domain: Domain
    seed: Callable = field(repr=False)   # seed(service, store) -> list[enquiry_id]
    description: str = ""
    sample_eml: Path | None = None       # used by POST /api/enquiries/sample


def match_customer(sender: str, customers: list[Customer]) -> Customer:
    """Exact contact e-mail first, then e-mail domain, else the 'new customer' placeholder."""
    addr = sender_address(sender)
    domain = addr.split("@")[-1] if addr else ""
    real = [c for c in customers if not c.is_placeholder]
    for c in real:
        if c.main_contact_email and c.main_contact_email.lower() == addr:
            return c
    for c in real:
        if domain and c.email_domain == domain:
            return c
    placeholder = next((c for c in customers if c.is_placeholder), None)
    if placeholder is None:
        raise ValueError(f"No customer matches {sender!r} and the list has no placeholder row")
    return placeholder


def _base_subject(subject: str) -> str:
    return re.sub(r"^\s*((re|vs|sv|fw|fwd)\s*:\s*)+", "", subject or "", flags=re.I).strip().lower()


# ---------- arvotec_uc9 ---------------------------------------------------------------------------

ARVOTEC = ROOT / "datasets" / "arvotec_uc9"


def _seed_arvotec(service, store) -> list[str]:
    """Feeds the 10 hackathon e-mails through the real workflow, in date order.
    * 'Re:' from the same sender is merged into the original enquiry (ENQ-09 -> ENQ-02)
    * customer_answers.json is recorded as the customer's answers (ENQ-05, ENQ-08)
    No decisions are made: proceeding or closing stays with the human coordinator."""
    import email
    from email import policy
    from email.utils import parsedate_to_datetime

    mails = []
    for path in (ARVOTEC / "02_enquiry_emails").glob("ENQ-*.eml"):
        msg = email.message_from_bytes(path.read_bytes(), policy=policy.default)
        mails.append((parsedate_to_datetime(str(msg["Date"])), path, msg))
    records: dict[str, QualificationRecord] = {}
    for _, path, msg in sorted(mails, key=lambda m: m[0]):
        customer = match_customer(str(msg["From"]), service.customers.values())
        enquiry = enquiry_from_eml_bytes(customer.customer_id, path.read_bytes(), enquiry_id=path.stem)
        original = next((r for r in records.values()
                         if re.match(r"^\s*(re|vs|sv)\s*:", str(msg["Subject"]), re.I)
                         and _base_subject(r.enquiry.subject) == _base_subject(str(msg["Subject"]))
                         and sender_address(r.enquiry.sender) == sender_address(str(msg["From"]))), None)
        if original:
            for d in enquiry.documents:
                d.name = f"{d.name} (follow-up {path.stem})"
            service.add_documents(original, enquiry.documents, SEED_USER)
            continue
        rec = service.start_from_enquiry(enquiry, SEED_USER)
        service.analyse(rec)
        records[rec.enquiry.enquiry_id] = rec

    answers = json.loads((ARVOTEC / "03_customer_answers" / "customer_answers.json").read_text(encoding="utf-8"))
    for enquiry_id, given in answers.items():
        if enquiry_id in records:
            service.record_answers(records[enquiry_id], given, f"{SEED_USER}: customer answers")
    for rec in records.values():
        store.save(rec)
    return list(records)


def _arvotec() -> Dataset:
    return Dataset(
        name="arvotec_uc9",
        customers=load_customers(ARVOTEC / "01_reference" / "customer_list.csv"),
        catalogue=load_catalogue(ARVOTEC / "01_reference" / "service_catalogue.csv", LABEL_ALIASES),
        domain=ArvotecDomain(),
        seed=_seed_arvotec,
        description="GAIK hackathon UC9 – Arvotec Oy (fictional technical building services), synthetic data",
        sample_eml=ARVOTEC / "02_enquiry_emails" / "ENQ-06.eml",
    )


# ---------- it_sample ----------------------------------------------------------------------------------

def _seed_it(service, store) -> list[str]:
    from sample_data.make_sample_email import main as make_email
    import tempfile
    rec = service.start("C-1001", make_email(Path(tempfile.gettempdir()) / "sample_enquiry.eml"), coordinator=SEED_USER)
    service.analyse(rec)
    store.save(rec)
    return [rec.enquiry.enquiry_id]


def _it_sample() -> Dataset:
    data = ROOT / "sample_data"
    return Dataset(name="it_sample", customers=load_customers(data / "customers.csv"),
                   catalogue=load_catalogue(data / "catalogue.json"), domain=Domain(), seed=_seed_it,
                   description="Small IT-services example (unit tests)",
                   sample_eml=_it_sample_eml())


def _it_sample_eml() -> Path:
    import tempfile
    from sample_data.make_sample_email import main as make_email
    return make_email(Path(tempfile.gettempdir()) / "it_sample_enquiry.eml")


DATASETS = {"arvotec_uc9": _arvotec, "it_sample": _it_sample}


def load_dataset(name: str = "arvotec_uc9") -> Dataset:
    if name not in DATASETS:
        raise ValueError(f"Unknown DATASET {name!r}; choose one of {sorted(DATASETS)}")
    return DATASETS[name]()

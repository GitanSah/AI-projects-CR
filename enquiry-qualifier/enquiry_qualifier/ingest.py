"""Step 1: turn the uploaded email, attachments, catalogue and customer list
into typed objects. Uses GAIK parsers when installed, stdlib fallbacks otherwise."""
from __future__ import annotations

import csv
import email
import json
import uuid
from email import policy
from pathlib import Path

from .models import CatalogueService, Customer, Enquiry, SourceDocument


# ---------- attachments -------------------------------------------------------

def _parse_bytes(name: str, data: bytes) -> SourceDocument:
    suffix = Path(name).suffix.lower().lstrip(".")
    if suffix in {"txt", "md", "csv", ""}:
        return SourceDocument(name=name, kind=suffix or "txt",
                              text=data.decode("utf-8", errors="replace"))

    tmp = Path("/tmp") / f"eq_{uuid.uuid4().hex}_{Path(name).name}"
    tmp.write_bytes(data)
    try:
        return SourceDocument(name=name, kind=suffix, text=parse_file(tmp))
    finally:
        tmp.unlink(missing_ok=True)


def parse_file(path: Path) -> str:
    """PDF/DOCX/image -> text. Prefers GAIK parsers (see README, 'GAIK mapping')."""
    suffix = path.suffix.lower()
    try:  # GAIK route: pip install "gaik[parser]"
        if suffix == ".pdf":
            from gaik.software_components.parsers import PyMuPDFParser
            return _as_text(PyMuPDFParser().parse_pdf(str(path), page_markers=True))
        if suffix == ".docx":
            from gaik.software_components.parsers import DocxParser
            return _as_text(DocxParser().parse_docx(str(path), keep_structure=True))
    except ImportError:
        pass

    if suffix == ".docx":  # fallback
        import docx
        return "\n".join(p.text for p in docx.Document(str(path)).paragraphs)
    if suffix == ".pdf":
        raise RuntimeError("PDF parsing needs gaik[parser] (or pymupdf) installed")
    return path.read_text(encoding="utf-8", errors="replace")


def _as_text(result) -> str:
    # GAIK parsers may return str or an object with .text/.markdown
    for attr in ("markdown", "text", "content"):
        if hasattr(result, attr):
            return str(getattr(result, attr))
    return str(result)


# ---------- email ------------------------------------------------------------

def load_enquiry_email(path: Path, customer_id: str,
                       extra_attachments: list[Path] | None = None) -> Enquiry:
    msg = email.message_from_bytes(path.read_bytes(), policy=policy.default)
    body = msg.get_body(preferencelist=("plain", "html"))
    docs = [SourceDocument(name="email body", kind="email",
                           text=body.get_content() if body else "")]
    for part in msg.iter_attachments():
        docs.append(_parse_bytes(part.get_filename() or "attachment",
                                 part.get_payload(decode=True) or b""))
    for p in extra_attachments or []:
        docs.append(_parse_bytes(p.name, p.read_bytes()))
    return Enquiry(
        enquiry_id=f"ENQ-{uuid.uuid4().hex[:8].upper()}",
        customer_id=customer_id,
        subject=str(msg.get("Subject", "")),
        sender=str(msg.get("From", "")),
        received_at=str(msg.get("Date", "")) or None,
        documents=docs,
    )


def enquiry_from_parts(customer_id: str, body: str, subject: str = "", sender: str = "",
                       attachments: list[tuple[str, bytes]] | None = None) -> Enquiry:
    """For UIs where the coordinator pastes the email text instead of uploading a .eml."""
    docs = [SourceDocument(name="email body", kind="email", text=body)]
    for name, data in attachments or []:
        docs.append(_parse_bytes(name, data))
    return Enquiry(enquiry_id=f"ENQ-{uuid.uuid4().hex[:8].upper()}", customer_id=customer_id,
                   subject=subject, sender=sender, documents=docs)


def enquiry_from_eml_bytes(customer_id: str, eml: bytes,
                           attachments: list[tuple[str, bytes]] | None = None) -> Enquiry:
    tmp = Path("/tmp") / f"eq_{uuid.uuid4().hex}.eml"
    tmp.write_bytes(eml)
    try:
        enquiry = load_enquiry_email(tmp, customer_id)
    finally:
        tmp.unlink(missing_ok=True)
    for name, data in attachments or []:
        enquiry.documents.append(_parse_bytes(name, data))
    return enquiry


# ---------- reference data ----------------------------------------------------

def load_catalogue(path: Path) -> list[CatalogueService]:
    if path.suffix.lower() == ".json":
        return [CatalogueService(**row) for row in json.loads(path.read_text())]
    with path.open(newline="", encoding="utf-8") as f:   # CSV with ;-separated lists
        return [CatalogueService(
            service_id=r["service_id"], name=r["name"], description=r["description"],
            keywords=[k.strip() for k in r.get("keywords", "").split(";") if k.strip()],
            required_info=[k.strip() for k in r.get("required_info", "").split(";") if k.strip()],
        ) for r in csv.DictReader(f)]


def load_customers(path: Path) -> list[Customer]:
    with path.open(newline="", encoding="utf-8") as f:
        return [Customer(**r) for r in csv.DictReader(f)]

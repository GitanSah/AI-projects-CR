"""Step 1: turn the uploaded email, attachments, catalogue and customer list
into typed objects. Uses GAIK parsers when installed, stdlib fallbacks otherwise."""
from __future__ import annotations

import csv
import email
import json
import re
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
        d = docx.Document(str(path))
        lines = [p.text for p in d.paragraphs]
        for table in d.tables:
            lines += [" | ".join(c.text for c in row.cells) for row in table.rows]
        return "\n".join(lines)
    if suffix == ".pdf":
        from pypdf import PdfReader
        return "\n".join((page.extract_text() or "") for page in PdfReader(str(path)).pages)
    if suffix in (".xlsx", ".xlsm"):
        return xlsx_to_text(path)
    return path.read_text(encoding="utf-8", errors="replace")


def xlsx_to_text(path: Path) -> str:
    """Spreadsheet -> pipe-separated text (one block per sheet). GAIK alternative: SpreadsheetParser."""
    import openpyxl
    wb = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
    out = []
    for ws in wb.worksheets:
        out.append(f"[sheet: {ws.title}]")
        for row in ws.iter_rows(values_only=True):
            if any(v is not None for v in row):
                out.append(" | ".join("" if v is None else str(v) for v in row))
    return "\n".join(out)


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
                           attachments: list[tuple[str, bytes]] | None = None,
                           enquiry_id: str | None = None) -> Enquiry:
    tmp = Path("/tmp") / f"eq_{uuid.uuid4().hex}.eml"
    tmp.write_bytes(eml)
    try:
        enquiry = load_enquiry_email(tmp, customer_id)
    finally:
        tmp.unlink(missing_ok=True)
    for name, data in attachments or []:
        enquiry.documents.append(_parse_bytes(name, data))
    if enquiry_id:
        enquiry.enquiry_id = enquiry_id
    return enquiry


def sender_address(sender: str) -> str:
    """'Name <a@b.fi>' -> 'a@b.fi' (lower case)."""
    m = re.search(r"[\w.+\-]+@[\w.\-]+", sender or "")
    return m.group(0).lower() if m else ""


# ---------- reference data ----------------------------------------------------

def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower().replace("²", "2")).strip("_")


def load_catalogue(path: Path, label_aliases: dict[str, str] | None = None) -> list[CatalogueService]:
    """JSON list, or CSV in one of two layouts:
    * service_id,name,description,keywords,required_info          (';'-separated keys)
    * service_id,name_en,name_fi,description,required_information,eligibility,indicative_price
      (';'-separated human labels, e.g. the GAIK hackathon UC9 catalogue). Labels become keys via
      `label_aliases` (label -> key) or a slug of the label.
    """
    if path.suffix.lower() == ".json":
        return [CatalogueService(**row) for row in json.loads(path.read_text(encoding="utf-8"))]
    aliases = {k.lower(): v for k, v in (label_aliases or {}).items()}
    services = []
    with path.open(newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if "required_information" in r:
                labels = [x.strip() for x in r["required_information"].split(";") if x.strip()]
                keyed = {aliases.get(lbl.lower(), _slug(lbl)): lbl for lbl in labels}
                services.append(CatalogueService(
                    service_id=r["service_id"], name=r.get("name_en") or r.get("name", ""),
                    name_fi=r.get("name_fi"), description=r["description"],
                    required_info=list(keyed), required_info_labels=keyed,
                    eligibility=r.get("eligibility"), indicative_price=r.get("indicative_price")))
            else:
                services.append(CatalogueService(
                    service_id=r["service_id"], name=r["name"], description=r["description"],
                    keywords=[k.strip() for k in r.get("keywords", "").split(";") if k.strip()],
                    required_info=[k.strip() for k in r.get("required_info", "").split(";") if k.strip()]))
    return services


def load_customers(path: Path) -> list[Customer]:
    out = []
    with path.open(newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            row = {k: (None if (v or "").strip() in {"", "—", "-"} else v.strip()) for k, v in r.items()}
            email_addr = row.get("main_contact_email")
            if email_addr and not row.get("email_domain"):
                row["email_domain"] = email_addr.split("@")[-1].lower()
            row["is_placeholder"] = (row.get("name") or "").startswith("(") or row["customer_id"].upper().endswith("NEW")
            out.append(Customer(**{k: v for k, v in row.items() if k in Customer.model_fields}))
    return out

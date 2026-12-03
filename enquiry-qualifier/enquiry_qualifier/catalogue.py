"""Catalogue grounding.

* shortlist()      - cheap keyword retrieval so the LLM only sees relevant services
                     (swap for GAIK embedder + vector_store + retriever on big catalogues)
* ground()         - hard guardrail: drop any suggestion whose id is not in the catalogue
* essential_info() - deterministic list of facts needed before quoting
"""
from __future__ import annotations

import re

from .models import CatalogueService, ServiceSuggestion

# Needed for every quote, regardless of service.
BASE_REQUIRED_INFO = ["contact_person", "location", "desired_start_date"]

QUESTION_TEMPLATES = {
    "contact_person": "Who is the main contact person for this request (name, role, phone)?",
    "location": "At which address(es) / site(s) should the work be done?",
    "desired_start_date": "When would you like the work to start, and is there a hard deadline?",
    "site_count": "How many sites or office locations are involved?",
    "user_count": "How many users or employees need to be covered?",
    "floor_area_m2": "What is the approximate floor area (m²) to be covered?",
    "current_environment": "What is your current setup (hardware, cloud provider, key systems)?",
    "workload_count": "How many applications/servers/workloads are in scope?",
    "compliance_requirements": "Are there compliance requirements we must meet (e.g. ISO 27001, NIS2, GDPR)?",
    "support_hours": "Which support hours do you need (business hours or 24/7)?",
    "budget_range": "Do you have an indicative budget range for this work?",
    "move_date": "What is the planned move date?",
}


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-zåäö0-9\-]{3,}", text.lower()))


def shortlist(text: str, catalogue: list[CatalogueService], k: int = 8) -> list[tuple[CatalogueService, float, str]]:
    """Return (service, score, matched_terms) ranked by keyword overlap."""
    lowered = text.lower()
    toks = _tokens(text)
    ranked = []
    for s in catalogue:
        hits = [kw for kw in s.keywords if kw.lower() in lowered]
        name_hits = _tokens(s.name) & toks
        score = len(hits) * 2 + len(name_hits) * 0.5
        if score > 0:
            ranked.append((s, score, ", ".join(hits or sorted(name_hits))))
    ranked.sort(key=lambda r: r[1], reverse=True)
    return ranked[:k]


def ground(suggestions: list[ServiceSuggestion],
           catalogue: list[CatalogueService]) -> tuple[list[ServiceSuggestion], list[str]]:
    """Keep only suggestions that exist in the catalogue; return (kept, rejected_ids)."""
    by_id = {s.service_id: s for s in catalogue}
    kept, rejected = [], []
    for sug in suggestions:
        svc = by_id.get(sug.service_id)
        if svc is None:
            rejected.append(sug.service_id)
            continue
        sug.service_name = svc.name   # canonical name from catalogue, not the LLM
        kept.append(sug)
    return kept, rejected


def essential_info(service_ids: list[str], catalogue: list[CatalogueService],
                   base_keys: list[str] | None = None) -> dict[str, list[str]]:
    """key -> service_ids that need it (base keys map to ["*"])."""
    base = BASE_REQUIRED_INFO if base_keys is None else base_keys
    needed: dict[str, list[str]] = {k: ["*"] for k in base}
    by_id = {s.service_id: s for s in catalogue}
    for sid in service_ids:
        if sid not in by_id:
            continue
        for key in by_id[sid].required_info:
            needed.setdefault(key, [])
            if sid not in needed[key]:
                needed[key].append(sid)
    return needed


def question_for(key: str) -> str:
    return QUESTION_TEMPLATES.get(key, f"Could you provide: {key.replace('_', ' ')}?")


def catalogue_as_text(services: list[CatalogueService]) -> str:
    return "\n".join(f"- [{s.service_id}] {s.name}: {s.description}" for s in services)

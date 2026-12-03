"""Offline analyzer: regex + keyword retrieval. No API key needed.
Used for tests, demos and as a fallback when the LLM is unavailable."""
from __future__ import annotations

import re

from ..catalogue import shortlist
from ..models import (CatalogueService, Customer, Enquiry, ExtractedFact,
                      ServiceSuggestion)
from .base import AnalysisDraft

CITIES = r"(Espoo|Helsinki|Vantaa|Tampere|Turku|Oulu|Jyväskylä|Lahti|Kuopio|Stockholm|Tallinn)"
MONTHS = r"(January|February|March|April|May|June|July|August|September|October|November|December)"

PATTERNS: dict[str, list[str]] = {
    "site_count": [r"\b(\d+)\s+(?:sites|offices|office locations|locations|branches)\b"],
    "user_count": [r"\b(\d+)\s+(?:users|employees|staff|people|workstations)\b"],
    "floor_area_m2": [r"\b(\d[\d\s]*)\s*(?:m2|m²|sqm|square met(?:re|er)s)\b"],
    "workload_count": [r"\b(\d+)\s+(?:servers|virtual machines|VMs|applications|workloads)\b"],
    "compliance_requirements": [r"\b(ISO\s?27001|NIS2|GDPR|PCI[- ]DSS|SOC\s?2)\b"],
    "support_hours": [r"\b(24/7|24x7|business hours|office hours)\b"],
    "budget_range": [r"((?:€|EUR)\s?\d[\d\s,.]*k?|\d[\d\s,.]*\s?(?:€|EUR|euros))"],
    "move_date": [rf"\bmov(?:e|ing)\b[^.]*?\b(\d{{1,2}}\s+{MONTHS}(?:\s+\d{{4}})?|{MONTHS}\s+\d{{4}})"],
    "desired_start_date": [
        rf"\b(?:start|begin|by|before|ready)\b[^.]*?\b(\d{{1,2}}\s+{MONTHS}(?:\s+\d{{4}})?|{MONTHS}(?:\s+\d{{4}})?|Q[1-4](?:\s+\d{{4}})?)",
    ],
    "location": [rf"\b(?:in|at|located in|office in)\s+{CITIES}\b", r"Address:\s*(.+)"],
    "contact_person": [r"(?:Contact|Contact person|Name):\s*(.+)",
                       r"(?:Best regards|Kind regards|Regards|Br),?\s*\n\s*([A-ZÅÄÖ][\w\-]+\s+[A-ZÅÄÖ][\w\-]+)"],
    "current_environment": [r"((?:We|we)\s+(?:currently|today)\s+(?:use|run|have)[^.\n]*(?:\.|$))"],
}

NEED_CUES = re.compile(r"\b(need|needs|require|looking for|would like|want|interested in|help with|plan to)\b", re.I)


def _sentence_around(text: str, start: int, end: int) -> str:
    left = max(text.rfind(".", 0, start), text.rfind("\n", 0, start)) + 1
    right_candidates = [i for i in (text.find(".", end), text.find("\n", end)) if i != -1]
    right = min(right_candidates) + 1 if right_candidates else len(text)
    return " ".join(text[left:right].split())


class RuleBasedAnalyzer:
    name = "rule-based"

    def draft(self, enquiry: Enquiry, customer: Customer,
              catalogue: list[CatalogueService]) -> AnalysisDraft:
        text = enquiry.full_text()

        facts: list[ExtractedFact] = []
        for key, pats in PATTERNS.items():
            for pat in pats:
                m = re.search(pat, text, flags=re.I | re.M)
                if m:
                    facts.append(ExtractedFact(key=key, value=m.group(1).strip(),
                                               evidence=_sentence_around(text, m.start(), m.end())))
                    break

        sentences = re.split(r"(?<=[.!?])\s+|\n+", text)
        needs = [" ".join(s.split()) for s in sentences if NEED_CUES.search(s)][:6]

        suggestions = [
            ServiceSuggestion(service_id=s.service_id, service_name=s.name,
                              reason=f"Enquiry mentions: {terms}", evidence=terms,
                              score=round(score, 2))
            for s, score, terms in shortlist(text, catalogue, k=4) if score >= 2
        ]

        summary = (f"{customer.name} ({enquiry.sender or 'unknown sender'}) asks about "
                   f"'{enquiry.subject or 'no subject'}'. "
                   + (f"Main needs: {'; '.join(needs[:3])}" if needs else "No explicit need statement found."))
        return AnalysisDraft(summary=summary, needs=needs, facts=facts, suggestions=suggestions)

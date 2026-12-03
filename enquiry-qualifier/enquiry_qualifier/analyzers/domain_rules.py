"""Offline analyzer driven by a domain pack (no LLM, no API key).

Used for the hosted demo, tests and as the fallback when the LLM is unavailable.
It is deliberately conservative: a fact without a quote is not a fact."""
from __future__ import annotations

import re

from ..domains import Domain
from ..models import CatalogueService, Customer, Enquiry
from .base import AnalysisDraft

NEED = re.compile(r"\b(need|require|would like|looking for|interested in|can you|could you|quote"
                  r"|tarvits\w*|haluai\w*|halua\w*|harkitsee|kiinnostunut|voitteko|olisin|olisimme|tarjo\w*)\b", re.I)


class DomainRuleAnalyzer:
    name = "rule-based"

    def __init__(self, domain: Domain):
        self.domain = domain

    def draft(self, enquiry: Enquiry, customer: Customer,
              catalogue: list[CatalogueService]) -> AnalysisDraft:
        suggestions = self.domain.match_services(enquiry, catalogue)
        facts = self.domain.extract_facts(enquiry, customer)
        emails = [d.text for d in enquiry.documents if d.kind == "email"]
        sentences = [" ".join(s.split()) for t in emails for s in re.split(r"(?<=[.!?])\s+(?=[A-ZÅÄÖ\"'(])|\n+", t) if s.strip()]
        needs = [s for s in sentences if NEED.search(s)][:5] or sentences[1:3]

        who = customer.name if not customer.is_placeholder else f"New customer ({enquiry.sender or 'unknown sender'})"
        services = ", ".join(s.service_name for s in suggestions) or "no matching catalogue service"
        known = "; ".join(f"{f.key.replace('_', ' ')}: {f.value}" for f in facts[:6])
        summary = (f"{who} – \"{enquiry.subject or 'no subject'}\". Requested: {services}."
                   + (f" Known: {known}." if known else ""))
        return AnalysisDraft(summary=summary, needs=needs, facts=facts, suggestions=suggestions)

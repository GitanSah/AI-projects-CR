"""Domain packs: everything that is specific to one company's catalogue and language.

The workflow, guardrails, API and storage are generic. A domain pack supplies:
  * label_aliases   catalogue wording / customer-answer wording -> canonical fact key
  * match_services  which catalogue services the enquiry asks for (with reasons)
  * extract_facts   facts with verbatim evidence (used by the offline analyzer)
  * derive_facts    facts computed from other facts (e.g. 2 x 58 m2, sum of a 12-month table)
  * question_for    English + Finnish wording of the question for a missing fact
  * base_keys       facts needed for every quote (e.g. contact details for a new customer)
  * rules           deterministic business-rule flags (spam, not offered, eligibility...)
"""
from __future__ import annotations

from ..models import (CatalogueService, Customer, Enquiry, EnquiryAnalysis, ExtractedFact,
                      Flag, ServiceSuggestion)


class Domain:
    name = "generic"
    label_aliases: dict[str, str] = {}

    def match_services(self, enquiry: Enquiry, catalogue: list[CatalogueService]) -> list[ServiceSuggestion]:
        return []

    def extract_facts(self, enquiry: Enquiry, customer: Customer) -> list[ExtractedFact]:
        return []

    def derive_facts(self, facts: list[ExtractedFact], enquiry: Enquiry, customer: Customer) -> list[ExtractedFact]:
        return facts

    def question_for(self, key: str, catalogue: list[CatalogueService]) -> tuple[str, str | None]:
        from ..catalogue import question_for
        return question_for(key), None

    def base_keys(self, customer: Customer) -> list[str] | None:
        return None

    def rules(self, enquiry: Enquiry, customer: Customer, analysis: EnquiryAnalysis,
              selected_service_ids: list[str], catalogue: list[CatalogueService]) -> list[Flag]:
        return []

    def language(self, text: str) -> str | None:
        return None

    def canonical_key(self, label: str) -> str:
        return self.label_aliases.get(label.strip().lower(), label.strip().lower().replace(" ", "_"))

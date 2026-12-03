"""GAIK-backed analyzer.

    pip install "gaik[extract,parser]"          # + gaik[llm-anthropic] / gaik[llm-google] if needed
    export AZURE_API_KEY=...  (or the env vars for your provider, see GAIK multi-provider guide)

Pipeline per enquiry:
    catalogue.shortlist()  ->  SchemaGenerator (once, cached)  ->  DataExtractor
    -> AnalysisDraft  ->  base.finalize() guardrails (same as offline analyzer)

GAIK APIs used (gaik.software_components):
    llm.get_llm_config(provider, **overrides)
    extractor.SchemaGenerator(config=..., model=..., temperature=..., reasoning_effort=...)
        .generate_schema(user_requirements=str)  ->  Pydantic model
        .item_requirements                         ->  field specs
    extractor.DataExtractor(config=..., ...)
        .extract(extraction_model=, requirements=, user_requirements=, documents=[str]) -> list[dict]
Check signatures against your installed gaik version; the toolkit moves quickly.
"""
from __future__ import annotations

from ..catalogue import BASE_REQUIRED_INFO, catalogue_as_text, shortlist
from ..models import (CatalogueService, Customer, Enquiry, ExtractedFact,
                      ServiceSuggestion)
from .base import AnalysisDraft


def _all_info_keys(catalogue: list[CatalogueService]) -> list[str]:
    keys = list(BASE_REQUIRED_INFO)
    for s in catalogue:
        keys += [k for k in s.required_info if k not in keys]
    return keys


def _labels(catalogue: list[CatalogueService]) -> dict[str, str]:
    out: dict[str, str] = {}
    for s in catalogue:
        out.update(s.required_info_labels)
    return out


def build_requirements(info_keys: list[str], labels: dict[str, str] | None = None) -> str:
    """Plain-language spec handed to GAIK's SchemaGenerator. Flat structure on
    purpose: flat schemas extract more reliably than nested ones."""
    lines = [
        "Extract from a B2B customer enquiry (email body + attachments) for a sales coordinator.",
        "Only use what the CUSTOMER wrote. Never guess. Leave a field empty if not stated.",
        "Fields:",
        "- summary (string): 3-5 sentence neutral summary of what the customer wants",
        "- customer_needs (list of strings): each distinct need, in the customer's terms",
        "- matched_service_ids (list of strings): ids in square brackets from the CANDIDATE SERVICES "
        "section that fit the needs; never invent ids",
        "- match_reasons (list of strings): one reason per matched id, same order",
    ]
    labels = labels or {}
    lines.insert(1, "The customer may write in Finnish or English; keep values in the customer's words.")
    for k in info_keys:
        what = f" ({labels[k]})" if k in labels else ""
        lines.append(f"- {k} (string){what}: value as stated by the customer, empty if not stated")
        lines.append(f"- {k}_evidence (string): exact quote from the customer's text supporting {k}, "
                     "empty if not stated")
    return "\n".join(lines)


class GaikAnalyzer:
    name = "gaik"

    def __init__(self, provider: str = "azure", model: str | None = None,
                 reasoning_effort: str | None = "low", domain=None, **config_overrides):
        from gaik.software_components.extractor import DataExtractor, SchemaGenerator
        from gaik.software_components.llm import get_llm_config

        self._config = get_llm_config(provider, **config_overrides)
        opts = {"model": model, "temperature": None if reasoning_effort else 0.0,
                "reasoning_effort": reasoning_effort}
        self._generator = SchemaGenerator(config=self._config, **opts)
        self._extractor = DataExtractor(config=self._config, **opts)
        self._schema = None
        self._requirements_text = None

    def _ensure_schema(self, catalogue: list[CatalogueService]) -> None:
        # Generated once per catalogue version and reused (GAIK recommends saving it).
        if self._schema is None:
            self._requirements_text = build_requirements(_all_info_keys(catalogue), _labels(catalogue))
            self._schema = self._generator.generate_schema(user_requirements=self._requirements_text)

    def draft(self, enquiry: Enquiry, customer: Customer,
              catalogue: list[CatalogueService]) -> AnalysisDraft:
        self._ensure_schema(catalogue)
        text = enquiry.full_text()

        candidates = [s for s, _, _ in shortlist(text, catalogue, k=10)] or catalogue[:15]
        if len(catalogue) <= 15:
            candidates = catalogue   # small catalogue: give the model all of it
        document = (f"CUSTOMER: {customer.name}\nSUBJECT: {enquiry.subject}\n\n"
                    f"=== CUSTOMER TEXT ===\n{text}\n\n"
                    f"=== CANDIDATE SERVICES (reference only, not customer text) ===\n"
                    f"{catalogue_as_text(candidates)}")

        rows = self._extractor.extract(
            extraction_model=self._schema,
            requirements=self._generator.item_requirements,
            user_requirements=self._requirements_text,
            documents=[document],
        )
        row = rows[0] if rows else {}
        if hasattr(row, "model_dump"):
            row = row.model_dump()

        facts = []
        for key in _all_info_keys(catalogue):
            value = str(row.get(key) or "").strip()
            if value:
                facts.append(ExtractedFact(key=key, value=value,
                                           evidence=str(row.get(f"{key}_evidence") or "")))

        ids = list(row.get("matched_service_ids") or [])
        reasons = list(row.get("match_reasons") or [])
        suggestions = [ServiceSuggestion(service_id=str(sid).strip("[] "), service_name="",
                                         reason=reasons[i] if i < len(reasons) else "")
                       for i, sid in enumerate(ids)]

        return AnalysisDraft(summary=str(row.get("summary") or ""),
                             needs=[str(n) for n in row.get("customer_needs") or []],
                             facts=facts, suggestions=suggestions)

"""Analyzer contract + the deterministic post-processing every backend shares.

The LLM is good at reading messy text; it is not trusted to decide what is
missing or which services exist. So every backend returns a *draft*, and
`finalize()` enforces:
  1. suggestions must exist in the catalogue (grounding)
  2. missing information = required keys of suggested services + base keys
     that have no extracted fact with evidence (asked, never assumed)
"""
from __future__ import annotations

from typing import Protocol

from ..catalogue import essential_info, ground
from ..catalogue import question_for as default_question
from ..models import (CatalogueService, Customer, Enquiry, EnquiryAnalysis,
                      ExtractedFact, MissingInfoQuestion, ServiceSuggestion)


class AnalysisDraft:
    def __init__(self, summary: str, needs: list[str], facts: list[ExtractedFact],
                 suggestions: list[ServiceSuggestion]):
        self.summary, self.needs, self.facts, self.suggestions = summary, needs, facts, suggestions


class Analyzer(Protocol):
    name: str

    def draft(self, enquiry: Enquiry, customer: Customer,
              catalogue: list[CatalogueService]) -> AnalysisDraft: ...


def _has_value(f: ExtractedFact | None) -> bool:
    if f is None or not f.value.strip():
        return False
    if f.source == "enquiry" and not f.evidence.strip():
        return False          # a value with no quote behind it counts as an assumption
    return f.value.strip().lower() not in {"unknown", "n/a", "none", "not specified", "null"}


def _norm(s: str) -> str:
    return " ".join(s.lower().split())


def evidence_is_in_source(evidence: str, source_text: str) -> bool:
    """Quote must really appear in the customer's text (exact, or >=80% of its words)."""
    ev, src = _norm(evidence), _norm(source_text)
    if not ev:
        return False
    if ev in src:
        return True
    words = [w for w in ev.split() if len(w) > 2]
    return bool(words) and sum(w in src for w in words) / len(words) >= 0.8


def finalize(draft: AnalysisDraft, catalogue: list[CatalogueService], analyzer_name: str,
             previous_questions: list[MissingInfoQuestion] | None = None,
             source_text: str | None = None, base_keys: list[str] | None = None,
             question_for=None) -> EnquiryAnalysis:
    """question_for(key, catalogue) -> (english, finnish|None); defaults to generic templates."""
    suggestions, rejected = ground(draft.suggestions, catalogue)
    if source_text is not None:   # hallucinated quote -> treat the fact as unknown
        for f in draft.facts:
            if f.source == "enquiry" and not evidence_is_in_source(f.evidence, source_text):
                f.evidence = ""
    facts = {f.key: f for f in draft.facts}

    needed = essential_info([s.service_id for s in suggestions], catalogue, base_keys)
    prev = {q.key: q for q in previous_questions or []}
    questions = []
    for key, services in needed.items():
        if _has_value(facts.get(key)):
            continue
        if key in prev:
            q = prev[key]
        elif question_for is not None:
            en, fi = question_for(key, catalogue)
            q = MissingInfoQuestion(key=key, question=en, question_fi=fi)
        else:
            q = MissingInfoQuestion(key=key, question=default_question(key))
        q.needed_for = services
        questions.append(q)

    return EnquiryAnalysis(
        summary=draft.summary,
        customer_needs=draft.needs,
        facts=list(facts.values()),
        suggestions=suggestions,
        questions=questions,
        analyzer=analyzer_name,
        rejected_suggestions=rejected,
    )

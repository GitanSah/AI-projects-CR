"""Orchestrates the six workflow steps as an explicit state machine.

NEW -> ANALYSED -> AWAITING_CUSTOMER <-> READY_FOR_DECISION -> PROCEEDED | CLOSED

Rules enforced here (not in the UI, so every client gets them):
* the AI never decides; only a named coordinator can proceed or close
* "Proceed to quotation" is blocked while essential questions are open,
  unless the coordinator explicitly overrides and says why
* the first AI draft is kept unchanged next to the corrected version (audit)
"""
from __future__ import annotations

from pathlib import Path

from .analyzers import Analyzer, AnalysisDraft, finalize
from .crm import CRMAdapter
from .ingest import load_enquiry_email
from .domains import Domain
from .models import (CatalogueService, Customer, Decision, DecisionOutcome, Enquiry, SourceDocument,
                     EnquiryAnalysis, EnquiryStatus, ExtractedFact,
                     QualificationRecord, ServiceSuggestion)


class WorkflowError(ValueError):
    pass


class QualificationService:
    def __init__(self, analyzer: Analyzer, catalogue: list[CatalogueService],
                 customers: list[Customer], crm: CRMAdapter, domain: Domain | None = None):
        self.analyzer = analyzer
        self.catalogue = catalogue
        self.customers = {c.customer_id: c for c in customers}
        self.crm = crm
        self.domain = domain or Domain()

    def customer_of(self, rec: QualificationRecord) -> Customer:
        return self.customers.get(rec.enquiry.customer_id) or Customer(
            customer_id=rec.enquiry.customer_id, name=rec.enquiry.customer_id, is_placeholder=True)

    # Step 1 -----------------------------------------------------------------
    def start(self, customer_id: str, email_path: Path, attachments: list[Path] | None = None,
              coordinator: str = "coordinator") -> QualificationRecord:
        if customer_id not in self.customers:
            raise WorkflowError(f"Unknown customer {customer_id!r}; select one from the customer list")
        return self.start_from_enquiry(load_enquiry_email(Path(email_path), customer_id, attachments),
                                       coordinator)

    def start_from_enquiry(self, enquiry: Enquiry, coordinator: str = "coordinator") -> QualificationRecord:
        if enquiry.customer_id not in self.customers:
            raise WorkflowError(f"Unknown customer {enquiry.customer_id!r}; select one from the customer list")
        if not any(d.text.strip() for d in enquiry.documents):
            raise WorkflowError("The enquiry has no readable text")
        rec = QualificationRecord(enquiry=enquiry)
        rec.log(coordinator, "uploaded",
                f"{len(enquiry.documents)} document(s): {[d.name for d in enquiry.documents]}")
        return rec

    def add_documents(self, rec: QualificationRecord, documents: list[SourceDocument],
                      coordinator: str) -> EnquiryAnalysis:
        """A follow-up e-mail or late attachment: add it and re-analyse, keeping recorded answers."""
        if rec.status in (EnquiryStatus.PROCEEDED, EnquiryStatus.CLOSED):
            raise WorkflowError(f"Enquiry already {rec.status.value}")
        rec.enquiry.documents.extend(documents)
        rec.log(coordinator, "documents_added", ", ".join(d.name for d in documents))
        return self.analyse(rec)

    # Steps 2-3 --------------------------------------------------------------
    def analyse(self, rec: QualificationRecord) -> EnquiryAnalysis:
        customer = self.customer_of(rec)
        previous = rec.current_analysis
        draft = self.analyzer.draft(rec.enquiry, customer, self.catalogue)
        if previous is not None:   # never lose what the customer already answered
            known = {f.key for f in draft.facts}
            draft.facts += [f for f in previous.facts
                            if f.source in ("customer_answer", "coordinator") and f.key not in known]
        draft.facts = self.domain.derive_facts(draft.facts, rec.enquiry, customer)
        analysis = finalize(draft, self.catalogue, self.analyzer.name,
                            previous_questions=previous.questions if previous else None,
                            source_text=rec.enquiry.full_text(),
                            base_keys=self.domain.base_keys(customer),
                            question_for=self.domain.question_for)
        if previous is not None:   # keep answered questions visible for the audit trail
            new_keys = {q.key for q in analysis.questions}
            analysis.questions = [q for q in previous.questions if q.answered and q.key not in new_keys] \
                + analysis.questions
        analysis.language = self.domain.language(rec.enquiry.full_text())
        analysis.flags = self.domain.rules(rec.enquiry, customer, analysis,
                                           [s.service_id for s in analysis.suggestions], self.catalogue)
        if rec.ai_analysis is None:
            rec.ai_analysis = analysis.model_copy(deep=True)
        rec.current_analysis = analysis
        rec.selected_service_ids = [s.service_id for s in analysis.suggestions]
        rec.final_summary = None
        self._update_status(rec)
        rec.log(f"ai:{self.analyzer.name}", "analysed",
                f"{len(analysis.suggestions)} suggestion(s), {len(analysis.questions)} open question(s)"
                + (f", rejected non-catalogue ids {analysis.rejected_suggestions}"
                   if analysis.rejected_suggestions else ""))
        return analysis

    # Step 4 -----------------------------------------------------------------
    def record_answers(self, rec: QualificationRecord, answers: dict[str, str],
                       coordinator: str) -> EnquiryAnalysis:
        a = self._require_analysis(rec)
        if rec.status in (EnquiryStatus.PROCEEDED, EnquiryStatus.CLOSED):
            raise WorkflowError(f"Enquiry already {rec.status.value}")
        facts = {f.key: f for f in a.facts}
        questions = {q.key: q for q in a.questions}
        for raw_key, value in answers.items():
            if not (value and value.strip()):
                continue
            # answers may use catalogue wording ("street address") or the key itself
            key = raw_key if raw_key in questions else self.domain.canonical_key(raw_key)
            facts[key] = ExtractedFact(key=key, value=value.strip(), source="customer_answer",
                                       evidence=f"Answer recorded by {coordinator}")
            if key in questions:
                questions[key].answer = value.strip()
        self._recompute(rec, list(facts.values()))
        rec.log(coordinator, "answers_recorded", ", ".join(f"{k}={v}" for k, v in answers.items()))
        return rec.current_analysis

    # Step 5a ----------------------------------------------------------------
    def correct(self, rec: QualificationRecord, coordinator: str, summary: str | None = None,
                service_ids: list[str] | None = None) -> EnquiryAnalysis:
        self._require_analysis(rec)
        if summary is not None:
            if not summary.strip():
                raise WorkflowError("Summary cannot be empty")
            rec.final_summary = summary.strip()
            rec.log(coordinator, "summary_corrected")
        if service_ids is not None:
            valid = {s.service_id for s in self.catalogue}
            bad = [s for s in service_ids if s not in valid]
            if bad:
                raise WorkflowError(f"Not in catalogue: {bad}")
            rec.selected_service_ids = list(dict.fromkeys(service_ids))
            # Changing services can change what info is essential -> recompute
            self._recompute(rec, rec.current_analysis.facts)
            rec.log(coordinator, "services_selected", ", ".join(rec.selected_service_ids))
        return rec.current_analysis

    # Step 5b + 6 ------------------------------------------------------------
    def decide(self, rec: QualificationRecord, outcome: DecisionOutcome, reason: str,
               coordinator: str, override_missing_info: bool = False) -> str:
        a = self._require_analysis(rec)
        if rec.status in (EnquiryStatus.PROCEEDED, EnquiryStatus.CLOSED):
            raise WorkflowError(f"Enquiry already {rec.status.value}")
        open_q = [q for q in a.questions if not q.answered]
        blockers = self._blocking_flags(rec)
        if outcome == DecisionOutcome.PROCEED:
            if not rec.selected_service_ids:
                raise WorkflowError("Select at least one catalogue service before proceeding")
            if (open_q or blockers) and not override_missing_info:
                parts = []
                if open_q:
                    parts.append("essential information missing -> " + "; ".join(q.key for q in open_q))
                if blockers:
                    parts.append("business rule -> " + " | ".join(f.message for f in blockers))
                raise WorkflowError("Cannot proceed: " + "; ".join(parts)
                                    + ". Resolve it or override with a reason.")
        decision = Decision(outcome=outcome, reason=reason, decided_by=coordinator,
                            override_missing_info=bool(open_q or blockers) and override_missing_info)
        rec.final_summary = rec.final_summary or a.summary
        rec.decision = decision
        rec.status = (EnquiryStatus.PROCEEDED if outcome == DecisionOutcome.PROCEED
                      else EnquiryStatus.CLOSED)
        rec.log(coordinator, "decided", f"{outcome.value}: {reason}"
                + (" [override: proceeded despite open questions or rule blockers]" if decision.override_missing_info else ""))
        location = self.crm.save_qualification(rec)
        rec.log("system", "saved_to_crm", location)
        self.crm.save_qualification(rec)   # persist the save event too
        return location

    def proceed_blockers(self, rec: QualificationRecord) -> list[str]:
        """Why 'Proceed to quotation' is not allowed yet (empty list = allowed)."""
        if rec.status in (EnquiryStatus.PROCEEDED, EnquiryStatus.CLOSED):
            return [f"Enquiry already {rec.status.value}"]
        if rec.current_analysis is None:
            return ["Not analysed yet"]
        reasons = []
        if not rec.selected_service_ids:
            reasons.append("No catalogue service selected")
        reasons += [f"Missing: {q.key}" for q in rec.current_analysis.questions if not q.answered]
        reasons += [f.message for f in self._blocking_flags(rec)]
        return reasons

    @staticmethod
    def _blocking_flags(rec: QualificationRecord) -> list:
        a = rec.current_analysis
        if a is None:
            return []
        return [f for f in a.flags if f.severity == "blocker"
                and (f.service_id is None or f.service_id in rec.selected_service_ids)]

    # internals --------------------------------------------------------------
    def _recompute(self, rec: QualificationRecord, facts: list[ExtractedFact]) -> None:
        a = rec.current_analysis
        by_id = {s.service_id: s for s in a.suggestions}
        cat = {s.service_id: s for s in self.catalogue}
        suggestions = [by_id.get(sid) or ServiceSuggestion(service_id=sid, service_name=cat[sid].name,
                                                           reason="Selected by coordinator")
                       for sid in rec.selected_service_ids if sid in cat]
        customer = self.customer_of(rec)
        facts = self.domain.derive_facts(list(facts), rec.enquiry, customer)
        draft = AnalysisDraft(a.summary, a.customer_needs, facts, suggestions)
        new = finalize(draft, self.catalogue, a.analyzer, previous_questions=a.questions,
                       base_keys=self.domain.base_keys(customer), question_for=self.domain.question_for)
        # keep answered questions visible for the audit trail
        answered = [q for q in a.questions if q.answered and q.key not in {n.key for n in new.questions}]
        new.questions = answered + new.questions
        new.rejected_suggestions = a.rejected_suggestions
        new.language = a.language
        new.flags = self.domain.rules(rec.enquiry, customer, new, rec.selected_service_ids, self.catalogue)
        rec.current_analysis = new
        self._update_status(rec)

    @staticmethod
    def _require_analysis(rec: QualificationRecord) -> EnquiryAnalysis:
        if rec.current_analysis is None:
            raise WorkflowError("Run analyse() first")
        return rec.current_analysis

    @staticmethod
    def _update_status(rec: QualificationRecord) -> None:
        open_q = [q for q in rec.current_analysis.questions if not q.answered]
        rec.status = EnquiryStatus.AWAITING_CUSTOMER if open_q else EnquiryStatus.READY_FOR_DECISION

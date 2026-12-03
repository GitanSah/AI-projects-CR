# UC9 – Customer Enquiry Review · GAIK Hackathon submission

**Team:** Gitanjali Sahoo · **Date:** 3 December 2026
**Live demo:** https://enquiry-qualifier.lovable.app/ (UI) · https://enquiry-qualifier-api.onrender.com/docs (API)
**Code:** https://github.com/GitanSah/AI-projects-CR (folder `enquiry-qualifier/`)

The solution assesses incoming customer enquiries for **Arvotec Oy** (fictional technical building services).
It decides with the coordinator whether to proceed to quotation. The AI reads the e-mail and its attachments,
summarises the needs, suggests services **from the actual catalogue**, checks the catalogue's eligibility rules,
and lists the **questions to ask** when information is missing. A coordinator answers, corrects and decides, and
the result is saved against the customer in a CRM store.

---

## C1 · Problem fit and business value

**Problem.** A sales coordinator reads every enquiry and attachment by hand, checks the catalogue, chases missing
details and records a decision. That is slow, and quotes end up based on incomplete or ineligible requests. The
UC9 inbox shows how mixed the input is:

- Finnish and English e-mails
- spreadsheet, PDF and Word attachments
- a follow-up e-mail that belongs to an earlier enquiry
- spam
- emergencies the company doesn't serve
- new customers not in the customer list
- requests that break a catalogue rule (for example HVAC maintenance outside Uusimaa and Pirkanmaa)

**Users.** The *sales coordinator*, who is the primary user and the decision-maker. *Sales or technical experts*
receive qualified enquiries. *Management* sees decisions and reasons in the CRM.

**Value.** Each item below is stated as a hypothesis to measure in a pilot (see C5).

| Value dimension (GAIK value framework) | What changes |
|---|---|
| Informational | Every enquiry gets the same structured view: needs, catalogue matches, facts **with the quote they rest on**, missing information, rule findings. |
| Operational | Less reading and checking: the catalogue's required information and eligibility limits are applied automatically. Spam and out-of-scope requests are flagged at once. The questions arrive ready to send, in the customer's language. |
| Economic | Fewer quotes prepared for ineligible or incomplete requests, and faster replies on the profitable ones. |
| Social | Customers get one complete set of questions instead of several back-and-forth e-mails. Urgent out-of-scope requests (a water leak) are told to look elsewhere *today*. |
| Emotional | The coordinator stays in control: the AI prepares, the person decides. Every override is recorded with a reason. |

**Assumptions.** The catalogue's *required information* and *eligibility* columns are the company's real
qualification rules. One coordinator owns each enquiry. The CRM accepts a structured note per decision.

**Limitations.**
- The offline analyzer's patterns were developed on the 10 UC9 e-mails (see C4).
- There is no real CRM, e-mail inbox or sign-in integration.
- Prices are only shown, not calculated into a quote.

## C2 · Use of GAIK components

| Need | GAIK component | How it is used | Where |
|---|---|---|---|
| Model provider (Azure OpenAI, CSC Aitta, Gemini, Anthropic) | `software_components.llm.get_llm_config` | One config, chosen with `LLM_PROVIDER`. Aitta keeps processing in Finland. | `analyzers/gaik_analyzer.py` |
| Define what to extract | `extractor.SchemaGenerator` | The schema is generated **once from the catalogue itself**. Each `required_information` label becomes a value field plus an `_evidence` field. It is regenerated when the catalogue changes. | `GaikAnalyzer._ensure_schema` |
| Extract needs, facts and matched services | `extractor.DataExtractor` | Extracts from the e-mail, the attachments and the candidate services. Values must quote the customer. | `GaikAnalyzer.draft` |
| Attachments | `parsers.PyMuPDFParser`, `parsers.DocxParser` (spreadsheets: `SpreadsheetParser`) | Used when `gaik[parser]` is installed, with local fallbacks (pypdf, python-docx, openpyxl). | `ingest.parse_file` |
| Guardrails around the LLM | Own code | The LLM output **never decides**. Suggested service ids must exist in the catalogue. A quote that isn't in the customer's text is discarded and the fact becomes a question. Missing information is computed from the catalogue, and business rules are deterministic. | `analyzers/base.finalize`, `domains/arvotec.rules` |

Next GAIK components, designed in but not built:
- `DocumentClassifier` for spam, complaint or quote triage, replacing the rule-based spam flag
- `LLMJudge` to score summary faithfulness
- `evaluators` to run `evaluation/expected_uc9.json` against the LLM path
- `retriever` with an embedder for large catalogues

**Honest status:** the GAIK path is implemented against the documented GAIK APIs (extractor and parser READMEs,
Dec 2026). It is tested with a stubbed GAIK, including a hallucinated service and a hallucinated quote, which are
both caught. It has **not been run against a live model in this submission**, because no model key was available
in the build environment. The hosted demo uses the offline analyzer (`ANALYZER=rule-based`). To run the GAIK path:

```bash
pip install "gaik[extract,parser]"
ANALYZER=gaik LLM_PROVIDER=azure python -m enquiry_qualifier.evaluate   # or LLM_PROVIDER=aitta
```

## C3 · Workflow coherence

```
1 Coordinator selects the customer (or it is matched from the sender), uploads the e-mail, attachments and catalogue
2 AI: summary, needs, catalogue services, facts + quotes, business-rule flags
3 AI: questions for missing information (EN + FI)
       ├─ follow-up e-mail arrives  → added to the same enquiry, re-analysed, answers kept
4 Coordinator contacts the customer and enters the answers  → questions close, rules re-checked
5 Coordinator corrects the summary and services, then chooses
       Proceed to quotation  — blocked while information is missing or a rule blocks it (override = reason + audit)
       Close enquiry         — always possible, with a reason (spam, not offered, ineligible...)
6 Summary + decision + full record saved against the customer (CRM store); audit trail kept
```

**States:** `awaiting_customer → ready_for_decision → proceeded_to_quotation | closed`

**Decision points:**
- Is the request in scope (spam, or a service that isn't offered)?
- Which services apply?
- Is anything essential missing?
- Does an eligibility rule block it?
- Proceed or close?

**Human interaction:** the AI never proceeds or closes an enquiry. Only a named coordinator does, with a reason,
and the original AI draft is kept next to the coordinator's corrected version.

How the 10 UC9 e-mails come out (state after seeding):

| Enquiry | Outcome |
|---|---|
| ENQ-01 energy audit + PV | Energy audit eligible (6 400 m² ≥ 1 000 m²). 12-month consumption read from the .xlsx (≈ 789 MWh electricity). Only the PV roof and grid facts are asked. |
| ENQ-02 + ENQ-09 indoor air | The follow-up is merged. 2 × 58 m², 2019 survey and permission for openings are found. Only the **street address** is asked. The 2019 condition survey is *not* mistaken for a new request. |
| ENQ-03 leaking ceiling | Urgent + *emergency plumbing not offered*. Recommendation: close today with a referral. |
| ENQ-04 daycare renovation | Asbestos and hazardous-materials survey is **mandatory** (built 1981). All information present, so ready to quote. |
| ENQ-05 thermal imaging | New customer. After the customer's answers, address and January timing are within the Nov–Mar season, so ready. |
| ENQ-06 PV + HVAC Turku | PV eligible (flat roof 4 000 m²). **HVAC maintenance blocked: Uusimaa and Pirkanmaa only.** Response time is asked. |
| ENQ-07 SEO offer | Spam. Close without a reply. |
| ENQ-08 duct cleaning | After the answers (1 350 m², supply and exhaust ventilation), ready to quote. |
| ENQ-10 new-building HVAC design | Design of new buildings is not offered, and it's a new customer. Close with a referral. |

## C4 · Completeness and transparency

| Works (tested) | Simulated / stand-in | Still to build |
|---|---|---|
| End-to-end workflow, REST API, Lovable UI, Postgres persistence, follow-up merge, customer matching, EN/FI questions, catalogue eligibility rules, CI on every push | **CRM** = Postgres tables `crm_qualifications` (JSON payload per decision) instead of Dynamics or HubSpot · **Inbox** = uploaded .eml or pasted text · **Offline analyzer** = rule patterns for this catalogue | Live GAIK + LLM evaluation · real CRM and mailbox connectors · sign-in and roles · quote generation with prices · held-out evaluation set |

**Evaluation** (`python -m enquiry_qualifier.evaluate`, labels in `evaluation/expected_uc9.json`, hand-checked
against the catalogue PDF): with the offline analyzer, **100 %** on services, missing-information questions,
rule flags and routing for all 9 enquiries.
⚠️ These are the same e-mails the patterns were written on, so the score shows the rules are implemented
correctly, **not** that they generalise. New wording will be missed by the regex patterns. That is the job of the
GAIK/LLM path, and the same script measures it.

**Run it yourself:**

```bash
cd enquiry-qualifier
pip install -r requirements.txt
python -m enquiry_qualifier.seed --show      # all UC9 enquiries with facts, questions, flags
python -m enquiry_qualifier.evaluate         # metrics table
python -m pytest -q                          # unit, regression, API and storage tests
uvicorn api.app:app --reload                 # API on http://127.0.0.1:8000/docs (loads UC9 data on first start)
```

## C5 · Adoption and impact

**Where it fits:** between the shared sales inbox and the CRM. The coordinator works from one screen per enquiry
instead of the inbox, the catalogue PDF and the CRM side by side.

**Process changes:**
1. Triage becomes immediate: spam, out-of-scope and new-customer cases are flagged on arrival.
2. "Chasing details" becomes one complete question list per enquiry, in Finnish or English.
3. Every decision has a reason and lands in the CRM, so management can see why enquiries were closed.
4. Catalogue rules (minimum area, season, region) are applied the same way by everyone.

**Adoption** (GAIK critical-factors canvas):

| Factor | What it means here |
|---|---|
| People | Coordinators keep the decision, and the AI's draft and their corrections are visible. Pilot with one coordinator first. |
| Organisational elements | The catalogue owner maintains `required_information` and eligibility; that *is* the configuration. |
| Organisational acceptance | Every flag explains its rule in plain words, and overrides are allowed with a reason. |
| Technology | Runs as a small API next to the CRM; storage is Postgres; the LLM provider is configurable (EU or Finland). |

**How benefits are measured** (pilot, 4–6 weeks, baseline = 2 weeks of current practice):

| KPI | Source |
|---|---|
| Time from enquiry to first reply, and to qualification decision | audit timestamps |
| Back-and-forth rounds per enquiry | answers recorded per enquiry |
| Share of quotes started with complete information | open questions at decision |
| Overrides and corrections | `override_missing_info`; AI draft vs coordinator version (also the quality signal for the AI) |
| Wrongly accepted ineligible requests | rule blockers overridden |
| Coordinator satisfaction | short survey |

## C6 · Code and instructions quality

- **Structure:** generic workflow, guardrails, API and storage, plus a **domain pack** (`domains/arvotec.py`) for
  everything specific to this company and language. A new catalogue means a new domain pack, not a rewrite.
- **Configuration:** environment variables only (`DATASET`, `ANALYZER`, `LLM_PROVIDER`, `DATABASE_URL`,
  `API_KEY`, `SEED_DEMO_DATA`, `CORS_ORIGINS`), described in the README and `render.yaml`.
- **Error handling:** typed Pydantic models; business-rule violations return 409 with a readable reason; upload
  type and size limits; unknown customers fall back to the "new customer" placeholder.
- **Tests:** unit, workflow, API, Postgres (service container in CI), a GAIK adapter test with a stub, and
  regression tests that pin the expected handling of every UC9 e-mail. GitHub Actions runs them on Python
  3.11–3.13.
- **Reproducibility:** the UC9 data ships in `datasets/arvotec_uc9/`, and seeding runs the e-mails through the
  real workflow in date order.

## C7 · Responsible AI

**Data and privacy**
- Enquiries contain personal data (names, e-mails, phone numbers, addresses), so GDPR applies.
- Use an EU or Finnish model endpoint (`LLM_PROVIDER=aitta` for CSC, or Azure OpenAI in an EU region) with no
  training on customer data.
- Only the enquiry text is sent to the model.
- Postgres in the EU (Neon Frankfurt in the demo).
- A retention rule is needed, for example deleting closed, non-customer enquiries after N months.
- The public demo uses only the synthetic UC9 data and says so on screen.

**AI risks and mitigations**

| Risk | Mitigation |
|---|---|
| Hallucinated services | Ids are checked against the catalogue |
| Invented facts | A fact needs a quote found in the customer's text, otherwise it becomes a question |
| Missed requirements | Required information comes from the catalogue, not the model |
| Inconsistent decisions | Rules are deterministic and explained |
| Prompt injection inside e-mails | The model only extracts; it cannot trigger actions |
| Over-reliance | Proceeding with gaps needs an explicit override and a reason |

**Human oversight:** a human decides every enquiry. The AI draft, corrections, answers, overrides and the decision
are all in the audit trail.

**EU AI Act:**
- This is a B2B sales-support tool. It is not one of the high-risk uses in Annex III: no employment,
  creditworthiness, essential-services or biometric decisions about people.
- The main duties are **AI literacy** for the staff who use it (Art. 4) and **transparency**: staff know the
  summaries and suggestions are AI-generated, and if customer-facing replies are ever drafted by AI, that should be
  disclosed.
- If the system later scored or ranked *individual* customers in a way that affects their access to services,
  the classification would need to be re-assessed.
- The LLM itself is a general-purpose AI model whose provider carries the GPAI obligations. Arvotec is the
  *deployer*.

## How this was built

I designed and built this solution with **Claude (Anthropic) as an AI coding assistant**. I defined the problem,
workflow, requirements and priorities, chose the architecture and deployment (FastAPI, Render, Neon Postgres,
Lovable), reviewed the generated code and tested the deployed app end to end. Claude helped write code, tests and
documentation, and helped research the GAIK toolkit APIs. All decisions, the business rules taken from the Arvotec
catalogue, and the final submission were reviewed and approved by me. The commit history shows this collaboration
(`Co-Authored-By: Claude`).

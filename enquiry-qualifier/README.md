# Enquiry Qualifier: AI-assisted enquiry assessment before quotation

> **GAIK hackathon UC9 – Customer Enquiry Review.** Runs on the UC9 synthetic data (Arvotec Oy, technical
> building services) in `datasets/arvotec_uc9/`. See **[SUBMISSION.md](SUBMISSION.md)** for the evaluation
> criteria C1–C7, what works, what's simulated and what's still to build.
>
> ```bash
> python -m enquiry_qualifier.seed --show   # the 10 UC9 e-mails through the workflow
> python -m enquiry_qualifier.evaluate      # metrics against evaluation/expected_uc9.json
> ```

This tool helps a sales coordinator qualify an incoming customer enquiry. The AI reads the email and its
attachments, summarises the customer's needs, suggests services from the **actual catalogue**, and lists
the **questions to ask** when essential information is missing. The coordinator answers, corrects and
decides. The result is saved against the customer in the CRM.

## 🚀 Live demo

| | Link |
|---|---|
| **App** (Lovable front end) | https://enquiry-qualifier.lovable.app/ |
| **API** (FastAPI on Render) | https://enquiry-qualifier-api.onrender.com/docs |
| **Health check** | https://enquiry-qualifier-api.onrender.com/health |

The demo uses made-up sample data and runs in offline mode, with no AI key. The free Render service
sleeps when idle, so the first request can take up to a minute. To see the full workflow quickly,
click **Try demo enquiry**.

```
python -m enquiry_qualifier.cli --analyzer rule-based        # offline demo, no API key
python -m enquiry_qualifier.cli --analyzer gaik --provider azure
python -m pytest -q                                           # tests (API tests need requirements.txt)
uvicorn api.app:app --reload                                  # REST API, see section 5
```

---

## 1. Design principles

| Problem today | Design response |
|---|---|
| Slow manual reading | LLM extraction over the email and all attachments in one pass |
| Inconsistent decisions | Fixed schema, the same checklist for every enquiry, a state machine, and a reason for every decision |
| Quotes based on incomplete info | **Missing info is computed deterministically** from the catalogue's `required_info`. It is never left to the LLM's judgement |
| AI inventing services | Every suggested `service_id` must exist in the catalogue. Others are rejected and logged |
| AI "assuming" facts | A fact only counts if it has a **quote that really appears** in the customer's text. Otherwise it becomes a question |
| Accountability | The AI never decides. Only a named coordinator can, and the original AI draft is kept next to the corrected version |

## 2. Architecture

```mermaid
flowchart LR
  UI[Coordinator UI<br/>FastAPI / Streamlit] --> WF[QualificationService<br/>state machine]
  WF --> ING[ingest<br/>email + attachments]
  ING -->|PDF/DOCX/scan| P[GAIK parsers]
  WF --> AN{Analyzer}
  AN -->|gaik| G[SchemaGenerator + DataExtractor]
  AN -->|offline| R[RuleBasedAnalyzer]
  AN --> GR[finalize guardrails<br/>catalogue grounding<br/>evidence check<br/>required-info checklist]
  CAT[(Service catalogue)] --> GR
  WF --> CRM[(CRM adapter)]
```

```
enquiry_qualifier/
  models.py            Pydantic models: Customer, CatalogueService, Enquiry, EnquiryAnalysis, Decision, QualificationRecord
  ingest.py            Step 1: .eml + attachments -> SourceDocuments (GAIK parsers, stdlib fallback)
  catalogue.py         shortlist (retrieval), ground (id check), essential_info (required facts), question templates
  analyzers/base.py    Analyzer protocol + finalize(): the guardrails shared by every backend
  analyzers/gaik_analyzer.py   GAIK SchemaGenerator + DataExtractor backend
  analyzers/rule_based.py      Offline regex/keyword backend (tests, demo, fallback)
  workflow.py          Steps 1-6 as a state machine with business rules
  crm.py               CRMAdapter protocol + JsonFileCRM + compact CRM payload
  storage.py           Record store + CRM in Postgres (DATABASE_URL) or local files
  domains/arvotec.py   UC9 domain pack: FI/EN keywords, fact patterns, questions, catalogue eligibility rules
  analyzers/domain_rules.py  Offline analyzer driven by a domain pack
  datasets.py          DATASET=arvotec_uc9 (default) | it_sample; customer matching; UC9 seeding
  seed.py              Wires dataset + analyzer + storage; loads demo enquiries on first start
  evaluate.py          Metrics against evaluation/expected_uc9.json
  cli.py               End-to-end demo
```

### State machine

```
NEW -> ANALYSED -> AWAITING_CUSTOMER <-> READY_FOR_DECISION -> PROCEEDED_TO_QUOTATION
                                                             \-> CLOSED
```

* **Proceed** requires at least one catalogue service **and** no open essential questions. A coordinator
  can override this with an explicit `override_missing_info=True` and a reason, and the override is recorded.
* **Close** is always allowed, with a reason.
* When the coordinator changes the selected services, the essential-info checklist is recomputed. For
  example, adding the Helpdesk service adds "support hours?" as a question.

## 3. The workflow mapped to code

| # | Step | Code | Output |
|---|---|---|---|
| 1 | Select the customer, upload the email, attachment and catalogue | `svc.start(customer_id, email_path, attachments)` | `QualificationRecord` with parsed documents, customer validated against the list |
| 2 | AI summarises needs and suggests services | `svc.analyse(rec)` | `summary`, `customer_needs`, `suggestions[]` (catalogue ids, reason, evidence) |
| 3 | AI lists questions for missing info | inside `analyse()` → `finalize()` | `questions[]`, each tagged with the services that need it |
| 4 | Coordinator enters the customer's answers | `svc.record_answers(rec, {key: answer}, coordinator)` | facts tagged `source=customer_answer`, status updated |
| 5 | Coordinator corrects and decides | `svc.correct(...)`, then `svc.decide(rec, PROCEED/CLOSE, reason, coordinator)` | `final_summary`, `selected_service_ids`, `Decision` |
| 6 | Save to the CRM | automatic in `decide()` via `CRMAdapter.save_qualification` | Full record and audit trail, plus `crm_payload()` for a CRM note |

## 4. Using GAIK for this

[GAIK](https://gaik-project.github.io/gaik-toolkit/) (Generative AI Knowledge Management Toolkit,
`pip install gaik`) supplies the building blocks for steps 1–3. The rest of this design (guardrails,
workflow, CRM) wraps around it.

```bash
pip install "gaik[extract,parser]"      # extraction + PDF/DOCX parsing
pip install "gaik[llm-anthropic]"       # or gaik[llm-google]; Azure/OpenAI work with the base install
pip install "gaik[classifier]"          # optional: triage
pip install "gaik[llm-judge]"           # optional: QA of summaries
```

### Component mapping

| Workflow need | GAIK component | Where in this repo |
|---|---|---|
| Choose the model provider (Azure OpenAI, Gemini, Anthropic, CSC Aitta, OpenAI-compatible) | `gaik.software_components.llm.get_llm_config(provider, **overrides)` | `GaikAnalyzer.__init__` |
| Parse PDF attachments | `PyMuPDFParser.parse_pdf(path, page_markers=True)` (`gaik[parser]`) | `ingest.parse_file` |
| Parse Word attachments | `DocxParser.parse_docx(path, keep_structure=True)` | `ingest.parse_file` |
| Parse scanned PDFs or photos of forms | `VisionParser(config).convert_pdf(...)` / `.convert_image(...)` | swap into `parse_file` |
| Parse a catalogue kept in Excel | `SpreadsheetParser` (Excel/CSV → Markdown) | alternative to `load_catalogue` |
| Detect file type safely | `gaik.software_components.file_type.detect_file_type(path)` | before parsing uploads |
| Define the extraction fields once | `SchemaGenerator(config=...).generate_schema(user_requirements=...)` | `GaikAnalyzer._ensure_schema` |
| Extract summary, needs, facts + quotes, matched ids | `DataExtractor(config=...).extract(extraction_model=, requirements=, user_requirements=, documents=[...])` | `GaikAnalyzer.draft` |
| Get a quote for every value | `gaik[source-tracing]` extra | replaces `<key>_evidence` fields |
| Large catalogue (hundreds of services) | `Embedder` + `vector_store`/`pg_vector_store` + `retriever` (or the `RAGWorkflow` module) | replace `catalogue.shortlist` |
| Triage: spam, complaint, or quote request | `DocumentClassifier` | before `analyse()` |
| Check the summary is faithful | `LLMJudge(config=config)` | after `analyse()`, flag low scores in the UI |
| Measure extraction quality on past enquiries | `evaluators` | offline evaluation set |
| Go from use case to BPMN to a PoC scaffold | Solution Configuration Wizard (`gaik[wizard]`) | design phase |

### Core GAIK code (what `GaikAnalyzer` does)

```python
from gaik.software_components.llm import get_llm_config
from gaik.software_components.extractor import SchemaGenerator, DataExtractor

config = get_llm_config("azure")           # or "aitta" for EU/CSC-hosted, "google", "anthropic"

requirements = """
Extract from a B2B customer enquiry. Only use what the CUSTOMER wrote; leave empty if not stated.
- summary (string)
- customer_needs (list of strings)
- matched_service_ids (list of strings): ids from CANDIDATE SERVICES only
- match_reasons (list of strings)
- user_count (string), user_count_evidence (string, exact quote)
- site_count (string), site_count_evidence (string, exact quote)
...one value + evidence pair per required_info key in the catalogue
"""

generator = SchemaGenerator(config=config, temperature=None, reasoning_effort="low")
schema = generator.generate_schema(user_requirements=requirements)   # do once and save it

extractor = DataExtractor(config=config, temperature=None, reasoning_effort="low")
rows = extractor.extract(
    extraction_model=schema,
    requirements=generator.item_requirements,
    user_requirements=requirements,
    documents=[enquiry_text + "\n=== CANDIDATE SERVICES ===\n" + shortlisted_catalogue],
)
row = rows[0]    # dict -> AnalysisDraft -> finalize() guardrails
```

The flow works like this:

1. The schema is generated **once per catalogue version** and reused. GAIK recommends saving it. If
   the catalogue's `required_info` changes, regenerate it and compare with
   `generate_schema_with_usage(..., approved_requirements=...)`, which returns a `SchemaDiff`.
2. Only a **shortlist** of the catalogue goes into the prompt, which keeps it small and focused.
3. GAIK's output passes through the **same `finalize()`** as the offline analyzer, which means:
   * any id that is not in the catalogue is dropped and logged (`rejected_suggestions`)
   * any quote that is not found in the customer's text is cleared, so the value becomes a question
   * missing info is the catalogue checklist minus the facts that have evidence
4. `tests/test_gaik_adapter.py` runs the adapter against a stubbed GAIK that deliberately invents a
   service and a quote, and checks that both are caught.

> Check the signatures against your installed `gaik` version, because the toolkit is released often.
> The calls above match the extractor and parser READMEs in the GAIK repository (Dec 2026).

### Choosing a provider

* **Customer data in the EU:** use `get_llm_config("aitta")` (CSC, Finland), or Azure OpenAI in an EU
  region. Enquiries contain personal data (names, phone numbers), so record the processing basis
  under GDPR.
* Keep the config in environment variables. The code only passes the provider name.

## 5. Web API and Lovable front end

```
Lovable (React UI)  ──HTTPS/JSON──>  FastAPI (api/app.py on Render)  ──>  enquiry_qualifier package
                                                                       └─> GAIK (when ANALYZER=gaik)
```

Run the API locally:

```bash
pip install -r requirements.txt
uvicorn api.app:app --reload        # http://127.0.0.1:8000/docs
```

| Method | Path | Step |
|---|---|---|
| GET | `/health` | status, active analyzer |
| GET | `/api/customers`, `/api/catalogue` | reference data |
| PUT | `/api/catalogue` | 1: replace the catalogue (JSON/CSV) |
| POST | `/api/enquiries` (multipart) | 1–3: upload .eml or paste text, plus attachments, then analyse |
| POST | `/api/enquiries/sample` | demo enquiry |
| GET | `/api/enquiries`, `/api/enquiries/{id}` | list, open |
| POST | `/api/enquiries/{id}/analyse` | 2–3: re-run the AI |
| POST | `/api/enquiries/{id}/answers` | 4: the customer's answers |
| POST | `/api/enquiries/{id}/correction` | 5: corrected summary or services |
| POST | `/api/enquiries/{id}/decision` | 5–6: proceed or close, then save to the CRM |
| GET | `/api/customers/{id}/crm` | 6: saved CRM records |

Every enquiry response includes `can_proceed` and `proceed_blockers`, so the UI can disable
**Proceed to quotation** with the same rules the backend enforces.

**Deploy the API (Render, free plan):**
1. Sign in at render.com with GitHub and allow access to this repo.
2. Go to **New → Blueprint**, pick this repo, and Render reads `render.yaml`.
3. Leave `API_KEY` empty for a public demo, or set one. A key placed in a browser app can be seen by
   anyone who opens it, so it's only a light gate.
4. Once it's live, open `https://<service>.onrender.com/docs`.

Notes:
- The free plan sleeps after inactivity, so the first call can take about 50 seconds.
- **Storage:** set `DATABASE_URL` to a Postgres connection string (for example a free Neon database)
  and enquiries and CRM records survive restarts and redeploys. The tables `enquiry_records` and
  `crm_qualifications` are created automatically. Without `DATABASE_URL`, data is kept in files under
  `DATA_DIR`, which Render wipes on every restart. `/health` shows the active storage (`postgres` or `file`).
- The same code also runs from the `Dockerfile` on Railway, Fly.io, Azure Container Apps or CSC Rahti.

**Front end:** paste [`docs/LOVABLE_PROMPT.md`](docs/LOVABLE_PROMPT.md) into a new Lovable project and
set `API_BASE_URL` to the Render URL. CORS already allows `*.lovable.app`, `*.lovableproject.com` and
localhost. Add any other domain with `CORS_ORIGINS`.

**Switch on GAIK:** in Render, set `ANALYZER=gaik`, `LLM_PROVIDER=azure` (or `aitta`) and the
provider's key variables. Then add `gaik[extract,parser]` to `requirements.txt`.

## 6. Moving to production

* **UI:** a FastAPI backend around `QualificationService`, with a Streamlit or React front end. The
  layout: customer picker and uploads, then the AI draft with an editable summary, service checkboxes
  and a question list with answer fields, then *Proceed / Close* with a required reason. The GAIK demo
  app (Next.js + FastAPI) is a reasonable starting point.
* **CRM:** implement `CRMAdapter` for the real system (Dynamics 365, HubSpot, Salesforce, Lime). Save
  `crm_payload()` as an activity or note on the account and attach the full JSON record.
* **Persistence:** store `QualificationRecord` in Postgres (JSONB) so a record can wait in
  `AWAITING_CUSTOMER` for days.
* **Quality loop:** log every difference between the AI draft and the coordinator's correction
  (`ai_analysis` vs `final_summary` / `selected_service_ids`). This gives a ready evaluation set for
  GAIK `evaluators`, and shows which catalogue keywords or `required_info` lists need tuning.
* **Security:** treat attachments as untrusted (size limits, `detect_file_type`, no macros). Keep the
  catalogue section labelled "reference only" so the model can't confuse it with what the customer
  wrote.

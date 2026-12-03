# Lovable prompt: Enquiry Qualifier front end

Paste everything below the line into a new Lovable project. Replace `API_BASE_URL` with your Render
URL (for example `https://enquiry-qualifier-api.onrender.com`). The interactive API docs are at
`API_BASE_URL/docs`.

---

Build a professional B2B web app called **Enquiry Qualifier** for a sales coordinator. It assesses
incoming customer enquiries and decides whether to proceed to quotation. All logic lives in an
existing REST API. **Do not create a database, Supabase tables or business logic.** The front end only
calls the API below and displays the results.

## Tech and style
- React + TypeScript + Tailwind + shadcn/ui. Clean, calm business look: white cards, a slate and
  indigo palette, and clear status badges.
- Put the API base URL in a single config constant: `const API_BASE_URL = "API_BASE_URL";`
- If the constant `API_KEY` is non-empty, send it as the header `X-API-Key` on every `/api/*` call.
- Use TanStack Query for data fetching. Show loading skeletons, and show errors in toasts. API errors
  return JSON `{ "detail": "..." }`; show the `detail` text. A 409 means a business rule blocked the
  action, so show it as a warning, not a crash.
- Keep a "Coordinator name" field in the header, saved in localStorage, default "coordinator". Send it
  as `coordinator` in every write request.

## API (JSON unless noted)
- `GET /health` → `{status, analyzer, customers, catalogue_services}`
- `GET /api/customers` → `[{customer_id, name, email_domain, segment}]`
- `GET /api/catalogue` → `[{service_id, name, description, keywords[], required_info[]}]`
- `PUT /api/catalogue`: multipart with `file` (.json or .csv), returns `{services}`
- `GET /api/enquiries?customer_id=` → `[{enquiry_id, customer_id, customer_name, subject, status, created_at, decision}]`
- `POST /api/enquiries`: **multipart/form-data** with fields `customer_id` (required), `coordinator`,
  and either `email_file` (.eml) or `email_text` (plus optional `subject`, `sender`), repeated
  `attachments` files (.pdf .docx .txt), and `analyse` = "true". Returns an EnquiryView.
- `POST /api/enquiries/sample` → creates and analyses a demo enquiry. Returns an EnquiryView.
- `GET /api/enquiries/{id}` → EnquiryView
- `POST /api/enquiries/{id}/analyse` → EnquiryView (re-runs the AI)
- `POST /api/enquiries/{id}/answers` with body `{answers: {<question key>: "<answer>"}, coordinator}` → EnquiryView
- `POST /api/enquiries/{id}/correction` with body `{coordinator, summary?, service_ids?}` → EnquiryView
- `POST /api/enquiries/{id}/decision` with body `{outcome: "proceed_to_quotation" | "close_enquiry", reason, coordinator, override_missing_info}`
  → EnquiryView + `crm_location` + `crm_record`
- `GET /api/customers/{customer_id}/crm` → saved CRM records `[{enquiry_id, subject, status, summary, services[], decision, decision_reason, decided_by, open_questions[], facts{}}]`

**EnquiryView** fields used by the UI:
- `enquiry`: `{enquiry_id, customer_id, subject, sender, documents: [{name, kind, text}]}`
- `customer_name`
- `status`: one of `new | analysed | awaiting_customer | ready_for_decision | proceeded_to_quotation | closed`
- `ai_analysis` and `current_analysis`, each:
  - `summary`
  - `customer_needs[]`
  - `facts: [{key, value, evidence, source}]`
  - `suggestions: [{service_id, service_name, reason, evidence, score}]`
  - `questions: [{key, question, needed_for[], answer}]`
  - `rejected_suggestions[]`
  - `analyzer`
- `final_summary`
- `selected_service_ids[]`
- `decision`: `{outcome, reason, decided_by, decided_at, override_missing_info}` or null
- `audit: [{at, actor, action, detail}]`
- `can_proceed` (boolean), `proceed_blockers[]` (strings), `open_question_count`

## Pages

### 1. Dashboard (`/`)
- A health indicator in the header (green dot plus the analyzer name from `/health`).
- An enquiries table: subject, customer, status badge, created date and decision. Clicking a row opens it.
- Filter by customer.
- Buttons: **New enquiry** and **Try demo enquiry** (calls `POST /api/enquiries/sample`, then opens the result).

### 2. New enquiry (`/new`), which is step 1
- A customer select, filled from `/api/customers` (required).
- Tabs: **Upload .eml** (file drop) or **Paste email** (subject, sender and a body textarea).
- An attachments drop zone (multiple files: pdf, docx, txt).
- A collapsible **Service catalogue** panel that lists the current catalogue, with a "Replace catalogue"
  upload (`PUT /api/catalogue`).
- An **Analyse enquiry** button. Show progress text while it runs ("Reading documents… matching
  catalogue… checking missing information"), then go to the enquiry page.

### 3. Enquiry workspace (`/enquiries/:id`), steps 2–6
At the top: subject, customer name, a status badge, and a horizontal stepper:
Upload → AI analysis → Missing info → Review → Decision → Saved to CRM. Highlight the current step
based on `status`.

Two-column layout.

**Left column (source):** a card per document, showing the email body and each attachment's text.
These are collapsible and use a monospace font. When the user hovers a fact's evidence on the right,
highlight that exact text here.

**Right column (work):**

**a) AI summary card.** Show `current_analysis.summary` and the `customer_needs` as a bullet list. An
"Edit summary" button opens a textarea prefilled with `final_summary ?? current_analysis.summary`.
Saving calls `/correction` with `{summary}`. Show a small "AI draft" vs "Edited by coordinator" label,
and a "View original AI draft" link that opens a dialog with `ai_analysis.summary`.

**b) Suggested services card.** List the whole catalogue as checkboxes. Pre-check
`selected_service_ids`. For services the AI suggested, show the reason and a "Suggested by AI" chip.
"Save selection" calls `/correction` with `{service_ids}`. Explain under the card: "Changing services
can add questions, because each service needs certain facts before quoting." If
`rejected_suggestions` is not empty, show a small amber note: "AI suggested services not in the
catalogue; these were ignored: …".

**c) Known facts card.** A table of key, value and source badge (`enquiry` = "From email",
`customer_answer` = "Customer answer"), with an info tooltip that shows the evidence quote.

**d) Missing information card (step 3–4).** For each question where `answer` is empty, show the
question text, chips for the services that need it (`needed_for`, where "*" means "All quotes"), and
an input. Show answered questions greyed out with a ✓ and the answer. Add a **Copy questions as
email** button that copies a polite email listing the open questions, ready to send to the customer.
**Save answers** sends only the non-empty inputs to `/answers`.

**e) Decision card (step 5).**
- A required "Reason" textarea (3–500 characters).
- A primary **Proceed to quotation** button, disabled unless `can_proceed`. When it's disabled, list
  `proceed_blockers` under it.
- Next to it, an "Override missing information" checkbox. When ticked, the Proceed button turns amber
  and is enabled, and the confirm dialog warns that open questions will be recorded as an override.
- A secondary **Close enquiry** button, always enabled.
- Both buttons open a confirm dialog, then call `/decision`.
- After a decision, replace the card with a green (proceeded) or grey (closed) result panel showing
  the outcome, reason, who decided and when, and "Saved to CRM ✓".

**f) Audit trail.** A collapsible timeline of `audit[]` entries: time, actor, action and detail.

### 4. Customer CRM view (`/customers/:id`)
Show the customer details and their saved CRM records from `/api/customers/{id}/crm`, as cards with
the summary, services, decision, reason and decided-by.

## UX rules
- Never show raw JSON to the user.
- Times are shown in local time.
- After every write, refresh the enquiry from the response (each endpoint returns the updated EnquiryView).
- The layout is responsive: on narrow screens the two columns stack.

# CarePlus Booking Assistant — Architecture Upgrades

This document summarizes three production-grade engineering upgrades added to `careplus-booking-assistant` covering **AI Safety**, **Observability**, and **Reliability**. All existing dark minimalistic Streamlit UI styles (`#090D16` background, `#111827` cards, Plus Jakarta Sans font) and `st.secrets` Google OAuth configuration were preserved.

---

## 1. Human-in-the-Loop (HITL) Booking Confirmation

### What Changed
- **`agent.py`**
  - Replaced `book_appointment_pipeline` in the LLM `TOOLS` schema with `prepare_booking_confirmation`.
  - Added `_validate_booking_details()` to strictly check all 5 fields (`customer_name`, `email`, `service`, `date_str`, `time_str`), email format, `YYYY-MM-DD` date, and `HH:MM` 24-hour time.
  - Updated `chat_with_assistant()` to return a structured dictionary (`reply`, `pending_booking`, `metadata`) and stage bookings instead of executing them.
  - Added `execute_confirmed_booking()` so the real Google Workspace booking pipeline runs only after explicit user approval.
  - Updated `system_prompt` so the assistant never claims an appointment is booked before confirmation.
- **`app.py`**
  - Added `st.session_state.pending_booking` tracking (and cleared it on conversation reset or new user queries).
  - Rendered a dark `.confirm-card` confirmation UI (with `html.escape()` to prevent HTML injection) showing extracted Patient, Email, Service, Date, and Time.
  - Added **Confirm Booking** (primary action calling `execute_confirmed_booking()`) and **Cancel / Edit** buttons.
- **`google_services.py`**
  - `book_appointment_pipeline()` re-validates slot availability right before creating the Google Calendar event to avoid race conditions between preview and confirmation.

### Why It Matters
Letting an LLM directly execute irreversible external side effects (creating calendar invites, writing to Sheets, sending real emails) on a single ambiguous message is a major AI safety risk. A minor misheard date, wrong email, or hallucinated tool call results in spam emails or incorrect appointments. Enforcing HITL **in code**—by removing the booking execution tool from the LLM's toolset—guarantees human approval before any side effect occurs.

### How It Works
1. The user provides their booking details (name, email, service, date, time) across one or more messages.
2. The agent checks real-time availability with `get_available_slots()` and then calls `prepare_booking_confirmation()`.
3. `_validate_booking_details()` verifies required fields and formats. If invalid, the error goes back to the LLM to ask for clarification. If valid, `chat_with_assistant()` stops immediately and returns `pending_booking` to the UI.
4. `app.py` renders the confirmation card with **Confirm Booking** and **Cancel / Edit**.
5. Only when the user clicks **Confirm Booking** does `app.py` call `execute_confirmed_booking()`, which re-checks slot availability and executes Calendar → Sheets → Gmail.

---

## 2. RAG & Tool-Calling Transparency Expander

### What Changed
- **`rag_engine.py`**
  - Updated `search_clinic_knowledge_base()` to return a structured dict: `{"text": ..., "chunks": [...], "status": "Success" | "Failed"}` instead of a plain joined string.
- **`agent.py`**
  - Added a `metadata` dict to every response from `chat_with_assistant()` and `execute_confirmed_booking()` containing:
    - `rag_used`: boolean indicating whether ChromaDB RAG was triggered.
    - `workspace_tools_used`: list of Google Workspace tools invoked.
    - `tools_used`: list of internal tool names triggered.
    - `retrieved_chunks`: exact document chunks pulled from ChromaDB.
    - `execution_status`: per-step status dictionary (e.g., `ChromaDB RAG`, `Calendar (Availability)`, `Booking Confirmation`, `Calendar`, `Sheets`, `Gmail`, `LLM`).
- **`google_services.py`**
  - `book_appointment_pipeline()` tracks and returns an `execution_status` dict for `Calendar`, `Sheets`, and `Gmail`.
- **`app.py`**
  - Added `render_reasoning_expander()` and `_status_icon()` to render a collapsible `st.expander("View AI Reasoning & Sources")` beneath every assistant message.
  - Stored `metadata` alongside each assistant message in `st.session_state.messages` so history remains inspectable across reruns.
  - Switched `process_query()` to build dictionary-format chat history from all messages, fixing a subtle pairing bug when button actions inject assistant messages.

### Why It Matters
Production AI assistants should never operate as black boxes. Surfacing which tools fired, which exact RAG chunks grounded the answer, and which downstream APIs succeeded or failed gives developers rapid debugging visibility (separating retrieval errors from LLM reasoning errors) and builds end-user trust.

### How It Works
1. During each turn, `agent.py` records every tool call and merges retrieved ChromaDB chunks and status strings into `metadata`.
2. When a booking runs, `google_services.py` updates each step (`Calendar`, `Sheets`, `Gmail`) as `Success`, `Failed`, or `Not Run` and returns it to `execute_confirmed_booking()`.
3. `app.py` stores `metadata` inside `st.session_state.messages` and renders it inside `View AI Reasoning & Sources` with clean status icons (`✅`, `❌`, `⏳`, `⚪`).

---

## 3. Graceful Error Handling & Structured Logging

### What Changed
- **`google_services.py`**
  - Cleaned up a duplicate pasted definition at the top of `init_google_services()` while strictly preserving `st.secrets.get("GOOGLE_TOKEN_JSON")` and the local OAuth fallback.
  - Added lazy, cached initialization (`get_google_services()`) so missing/expired secrets never crash the app with a traceback on module import.
  - Added structured `logging` (`INFO`, `WARNING`, `ERROR` with timestamps) across authentication, availability checks, Calendar, Sheets, and Gmail calls.
  - Updated `get_available_slots()` to return a structured dict (`status`, `slots`, `message`) wrapped in targeted `try/except (HttpError, Exception)` blocks.
  - Wrapped Calendar, Sheets, and Gmail calls inside `book_appointment_pipeline()` independently so a non-critical failure (e.g., Sheets or Gmail) degrades gracefully into `partial_success` instead of crashing the whole booking.
- **`rag_engine.py`**
  - Added structured `logging` and wrapped `collection.query()` in `try/except Exception` with a safe fallback message.
- **`agent.py`**
  - Replaced `print()` debugging with structured `logging`.
  - Wrapped `client.chat.completions.create()` in targeted `try/except` blocks handling `RateLimitError`, `APIConnectionError`, `APIStatusError`, `APIError`, and unexpected exceptions, returning clear user-friendly fallback messages.
  - Handled malformed JSON tool arguments (`json.JSONDecodeError`) safely.
- **`app.py`**
  - Added structured `logging` and defensive `try/except Exception` wrappers around `chat_with_assistant()` and `execute_confirmed_booking()` so users never see raw Python tracebacks.

### Why It Matters
In real deployments, external APIs (OpenRouter, Google Calendar, Sheets, Gmail) hit rate limits, expired tokens, and transient outages. Raw tracebacks break UX and can leak internal details, while `print()` statements lack timestamps, severity levels, and stack traces needed for root-cause analysis.

### How It Works
1. Every module emits timestamped logs (`%(asctime)s | %(levelname)s | %(name)s | %(message)s`) for operational events (`INFO`), recoverable validation/rate-limit issues (`WARNING`), and exceptions with stack traces (`ERROR`, `exc_info=True`).
2. External calls sit inside targeted `try/except` blocks that catch API errors, log full technical context internally, and return plain-English fallback messages with accurate status flags to the UI.
3. In the booking pipeline, Google Calendar is treated as the critical step (abort if it fails). Sheets and Gmail are non-blocking: if either fails, the user still receives their Calendar link and a clear partial-status notice.

---

## Interview Q&A

**Q1: Why enforce Human-in-the-Loop in code instead of just instructing the LLM in the system prompt to "ask before booking"?**  
> Prompt instructions are probabilistic—under edge cases, ambiguous wording, or prompt injection, an LLM can still call a booking tool prematurely. Removing `book_appointment_pipeline` from the LLM's `TOOLS` list and exposing only a staging tool (`prepare_booking_confirmation`) makes premature execution architecturally impossible. Re-checking slot availability when the user clicks **Confirm Booking** also guards against race conditions if someone else books that slot while the user is reviewing the card.

**Q2: How does exposing retrieved RAG chunks and tool metadata help in a production AI system?**  
> It solves two problems at once: **observability** and **trust**. When an assistant gives a wrong answer about pricing or policies, inspecting the exact retrieved chunks immediately tells you whether the failure was a *retrieval problem* (ChromaDB returned irrelevant chunks) or a *generation problem* (the right chunks were retrieved, but the LLM misread them). For booking actions, showing per-API status (`Calendar`, `Sheets`, `Gmail`) surfaces partial failures instantly instead of silently hiding them.

**Q3: How do you handle partial failures in a multi-API booking pipeline (e.g., Calendar succeeds, Sheets or Gmail fails)?**  
> By separating critical and non-critical steps. Creating the Google Calendar event is the source of truth for the slot—if it fails, the pipeline stops and reports an error without logging or emailing a non-existent booking. Once the Calendar event succeeds, Sheets logging and Gmail confirmation run in independent `try/except` blocks. If either fails, the error is logged with full context for retry/alerting, the pipeline returns `partial_success` with the exact per-service status map, and the user still gets their confirmed appointment and Calendar link.

---

## Upgrade 1: FastAPI & Pydantic Backend Decoupling

### What Changed
- **`schemas.py`** (new)
  - Defined Pydantic v2 request/response contracts: `ChatRequest`, `ChatResponse`, `BookingConfirmRequest`, `BookingConfirmResponse`, `SlotsResponse`, and `HealthResponse`.
  - Added strict field validation (stripping whitespace, rejecting blank messages/names/services, validating email format, `YYYY-MM-DD` date, and 24-hour `HH:MM` time) without requiring extra external email-validator packages.
  - Included optional backward-compatible metadata fields (`execution_status` on `ChatResponse`, `calendar_link` on `BookingConfirmResponse`) so the UI keeps full observability and clickable Calendar links in API mode.
- **`api.py`** (new)
  - Initialized a FastAPI application titled `"CarePlus Clinic AI API"` (`version="1.0.0"`) with configurable `CORSMiddleware` (`CORS_ORIGINS` env var, defaulting to `["*"]`) and structured logging.
  - Exposed four REST endpoints using synchronous `def` handlers (automatically dispatched to FastAPI's threadpool for blocking I/O):
    - `GET /health`: Non-blocking health check reporting ChromaDB document count, LLM configuration status, and Google Workspace readiness without triggering OAuth flows.
    - `POST /api/chat`: Invokes `chat_with_assistant()` and returns a validated `ChatResponse`.
    - `GET /api/slots?date=YYYY-MM-DD`: Validates the date format (`400` on invalid input), calls `get_available_slots()`, and returns `SlotsResponse`.
    - `POST /api/bookings/confirm`: Calls `book_appointment_pipeline()`, returning `200` on `success`/`partial_success`, `400` on unavailable slot/client errors, and `500` on upstream failures with structured `BookingConfirmResponse` payloads.
- **`app.py`** (updated — dual-mode support)
  - Added `API_BASE_URL` detection via `_get_api_base_url()`.
  - When `API_BASE_URL` is set, chat turns (`_call_chat_backend`) and booking confirmations (`_confirm_booking_backend`) call the FastAPI REST endpoints via `requests.post(...)`, converting session history into `(user, assistant)` tuples via `_build_tuple_history()` without dropping standalone assistant messages.
  - When `API_BASE_URL` is unset, `app.py` lazily imports `agent.py` and runs the exact existing direct Python calls. All dark UI CSS, hero layout, confirmation card markup, and reasoning expander behavior remain unchanged.
- **`requirements.txt`** (updated)
  - Added `fastapi>=0.115.0`, `uvicorn>=0.30.0`, `pydantic>=2.0.0`, and `requests>=2.31.0`.

### Why Decoupling Matters in Production
- **Multi-Client Reusability:** Wrapping AI orchestration in a REST API lets the same backend serve Streamlit, a React/Next.js web app, mobile clients, WhatsApp bots, or voice receptionists without duplicating LLM or booking logic.
- **Independent Scaling & Resource Isolation:** Streamlit only renders lightweight UI state, while FastAPI hosts heavier dependencies (ChromaDB, `sentence-transformers`, Google API clients, OpenRouter calls). Each layer can scale, restart, and deploy independently.
- **Typed Contracts & Self-Documenting API:** Pydantic enforces schema correctness at the HTTP boundary and powers FastAPI's automatic OpenAPI/Swagger docs (`/docs`) and ReDoc (`/redoc`).
- **Clear HTTP Semantics & Testability:** Distinguishing `400` (client/slot conflicts), `422` (schema validation errors), and `500` (upstream/internal errors) simplifies monitoring, alerting, retry policies, and automated API testing via `TestClient`.

### How Dual-Mode Keeps Free Cloud Hosting Working
- **Streamlit Community Cloud (No Extra Server Required):** Leave `API_BASE_URL` unset. `app.py` falls back seamlessly to direct Python calls into `agent.py` and `google_services.py`, keeping free single-service hosting working with zero infrastructure changes.
- **Decoupled Local or Cloud API Mode:** Start the backend with `uvicorn api:app --reload` (or deploy it to Render/Railway/Fly.io/Cloud Run) and set `API_BASE_URL=http://localhost:8000` (or the hosted API URL). Because `agent.py` is imported lazily only in direct mode, a frontend-only host doesn't even require `OPENROUTER_API_KEY` or Google OAuth secrets.

### Interview Q&A (FastAPI, Pydantic & REST API Design)

**Q1: Why did you declare the FastAPI endpoints with `def` instead of `async def`?**  
> In FastAPI, `async def` endpoints run directly on the main asyncio event loop. Because `chat_with_assistant()`, ChromaDB queries, and Google API Python client calls are synchronous and blocking, putting them inside `async def` would stall the entire event loop and degrade concurrency. Declaring handlers with standard `def` tells FastAPI to execute each request safely in its external worker threadpool, keeping `/health` and concurrent requests responsive.

**Q2: What role does Pydantic v2 play at the API boundary, and why validate inputs there if `agent.py` already validates bookings?**  
> Pydantic enforces **defense-in-depth** and a strict **API contract** before business logic ever executes. Requests with blank messages, malformed emails, invalid `YYYY-MM-DD` dates, or bad `HH:MM` times fail fast with structured `422 Unprocessable Entity` errors instead of consuming LLM tokens or Google Calendar quota. On the outbound side, `response_model` guarantees consistent JSON shapes, prevents accidental leakage of internal fields, and automatically generates accurate OpenAPI specifications.

**Q3: How should you design HTTP status codes and payloads for a side-effecting AI booking endpoint like `POST /api/bookings/confirm`?**  
> Match status codes to root causes so clients and monitors can react properly: `200 OK` when the critical action (Calendar event) succeeds—even on `partial_success` where Sheets or Gmail degrade, with the exact per-service status map in `execution_status`; `400 Bad Request` for recoverable domain conflicts like a race-condition slot conflict discovered during re-verification; `422 Unprocessable Entity` for schema validation failures; and `500 Internal Server Error` for unexpected/upstream Calendar failures. Also configure `CORSMiddleware` explicitly per environment (`allow_credentials=False` when origins are `["*"]`) rather than blindly allowing credentials with wildcard origins.

---

## Upgrade 2: Full Appointment Lifecycle (CRUD & State Sync)

### What Changed
- **`google_services.py`**
  - Updated `create_calendar_event()` to return `(event_id, cal_link)` instead of only the HTML link.
  - Updated `save_to_google_sheets()` to append an 8-column schema (`A:H`) storing the Google Calendar `event_id` in Column H (`A=Timestamp, B=Customer Name, C=Email, D=Service, E=Date, F=Time, G=Status, H=Event ID`), with `event_id: str = ""` as a backward-compatible default.
  - Updated `book_appointment_pipeline()` to persist `event_id` in Google Sheets and return it in the pipeline result dict.
  - Added `lookup_appointments_by_email(email)` to scan `A:H` in Google Sheets, match emails case-insensitively where `Status` is `Confirmed` or `Rescheduled`, and return each record with its exact 1-based `row_index`, `event_id`, `customer_name`, `email`, `service`, `date`, `time`, and `status`.
  - Added `send_cancellation_email()` and `send_reschedule_email()` Gmail helpers using the same `MIMEText` + base64 URL-safe encoding pattern as `send_confirmation_email()`.
  - Added `cancel_appointment_pipeline(email, event_id, row_index, ...)`: deletes the Google Calendar event via `event_id` (treating HTTP `410 Gone` as already deleted for idempotency), updates cell `G{row_index}` to `Cancelled`, sends a cancellation email via Gmail, and returns structured `execution_status`.
  - Added `reschedule_appointment_pipeline(email, event_id, row_index, new_date, new_time, ...)`: re-verifies slot availability on Google Calendar before modifying anything, patches the event start/end time, updates `E{row_index}:G{row_index}` (`Date`, `Time`, `Status -> Rescheduled`), sends a reschedule email via Gmail, and returns structured `execution_status` and `calendar_link`.
- **`agent.py`**
  - Added 3 new LLM tools: `lookup_appointment` (read-only, executes immediately when the user provides their email), `prepare_cancellation` (stages `pending_action` with `action_type: "cancel"`), and `prepare_reschedule` (verifies new slot availability and stages `pending_action` with `action_type: "reschedule"`).
  - Kept `prepare_booking_confirmation` working with both `pending_action` (`action_type: "book"`) and backward-compatible `pending_booking`.
  - Added `_validate_cancellation_details()`, `_validate_reschedule_details()`, `_validate_email()`, and `_validate_row_index()` to block malformed inputs, missing legacy `event_id`s, header rows (`row_index < 2`), and no-op reschedules before staging.
  - Updated `system_prompt` and increased the tool loop cap from 4 to 6 iterations so multi-step lookup -> availability -> stage flows complete cleanly.
  - Added `execute_confirmed_cancellation()` and `execute_confirmed_reschedule()` alongside `execute_confirmed_booking()` for direct Streamlit Cloud mode.
- **`schemas.py` & `api.py`**
  - Added `pending_action` and `workspace_tools_used` to `ChatResponse` while retaining `pending_booking`.
  - Added `BookingCancelRequest`, `BookingCancelResponse`, `BookingRescheduleRequest`, and `BookingRescheduleResponse` with Pydantic v2 validation (`event_id`, `email`, `row_index >= 2`, `YYYY-MM-DD`, `HH:MM`).
  - Added `POST /api/bookings/cancel` and `POST /api/bookings/reschedule` endpoints returning `200` on `success`/`partial_success`, `400` on recoverable domain/client conflicts (`Slot Unavailable`, `Missing Event ID`, `Invalid`), `422` on schema errors, and `500` on upstream errors.
- **`app.py`**
  - Extended the dark HITL confirmation card with subtle accent variants (`.confirm-card` cyan for booking, `.cancel-card` rose for cancellation, `.reschedule-card` amber for reschedule) while keeping the `#090D16` / `#111827` theme intact and escaping all values via `html.escape()`.
  - Added `st.session_state.pending_action` and generalized the dual-mode backend dispatcher into `_execute_pending_action_backend()`, ensuring FastAPI mode (`API_BASE_URL` set) and direct Cloud mode behave identically for **Confirm Booking**, **Confirm Cancellation**, and **Confirm Reschedule** (with **Cancel / Edit** or **Cancel / Abort** buttons).

### How Calendar, Sheets, and Gmail Stay in Sync (`event_id` & `row_index`)
1. **Cross-System Foreign Key (`event_id`):** When `create_calendar_event()` inserts a booking into Google Calendar, Google returns a globally unique `event_id`. Storing that `event_id` in Google Sheets Column `H` creates a deterministic link between the ledger row and the Calendar event—avoiding fragile fuzzy matching by date/time/title.
2. **Direct Row Addressing (`row_index`):** `lookup_appointments_by_email()` enumerates Google Sheets rows with `start=1` (matching Sheets' 1-based A1 notation). When cancelling or rescheduling, the pipeline performs targeted O(1) range writes: `G{row_index}` (`Cancelled`) or `E{row_index}:G{row_index}` (`[new_date, new_time, "Rescheduled"]`), preserving the original timestamp, customer name, email, service, and `event_id`.
3. **Source-of-Truth Execution Ordering:** Google Calendar is mutated **first**. If Calendar deletion or patching fails, the pipeline aborts immediately so Sheets and Gmail stay `Not Run` rather than drifting out of sync. Once Calendar succeeds, Sheets and Gmail execute in independent `try/except` blocks—returning `partial_success` with the exact per-service `execution_status` map if either follow-up fails. For deletes, an HTTP `410 Gone` response (already deleted externally) is treated as `Success (Already Deleted)` so Sheets and Gmail can still reconcile cleanly.

### Why Re-Checking Slot Availability Prevents Race Conditions
In a Human-in-the-Loop workflow, there is an inherent time gap (**Time-of-Check to Time-of-Use / TOCTOU**) between when the AI shows an available slot on the confirmation card and when the user actually clicks **Confirm Reschedule**.
- **Phase 1 — Early UX Check (`prepare_reschedule`):** Immediately verifies the requested new slot via `get_available_slots(new_date)` before rendering the confirmation card, preventing the user from reviewing an already-booked time.
- **Phase 2 — Just-in-Time Guard (`reschedule_appointment_pipeline`):** Re-queries Google Calendar `freebusy` right before calling `events().patch()`. If another patient booked that slot during the review window, the pipeline aborts with `Failed (Slot Unavailable)` and leaves the user's original appointment untouched on both Calendar and Sheets.

### Server-Side ID Resolution to Prevent LLM Hallucination
- **Bug Fixed:** In multi-turn conversations, the LLM could hallucinate fake `event_id` and `row_index` values when calling `prepare_cancellation` or `prepare_reschedule` instead of copying the exact identifiers returned by `lookup_appointment`.
- **Fix Applied (`agent.py`):**
  - Removed `event_id` and `row_index` from the `prepare_cancellation` and `prepare_reschedule` LLM tool parameter schemas and `required` lists (and updated `system_prompt` rule 4 accordingly).
  - Added `_normalize_date_str()`, `_normalize_time_str()`, and `_resolve_appointment_from_sheets()` to call `lookup_appointments_by_email(email)` inside both handlers, matching appointments by normalized date (`YYYY-MM-DD`) and 24-hour time (`HH:MM`, handling formats like `10:00` vs `10:00 AM` or `14:00` vs `2:00 PM`).
  - Populated `pending_action` with the verified `event_id`, `row_index`, `service`, and `customer_name` retrieved directly from Google Sheets.
- **Why It Matters:** Opaque backend foreign keys (`event_id`, `row_index`) should never be trusted from LLM tool arguments. Resolving them server-side eliminates ID hallucination and guarantees mutations target the exact Google Sheets row and Calendar event.

### Interview Q&A (Lifecycle CRUD, Sync & Concurrency)

**Q1: Google Calendar, Google Sheets, and Gmail don't share ACID transactions. How do you keep them synchronized and handle partial failures?**  
> By designating Google Calendar as the **source of truth** and linking records with two explicit identifiers: the Calendar `event_id` (stored in Sheets Column H) and the 1-based Sheets `row_index`. Every mutation modifies Calendar first; if it fails, downstream writes are aborted so no ghost state is recorded. Once Calendar succeeds, Sheets (`G{row_index}` or `E{row_index}:G{row_index}`) and Gmail run inside independent `try/except` blocks, surfacing exact per-service status via `execution_status` and `partial_success` rather than hiding failures. Handling HTTP `410 Gone` during Calendar deletion makes retries idempotent when an event was already removed manually.

**Q2: What race condition exists in HITL appointment rescheduling, and how does your implementation mitigate it?**  
> It's a classic **Time-of-Check to Time-of-Use (TOCTOU)** race condition: a slot can be free when `prepare_reschedule` stages the confirmation card, yet get claimed by another user before the confirmation button is clicked. Performing a two-phase check—once in `prepare_reschedule` for fast user feedback, and again inside `reschedule_appointment_pipeline` right before `events().patch()`—ensures we never silently overwrite or double-book a slot. If the slot is gone on confirmation, the API returns HTTP `400` with `Failed (Slot Unavailable)` and the original booking stays intact. *(At higher scale, this would be paired with a relational DB row lock or Redis distributed lease on `(clinic_id, slot_start)` for strict atomicity.)*

**Q3: Why do `lookup_appointment`, `prepare_cancellation`, and `prepare_reschedule` have different HITL boundaries?**  
> Safety guardrails should match **blast radius**. `lookup_appointment` is a read-only operation, so executing it immediately upon receiving an email gives frictionless UX. Cancelling or rescheduling mutates external calendar state, updates the clinic ledger, and sends real emails to patients—so the destructive/mutating pipelines (`cancel_appointment_pipeline` and `reschedule_appointment_pipeline`) are **never** exposed in the LLM's `TOOLS` schema. The agent can only call staging tools (`prepare_cancellation` / `prepare_reschedule`) using validated `event_id` and `row_index` values copied from `lookup_appointment`, guaranteeing explicit human approval before any side effect fires.


---

## Upgrade 3: Hybrid Search (ChromaDB + BM25) & RAG Evaluation

### What Changed
- **`requirements.txt`**
  - Added `rank-bm25>=0.2.2`.
- **`rag_engine.py`**
  - Preserved `chroma_client`, `embedding_fn` (`all-MiniLM-L6-v2`), `collection` (`clinic_knowledge_base`), and `CLINIC_DOCS`.
  - Added `_tokenize()` with lowercase regex extraction, comma stripping inside numbers (`"Rs. 2,500"` -> `"2500"`), light safe singularization (`"timings"` -> `"timing"`, `"sundays"` -> `"sunday"`, preserving `"rs"`, `"careplus"`, `"diagnosis"`), and stopword filtering with a non-empty fallback.
  - Built an in-memory `BM25Plus` index (`_load_corpus_and_build_bm25()`) over the synced ChromaDB corpus (with safe empty-corpus handling).
  - Implemented `_bm25_search()` with **zero-match baseline subtraction** because `rank_bm25.BM25Plus.get_scores()` adds a constant `delta * idf` even when `tf == 0`; excluding documents with `net_score <= 1e-9` prevents non-matching docs from polluting BM25 or RRF rankings.
  - Implemented `reciprocal_rank_fusion()` (`score(d) = sum(1 / (k + rank_i(d)))`, default `k=60`) combining dense ChromaDB and sparse BM25 rankings into a single fused top-k list.
  - Extended `search_clinic_knowledge_base(query, mode="hybrid", top_k=3, rrf_k=60)` to support `"hybrid"`, `"vector"`, and `"bm25"` modes (defaulting to `"hybrid"`) and return lightweight retrieval metadata (`retrieval_mode`, `rrf_k`, `results` with `rrf_score`, `vector_rank`, and `bm25_rank`) alongside `text`, `chunks`, and `status`.
- **`agent.py`, `schemas.py`, `api.py`, `app.py`** (backward-compatible observability wiring)
  - Kept the LLM tool schema for `search_clinic_knowledge_base(query)` and all FastAPI endpoint paths/contracts unchanged.
  - Recorded `retrieval_mode` and `retrieval_results` inside `agent.py` metadata and labeled hybrid calls as `"Hybrid RAG (ChromaDB + BM25)"`.
  - Added optional `retrieval_mode` and `retrieval_results` fields to `ChatResponse` in `schemas.py` and forwarded them in `POST /api/chat` (`api.py`).
  - Updated Streamlit's **View AI Reasoning & Sources** expander (`app.py`) to display `Triggered — Hybrid Search (ChromaDB + BM25 RRF)` plus per-chunk RRF score and Vector/BM25 ranks in both direct and FastAPI modes.
- **`eval_rag.py` & `RAG_BENCHMARK.md`** (new)
  - Created a standalone CLI benchmark evaluating **15 realistic CarePlus Clinic queries** (5 Exact Pricing & Service, 5 Semantic / Symptom, 5 Policy & Timing) across `vector`, `bm25`, and `hybrid` modes.
  - Reports **Hit Rate @ 1**, **Hit Rate @ 3**, **MRR**, **Average Latency (ms)**, category breakdowns, and per-query ranks, saving the Markdown report to `RAG_BENCHMARK.md`.

### Why Dense-Only Search Fails on Exact Terms
Bi-encoder embedding models like `all-MiniLM-L6-v2` compress an entire sentence into a single fixed-length vector representing *broad semantic meaning*. While great for paraphrases (*"I have a skin rash"* -> *"Skin & Dermatology Consultation"*), dense embeddings often blur or underweight **high-precision lexical tokens**:
- **Prices & numeric codes:** `"Rs. 2,500"` vs `"Rs. 3,500"` or phone numbers like `"+92-300-1234567"` sit close together in embedding space because they share the same semantic type (currency / contact number).
- **Proper nouns & local brand names:** `"SadaPay"`, `"JazzCash"`, `"Gulgasht Colony"`, or `"Multan"` may be rare or out-of-vocabulary subwords in a general-purpose English encoder.
- **Short keyword queries:** A terse lookup like `"Rs. 2,500"` gives a dense encoder very little contextual signal to anchor on.

Sparse keyword search (BM25) excels at exact term overlap and rare-token weighting, making dense + sparse retrieval strongly complementary.

### How BM25 + Reciprocal Rank Fusion (RRF) Works
1. **Sparse Scoring (`BM25Plus`):**
   - BM25 scores a document based on **Term Frequency (TF)** with saturation (repeating a word 10 times doesn't make it 10× more relevant), **Inverse Document Frequency (IDF)** (rare words like `"sadapay"` carry more weight than `"clinic"`), and **document length normalization**.
   - On a small knowledge base (`N = 6` chunks), standard `BM25Okapi` can produce zero or negative IDF for terms that appear in half or more of the chunks. `BM25Plus` uses `IDF = ln((N + 1) / df)`, which stays strictly positive.
   - To avoid ranking unrelated chunks, the zero-match baseline (`sum(idf * delta)`) is subtracted from raw scores and only chunks with positive net lexical score are kept.
2. **Dense Scoring (ChromaDB + `all-MiniLM-L6-v2`):**
   - Retrieves semantically nearest chunks using vector distance.
3. **Reciprocal Rank Fusion (RRF):**
   - Raw cosine distances and unbounded BM25 scores live on incompatible scales. RRF ignores raw magnitudes and combines only **1-based ranks**:
     $$\text{RRF}(d) = \sum_{r \in \{\text{vector}, \text{bm25}\}} \frac{1}{k + \text{rank}_r(d)}$$
   - With default smoothing constant `k = 60`, a chunk ranked `#1` by **both** retrievers scores `1/61 + 1/61 = 0.0328`, while a chunk ranked `#1` by only one scores `0.0164`. Chunks supported by both semantic and exact signals rise naturally to the top without brittle score normalization or tuned linear weights.

### What Hit Rate @ 3 and MRR Measure
- **Hit Rate @ K (`Hit@3`):** The percentage of test queries for which at least one relevant chunk appears anywhere in the top `K` retrieved results (`0%` to `100%`). It answers: *"Did the retriever give the LLM the right context at all?"*
- **MRR (Mean Reciprocal Rank):** The average of `1 / rank` for the **first** relevant chunk across all `Q` queries (`0` if missed):
  $$\text{MRR} = \frac{1}{Q} \sum_{i=1}^{Q} \frac{1}{\text{rank}_i}$$
  It answers: *"How close to position #1 did the right chunk land?"* A `#1` hit scores `1.0`, `#2` scores `0.5`, `#3` scores `0.333`, and a miss scores `0.0`.

#### Actual Benchmark Results (`eval_rag.py`, 15 Queries, Top-K=3, RRF k=60)

| Mode | Hit Rate @ 1 (%) | Hit Rate @ 3 (%) | MRR | Avg Latency (ms) |
| :--- | :---: | :---: | :---: | :---: |
| Vector (ChromaDB) | 80.0% (12/15) | 100.0% (15/15) | 0.9000 | 23.19 |
| BM25 (Keyword) | 80.0% (12/15) | 86.7% (13/15) | 0.8333 | 0.19 |
| **Hybrid (Vector + BM25 + RRF)** | **93.3% (14/15)** | 93.3% (14/15) | **0.9333** | 23.67 |

> **Key Takeaway:** Hybrid Search improved **Hit Rate @ 1** from `80.0%` to **`93.3%`** (+13.3 pts) and **MRR** from `0.9000` to **`0.9333`** with less than **`0.5 ms`** of extra latency (`23.19 ms` -> `23.67 ms`). The single `Hit@3` miss (Query #15: *"How early should I reach the clinic before my appointment?"*) illustrates a classic **unweighted RRF trade-off**: the target chunk uses `"arrive 10 minutes prior"` rather than `"clinic"`/`"appointment"`, so three other chunks scored weak lexical hits on those generic words and outranked a lone `#1` vector hit. In larger corpora, this is addressed with weighted RRF (favoring dense slightly), stricter stopword/IDF filtering, or a cross-encoder reranker.

### Interview Q&A (Hybrid RAG & Retrieval Evaluation)

**Q1: Why combine dense vector search with BM25 instead of just using a better embedding model?**  
> Even frontier embedding models compress text into fixed-dimension vectors, which inherently trades away exact lexical fidelity on numbers (`"Rs. 2,500"` vs `"Rs. 3,500"`), phone numbers, SKUs, error codes, and local proper nouns (`"SadaPay"`, `"JazzCash"`). BM25 runs in ~0.2 ms locally with zero GPU/API cost and gives exact term matching with IDF weighting. Pairing both captures both *paraphrased intent* and *exact keywords*, consistently lifting top-1 ranking accuracy.

**Q2: Why use Reciprocal Rank Fusion (RRF) instead of a weighted linear sum like `0.5 * cosine + 0.5 * bm25`?**  
> Cosine similarity is bounded (typically `[0, 1]`), while BM25 scores are unbounded and vary drastically with query length, term frequency, and corpus size. Directly adding them requires brittle min-max normalization or constant weight retuning whenever the knowledge base changes. RRF operates purely on **ordinal ranks** with a smoothing constant (`k = 60`), making it scale-invariant, parameter-light, and robust out of the box—though at larger scale, unweighted RRF can let multiple weak lexical matches outweigh a strong single-channel `#1` hit, which is why a cross-encoder reranker or weighted RRF is a common next stage.

**Q3: Why track both Hit Rate @ 3 and MRR, and how does this fit into full RAG evaluation?**  
> `Hit Rate @ 3` measures **recall** within the LLM's context window (did the right answer make it into the prompt?), while `MRR` measures **ranking precision** (did it land at `#1`, where LLMs pay the strongest attention and waste fewer tokens?). Together they isolate *retrieval quality* cleanly and deterministically without burning LLM tokens or dealing with noisy LLM-as-a-judge variance. In production, retrieval evals run fast on every chunking/embedding/ranking change in CI, complemented by end-to-end generation checks (faithfulness/groundedness and answer correctness) to catch cases where the right chunk was retrieved but misread by the LLM.

---

## Upgrade 4: Response Latency Optimization (Groq Primary + OpenRouter Fallback & Singleton Caching)

### What Changed
- **`config.py` & `.env.example`**
  - Added `get_secret()` helper to read values from environment variables first, then safely fall back to `st.secrets` (preventing errors when running FastAPI or CLI scripts without Streamlit secrets).
  - Added `GROQ_API_KEY` and `GROQ_MODEL` (defaulting to `llama-3.3-70b-versatile`) alongside existing OpenRouter configuration, updating startup validation to accept either key.
  - Added `.env.example` documenting Groq, OpenRouter, Google Workspace, and optional FastAPI environment variables.
- **`agent.py`**
  - Configured Groq's OpenAI-compatible endpoint (`https://api.groq.com/openai/v1`) with `llama-3.3-70b-versatile` as the primary LLM singleton client (`timeout=20.0`, `max_retries=0` when OpenRouter fallback is available so rate-limit/API errors fail over immediately without exponential backoff delay).
  - Kept the existing OpenRouter client (`https://openrouter.ai/api/v1`) as an automatic fallback via `_call_llm_with_fallback()`, sticking to OpenRouter for the remainder of the turn once triggered.
  - Converted tool-calling assistant messages to clean standard OpenAI dicts before appending to `messages`, avoiding cross-provider schema mismatches if a multi-step tool loop fails over from Groq to OpenRouter.
  - Bounded prompt context to the last 8 conversation turns (`history[-8:]`), set `max_tokens=450`, and set `temperature=0.2` for faster, more deterministic tool calling.
  - Added end-to-end millisecond latency measurement via `time.perf_counter()` inside a `try/finally` block, logging every response path: `INFO | agent | Response generated in 840 ms (provider=groq)`.
- **`api.py`**
  - Updated `GET /health` to report the active primary LLM provider (`groq` or `openrouter`), model name, and `fallback_configured` boolean without changing any endpoint contracts.
- **`rag_engine.py`, `google_services.py`, `app.py`**
  - Added thread-safe double-checked locking singletons (`get_rag_resources()` in `rag_engine.py` with one-time embedding warmup, and `get_google_services()` in `google_services.py` with `cache_discovery=False`).
  - Added `@st.cache_resource` resource loaders in `app.py` for Cloud/direct mode so `SentenceTransformer`, ChromaDB, BM25, the `agent` module, and Google Workspace clients stay initialized once per process and never reload per message (skipped when `API_BASE_URL` is set to keep the FastAPI frontend lightweight).

### Latency Comparison

| Provider / Setup | Typical Chat Latency | Role |
| :--- | :---: | :--- |
| OpenRouter (`openai/gpt-4o-mini`) | ~5–6 s | Automatic fallback (missing key, rate limit, or error) |
| **Groq (`llama-3.3-70b-versatile`)** | **~1 s (sub-second inference)** | **Primary LLM** (`history[-8:]`, `max_tokens=450`, `temperature=0.2`) |

### Automatic Fallback & Reliability Strategy
1. If `GROQ_API_KEY` is configured, every turn starts on Groq with `max_retries=0` (when OpenRouter is also configured) for instant failover instead of sleeping on retries.
2. If `GROQ_API_KEY` is missing, or if Groq raises a `RateLimitError`, timeout, connection error, or API error, `_call_llm_with_fallback()` logs a warning and seamlessly retries the call on OpenRouter.
3. Once a turn falls back to OpenRouter, subsequent tool-loop iterations in that same turn stay on OpenRouter to avoid repeatedly hitting a degraded/rate-limited Groq endpoint.
4. Every turn logs its total wall-clock latency and active provider (`provider=groq` or `provider=openrouter`), giving immediate visibility into real-world latency and fallback events.

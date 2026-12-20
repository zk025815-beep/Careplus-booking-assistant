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

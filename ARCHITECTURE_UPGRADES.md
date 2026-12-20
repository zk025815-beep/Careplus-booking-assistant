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

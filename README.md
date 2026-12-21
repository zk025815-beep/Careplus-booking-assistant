# CarePlus Clinic — Agentic AI Receptionist & Booking Assistant

An agentic medical and dental clinic receptionist powered by **Hybrid RAG** (`ChromaDB` + `BM25Plus` + RRF), a decoupled **FastAPI + Pydantic v2** backend, and code-enforced **Human-in-the-Loop (HITL)** safety.
Delivers low-latency **Groq** inference (`openai/gpt-oss-120b`) with automatic **OpenRouter** fallback and real-time **Google Workspace** sync across Calendar, Sheets, and Gmail.

**[Live Demo (Streamlit Community Cloud)](https://your-app-name.streamlit.app)** *(replace with deployed URL)* · **[Architecture Upgrades](ARCHITECTURE_UPGRADES.md)** · **[RAG Benchmark](RAG_BENCHMARK.md)**

---

## Problem & Solution

- **Problem:** Clinic reception desks lose after-hours bookings, field repetitive questions on pricing, timings, and policies, and risk double-bookings when juggling calendars and spreadsheets manually. Naive LLM chatbots compound these risks with hallucinated fees, fabricated record IDs, and unverified external writes.
- **Solution:** CarePlus AI grounds clinic Q&A in a **Hybrid RAG** pipeline (`ChromaDB` + `BM25Plus` + Reciprocal Rank Fusion), resolves patient records server-side from Google Sheets, enforces **Human-in-the-Loop confirmation cards** before any mutation, and re-verifies Google Calendar slot availability immediately before writing to Calendar, Sheets, and Gmail.

---

## System Architecture

```mermaid
flowchart TD
    User["User (Patient)"] --> UI["Streamlit Dark UI (app.py)"]

    UI -->|"API Mode (API_BASE_URL set)"| API["FastAPI + Pydantic v2 (api.py / schemas.py)"]
    API --> Agent["Agent Orchestrator (agent.py)"]
    UI -->|"Direct Cloud Mode (API_BASE_URL unset)"| Agent

    subgraph LLM["LLM Inference Layer"]
        Groq["Groq Primary (openai/gpt-oss-120b)"]
        OpenRouter["OpenRouter Fallback (openai/gpt-4o-mini)"]
        Groq -.->|"On error / rate limit"| OpenRouter
    end

    Agent <--> LLM

    Agent -->|"search_clinic_knowledge_base"| RAG["Hybrid RAG (rag_engine.py: ChromaDB + BM25Plus + RRF)"]
    Agent -->|"Stage Book / Reschedule / Cancel"| HITL["HITL Confirmation Card (app.py)"]
    HITL -->|"Explicit User Approval"| Workspace["Google Workspace Layer (google_services.py)"]
    Agent -->|"Read-only: get_available_slots / lookup_appointment"| Workspace

    subgraph GWS["Google Workspace APIs"]
        Cal["Google Calendar (v3)"]
        Sheets["Google Sheets (v4, A:H Ledger)"]
        Gmail["Gmail (v1, Notifications)"]
    end

    Workspace --> Cal
    Workspace --> Sheets
    Workspace --> Gmail
```

---

## Key Engineering Highlights

- **Decoupled FastAPI + Pydantic v2 Backend & Dual-Mode Deployment:** Exposes typed REST endpoints (`api.py`, `schemas.py`) with interactive Swagger UI (`/docs`), non-blocking `GET /health`, `POST /api/chat`, `GET /api/slots`, and `POST /api/bookings/{confirm,cancel,reschedule}`. Setting `API_BASE_URL` routes Streamlit over HTTP; leaving it unset falls back seamlessly to direct Python imports for zero-config Streamlit Community Cloud hosting.
- **Code-Enforced Human-in-the-Loop (HITL) Safety:** Mutating pipelines (`book_appointment_pipeline`, `reschedule_appointment_pipeline`, `cancel_appointment_pipeline`) are omitted from the LLM tool schema. The agent can only call staging tools (`prepare_booking_confirmation`, `prepare_reschedule`, `prepare_cancellation`), rendering themed, `html.escape()`-sanitized confirmation cards for Book, Reschedule, and Cancel before any external write occurs.
- **Full Appointment CRUD Lifecycle & State Sync:** Links Google Calendar and Google Sheets (`A:H`) via `event_id` and 1-based `row_index`. Server-side resolution (`_resolve_appointment_from_sheets`) fetches real IDs directly from Sheets instead of trusting LLM arguments, preventing ID hallucination. Every write mutates Calendar first as the source of truth, re-verifies slot availability right before writing to prevent TOCTOU double-bookings, handles HTTP `410` deletes idempotently, and isolates Sheets/Gmail failures into `partial_success`.
- **Low-Latency Inference & Resource Caching:** Uses Groq (`openai/gpt-oss-120b`, `max_retries=0` when fallback is configured) as the primary provider with automatic per-turn failover to OpenRouter (`openai/gpt-4o-mini`). Trims conversation history to the last 8 turns (`max_tokens=450`, `temperature=0.2`) and caches embeddings, ChromaDB, BM25, and Google API clients via thread-safe singletons and `@st.cache_resource`.
- **Observable AI UX & Structured Logging:** Every assistant message includes a collapsible **"View AI Reasoning & Sources"** expander surfacing retrieval mode, retrieved chunks with RRF scores and Vector/BM25 ranks, invoked tools, and per-service API execution status (`Calendar`, `Sheets`, `Gmail`). All modules emit timestamped structured logs with per-turn latency in milliseconds.

---

## RAG Retrieval Benchmark

Evaluated with `eval_rag.py` across **15 realistic CarePlus Clinic queries** (5 Exact Pricing & Service, 5 Semantic / Symptom, 5 Policy & Timing) at `top_k=3` and `rrf_k=60`:

| Mode | Hit Rate @ 1 (%) | Hit Rate @ 3 (%) | MRR | Avg Latency (ms) |
| :--- | :---: | :---: | :---: | :---: |
| Vector (ChromaDB) | 80.0% (12/15) | 100.0% (15/15) | 0.9000 | 26.15 |
| BM25 (Keyword) | 80.0% (12/15) | 86.7% (13/15) | 0.8333 | 0.26 |
| **Hybrid (Vector + BM25 + RRF)** | **93.3% (14/15)** | **93.3% (14/15)** | **0.9333** | **32.37** |

**Takeaway:** Hybrid retrieval lifted **Hit Rate @ 1** by **+13.3 percentage points** (`80.0%` → `93.3%`) and achieved the highest **MRR** (`0.9333`) for only **~6.2 ms** of additional latency over vector-only search. See [RAG_BENCHMARK.md](RAG_BENCHMARK.md) for category and per-query rank breakdowns.

---

## Tech Stack & Project Structure

| Layer | Technologies |
| :--- | :--- |
| **Frontend UI** | Streamlit, custom dark minimalist CSS (`Plus Jakarta Sans`) |
| **Backend API** | FastAPI, Uvicorn, Pydantic v2, `requests` |
| **LLM Inference** | OpenAI Python SDK targeting Groq (`openai/gpt-oss-120b`) primary + OpenRouter (`openai/gpt-4o-mini`) fallback |
| **Hybrid RAG** | ChromaDB, `sentence-transformers` (`all-MiniLM-L6-v2`), `rank-bm25` (`BM25Plus`), Reciprocal Rank Fusion (RRF) |
| **Integrations** | Google Calendar API v3, Google Sheets API v4, Gmail API v1 (`google-api-python-client`, OAuth 2.0) |
| **Config & Eval** | `python-dotenv`, `pytz`, custom CLI benchmark (`eval_rag.py`) |

```text
careplus-booking-assistant/
├── app.py                     # Dual-mode Streamlit dark UI, HITL cards & reasoning expander
├── api.py                     # FastAPI REST backend & /health endpoint
├── schemas.py                 # Pydantic v2 request/response contracts & validators
├── agent.py                   # Tool-calling orchestrator, Groq/OpenRouter fallback & server-side ID resolution
├── rag_engine.py              # Thread-safe Hybrid RAG engine (ChromaDB + BM25Plus + RRF)
├── google_services.py         # Calendar, Sheets (A:H), and Gmail CRUD pipelines
├── config.py                  # Env/Streamlit secrets loader & clinic configuration
├── eval_rag.py                # Standalone retrieval benchmark CLI (vector vs bm25 vs hybrid)
├── RAG_BENCHMARK.md           # Generated retrieval benchmark report
├── ARCHITECTURE_UPGRADES.md   # Deep-dive engineering design notes & interview Q&A
├── requirements.txt           # Python dependencies
├── .env.example               # Environment variable template
├── .gitignore                 # Excludes venv/, __pycache__/, .env, secrets & chroma_db/
└── README.md
```

---

## Local Setup & Usage

### 1. Clone the repository
```bash
git clone https://github.com/zk025815-beep/Careplus-booking-assistant.git
cd Careplus-booking-assistant
```

### 2. Create and activate a virtual environment
```bash
python -m venv venv
```
- **Windows (PowerShell):**
  ```powershell
  .\venv\Scripts\Activate.ps1
  ```
- **macOS / Linux:**
  ```bash
  source venv/bin/activate
  ```

### 3. Install dependencies
```bash
pip install -r requirements.txt
```
> **Note:** `streamlit` is not currently listed in `requirements.txt`; install it explicitly if running the UI in a fresh environment (`pip install streamlit`).

### 4. Configure environment variables & Google OAuth
Copy `.env.example` to `.env` and fill in your credentials:
```bash
cp .env.example .env
```

```env
GROQ_API_KEY=your_groq_api_key_here
GROQ_MODEL=openai/gpt-oss-120b
OPENROUTER_API_KEY=your_openrouter_api_key_here
OPENROUTER_MODEL=openai/gpt-4o-mini
SPREADSHEET_ID=your_google_spreadsheet_id_here
TIMEZONE=Asia/Karachi
# Optional:
# API_BASE_URL=http://127.0.0.1:8000
# CORS_ORIGINS=*
# GOOGLE_TOKEN_JSON=
```

- **Google Calendar:** Uses the authenticated account's `primary` calendar by default (no `CALENDAR_ID` environment variable is read by the code; customize `calendarId="primary"` in `google_services.py` if targeting a secondary calendar).
- **Google OAuth:** Place your OAuth client file as `credentials.json` in the repository root. The first local run launches an OAuth consent flow and generates `token.json`. For headless or Streamlit Community Cloud deployments, paste the contents of `token.json` into the `GOOGLE_TOKEN_JSON` secret/env var.

### 5. Run the FastAPI backend
```bash
uvicorn api:app --reload
```
- Interactive Swagger UI: `http://127.0.0.1:8000/docs`
- Health Check: `http://127.0.0.1:8000/health`

### 6. Run the Streamlit UI
- **API Mode (Windows PowerShell — recommended locally):**
  ```powershell
  $env:API_BASE_URL="http://127.0.0.1:8000"
  streamlit run app.py
  ```
- **Direct / Cloud Mode:** Leave `API_BASE_URL` unset and run `streamlit run app.py`.

### 7. Run the RAG retrieval benchmark
```bash
python eval_rag.py
```

---

## Author

**Zeeshan Khan** — AI/ML Engineer

- GitHub: https://github.com/zk025815-beep
- LinkedIn: https://www.linkedin.com/in/zeeshan-khan-17b155415

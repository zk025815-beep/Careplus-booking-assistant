import html
import logging
import os
import requests
import streamlit as st
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

# Page Configuration
st.set_page_config(
    page_title="CarePlus Clinic — AI Assistant",
    page_icon="🩺",
    layout="centered",
    initial_sidebar_state="collapsed"
)

# Dark Minimalist Professional CSS
custom_css = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap');

/* Global Typography & Dark Background */
html, body, .stApp {
    background-color: #090D16 !important;
    color: #F1F5F9 !important;
    font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif !important;
}

/* Main Container Spacing */
.block-container {
    padding-top: 2.2rem !important;
    padding-bottom: 6rem !important;
    max-width: 780px !important;
}

/* Custom Hero Header */
.hero-box {
    text-align: center;
    padding: 1.5rem 1rem 1.25rem 1rem;
    margin-bottom: 1.5rem;
    border-bottom: 1px solid #1E293B;
}
/* Add inside your existing <style> block in app.py */
.stDeployButton, #MainMenu {
    visibility: hidden;
}
.hero-badge {
    display: inline-block;
    background: rgba(56, 189, 248, 0.1);
    color: #38BDF8;
    border: 1px solid rgba(56, 189, 248, 0.25);
    padding: 4px 12px;
    border-radius: 999px;
    font-size: 0.75rem;
    font-weight: 600;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    margin-bottom: 0.75rem;
}

.hero-title {
    font-size: 2rem;
    font-weight: 700;
    color: #F8FAFC;
    margin: 0 0 0.4rem 0;
    letter-spacing: -0.02em;
}

.hero-subtitle {
    color: #94A3B8;
    font-size: 0.95rem;
    font-weight: 400;
    margin: 0;
}

/* Chat Message Containers */
[data-testid="stChatMessage"] {
    background-color: #111827 !important;
    border: 1px solid #1E293B !important;
    border-radius: 14px !important;
    padding: 1rem 1.25rem !important;
    margin-bottom: 0.85rem !important;
    box-shadow: 0 4px 16px rgba(0, 0, 0, 0.25) !important;
}

/* Force Left Alignment & High Contrast Inside Chat Messages */
[data-testid="stChatMessageContent"] p,
[data-testid="stChatMessageContent"] li,
[data-testid="stChatMessageContent"] span,
[data-testid="stChatMessageContent"] div {
    color: #E2E8F0 !important;
    text-align: left !important;
    line-height: 1.65 !important;
    font-size: 0.96rem !important;
}

[data-testid="stChatMessageContent"] strong {
    color: #38BDF8 !important;
    font-weight: 600 !important;
}

[data-testid="stChatMessageContent"] ul,
[data-testid="stChatMessageContent"] ol {
    margin-top: 0.4rem !important;
    margin-bottom: 0.6rem !important;
    padding-left: 1.25rem !important;
}

[data-testid="stChatMessageContent"] li {
    margin-bottom: 0.35rem !important;
}

/* Reasoning & Sources Expander */
[data-testid="stExpander"] {
    background-color: #0F172A !important;
    border: 1px solid #1E293B !important;
    border-radius: 10px !important;
    margin-top: 0.6rem !important;
}

[data-testid="stExpander"] summary {
    color: #94A3B8 !important;
    font-size: 0.84rem !important;
    font-weight: 500 !important;
}

[data-testid="stExpander"] summary:hover {
    color: #38BDF8 !important;
}

/* Human-in-the-Loop Confirmation Card */
.confirm-card {
    background-color: #111827;
    border: 1px solid #38BDF8;
    border-radius: 14px;
    padding: 1.25rem;
    margin: 0.75rem 0 1rem 0;
    box-shadow: 0 4px 20px rgba(56, 189, 248, 0.1);
}

.confirm-card.cancel-card {
    border-color: #F43F5E;
    box-shadow: 0 4px 20px rgba(244, 63, 94, 0.12);
}

.confirm-card.reschedule-card {
    border-color: #F59E0B;
    box-shadow: 0 4px 20px rgba(245, 158, 11, 0.12);
}

.confirm-card-title {
    color: #38BDF8;
    font-size: 0.92rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    margin: 0 0 0.85rem 0;
}

.confirm-card.cancel-card .confirm-card-title {
    color: #FB7185;
}

.confirm-card.reschedule-card .confirm-card-title {
    color: #FBBF24;
}

.confirm-grid {
    display: grid;
    grid-template-columns: 110px 1fr;
    row-gap: 0.45rem;
    column-gap: 0.75rem;
    font-size: 0.92rem;
}

.confirm-label {
    color: #94A3B8;
    font-weight: 500;
}

.confirm-value {
    color: #F8FAFC;
    font-weight: 600;
}

/* Quick Prompt Cards & Secondary Buttons */
div.stButton > button {
    background-color: #111827 !important;
    color: #E2E8F0 !important;
    border: 1px solid #1E293B !important;
    border-radius: 12px !important;
    padding: 0.75rem 1rem !important;
    font-size: 0.86rem !important;
    font-weight: 500 !important;
    text-align: left !important;
    transition: all 0.2s ease !important;
    min-height: 64px !important;
}

div.stButton > button:hover {
    border-color: #38BDF8 !important;
    background-color: #1E293B !important;
    color: #FFFFFF !important;
    transform: translateY(-2px);
    box-shadow: 0 6px 16px rgba(56, 189, 248, 0.12) !important;
}

/* Primary Confirm Booking Button */
div.stButton > button[kind="primary"],
div.stButton > button[data-testid="stBaseButton-primary"] {
    background-color: #0284C7 !important;
    border: 1px solid #38BDF8 !important;
    color: #FFFFFF !important;
    text-align: center !important;
    min-height: 46px !important;
}

div.stButton > button[kind="primary"]:hover,
div.stButton > button[data-testid="stBaseButton-primary"]:hover {
    background-color: #0369A1 !important;
    border-color: #7DD3FC !important;
}

/* Bottom Chat Input Bar */
[data-testid="stBottom"] > div {
    background-color: #090D16 !important;
    border-top: 1px solid #1E293B !important;
}

div[data-testid="stChatInput"] {
    background-color: #111827 !important;
    border: 1px solid #334155 !important;
    border-radius: 14px !important;
}

div[data-testid="stChatInput"]:focus-within {
    border-color: #38BDF8 !important;
    box-shadow: 0 0 0 2px rgba(56, 189, 248, 0.15) !important;
}

div[data-testid="stChatInput"] textarea {
    color: #F8FAFC !important;
    font-size: 0.95rem !important;
}

/* Sidebar Styling */
[data-testid="stSidebar"] {
    background-color: #0F172A !important;
    border-right: 1px solid #1E293B !important;
}

/* Hide Streamlit Branding */
#MainMenu {visibility: hidden;}
footer {visibility: hidden;}
header {background: transparent !important;}
</style>
"""
st.markdown(custom_css, unsafe_allow_html=True)

# Sidebar for UX Controls & Clinic Quick Info
with st.sidebar:
    st.markdown("### 🩺 CarePlus Clinic")
    st.caption("AI-Powered Reception & Booking")
    st.markdown("---")
    st.markdown(
        "**🕒 Timings:**\nMon – Sat: 9:00 AM – 5:00 PM PKT\n*(Closed on Sundays)*\n\n"
        "**💳 Payments:**\nCash, Bank Transfer, SadaPay, JazzCash, Cards"
    )
    st.markdown("---")
    if st.button("🗑️ Clear Conversation", use_container_width=True):
        st.session_state.messages = []
        st.session_state.pending_action = None
        st.session_state.pending_booking = None
        st.rerun()

# Hero Header
st.markdown(
    """
    <div class="hero-box">
        <div class="hero-badge">● Live AI Receptionist</div>
        <h1 class="hero-title">🩺 CarePlus Clinic</h1>
        <p class="hero-subtitle">Ask about services &amp; fees, or book, reschedule, and cancel appointments synced with Google Calendar</p>
    </div>
    """,
    unsafe_allow_html=True
)

# Initialize Session State
if "messages" not in st.session_state:
    st.session_state.messages = []
if "pending_action" not in st.session_state:
    st.session_state.pending_action = None
if "pending_booking" not in st.session_state:
    st.session_state.pending_booking = None


def _status_icon(status_text: str) -> str:
    lower = status_text.lower()
    if "success" in lower:
        return "✅"
    if "fail" in lower or "cancel" in lower:
        return "❌"
    if "awaiting" in lower:
        return "⏳"
    return "⚪"


def render_reasoning_expander(metadata: dict):
    """Displays RAG usage, Workspace tools, retrieved chunks, and API execution status."""
    metadata = metadata or {}
    if metadata.get("rag_used"):
        mode = str(metadata.get("retrieval_mode") or "").strip().lower()
        mode_labels = {
            "hybrid": "Triggered — Hybrid Search (ChromaDB + BM25 RRF)",
            "vector": "Triggered — Vector Search (ChromaDB)",
            "bm25": "Triggered — Keyword Search (BM25)",
        }
        rag_label = mode_labels.get(mode, "Triggered")
    else:
        rag_label = "Not triggered"
    workspace_tools = metadata.get("workspace_tools_used") or []
    workspace_label = ", ".join(workspace_tools) if workspace_tools else "Not triggered"
    retrieved_chunks = metadata.get("retrieved_chunks") or []
    retrieval_results = metadata.get("retrieval_results") or []
    meta_by_text = {
        r.get("text"): r
        for r in retrieval_results
        if isinstance(r, dict) and r.get("text")
    }
    execution_status = metadata.get("execution_status") or {}

    with st.expander("View AI Reasoning & Sources", expanded=False):
        st.markdown("**Tools & Sources**")
        st.markdown(f"- **RAG Retrieval:** {rag_label}")
        st.markdown(f"- **Google Workspace Tools:** {workspace_label}")

        st.markdown("**Retrieved Knowledge Base Chunks**")
        if retrieved_chunks:
            for idx, chunk in enumerate(retrieved_chunks, start=1):
                chunk_meta = meta_by_text.get(chunk)
                if chunk_meta:
                    chunk_mode = chunk_meta.get("retrieval_mode") or metadata.get("retrieval_mode") or "unknown"
                    rrf_score = chunk_meta.get("rrf_score")
                    if rrf_score is not None:
                        v_rank = chunk_meta.get("vector_rank")
                        b_rank = chunk_meta.get("bm25_rank")
                        v_label = f"#{v_rank}" if v_rank is not None else "-"
                        b_label = f"#{b_rank}" if b_rank is not None else "-"
                        st.markdown(
                            f"> **Chunk {idx}** *(mode: `{chunk_mode}` | RRF: `{float(rrf_score):.4f}` | "
                            f"Vector: {v_label}, BM25: {b_label})*: {chunk}"
                        )
                    else:
                        score = chunk_meta.get("score")
                        score_text = f" | score: `{float(score):.4f}`" if score is not None else ""
                        st.markdown(
                            f"> **Chunk {idx}** *(mode: `{chunk_mode}`{score_text})*: {chunk}"
                        )
                else:
                    st.markdown(f"> **Chunk {idx}:** {chunk}")
        else:
            st.caption("No knowledge base chunks were retrieved for this response.")

        st.markdown("**API Execution Status**")
        if execution_status:
            for step_name, step_status in execution_status.items():
                st.markdown(f"- {_status_icon(str(step_status))} **{step_name}:** {step_status}")
        else:
            st.caption("No external booking APIs were executed.")


def _get_api_base_url() -> str:
    """Returns normalized API_BASE_URL if configured, else empty string."""
    return (os.getenv("API_BASE_URL") or "").strip().rstrip("/")


@st.cache_resource(show_spinner=False)
def _get_cached_rag_resources():
    from rag_engine import get_rag_resources

    return get_rag_resources()


@st.cache_resource(show_spinner=False)
def _get_cached_google_services():
    from google_services import get_google_services

    services = get_google_services()
    if services[0] is None:
        raise RuntimeError("Google Workspace services unavailable")
    return services


@st.cache_resource(show_spinner=False)
def _get_cached_agent():
    import agent

    return agent


def _warmup_direct_mode_resources():
    """Initializes and caches RAG, Agent, and Google Workspace singletons once in Cloud/direct mode."""
    _get_cached_rag_resources()
    _get_cached_agent()
    try:
        _get_cached_google_services()
    except Exception as exc:
        logger.warning("Skipping Google Workspace warmup: %s", exc)


if not _get_api_base_url():
    _warmup_direct_mode_resources()


def _build_tuple_history(messages: list[dict]) -> list[tuple[str, str]]:
    """Converts message dicts into (user, assistant) tuple pairs without dropping messages."""
    pairs: list[tuple[str, str]] = []
    pending_user: str | None = None

    for msg in messages:
        role = msg.get("role")
        content = str(msg.get("content", ""))
        if role == "user":
            if pending_user is not None:
                pairs.append((pending_user, ""))
            pending_user = content
        elif role == "assistant":
            if pending_user is not None:
                pairs.append((pending_user, content))
                pending_user = None
            else:
                pairs.append(("", content))

    if pending_user is not None:
        pairs.append((pending_user, ""))

    return pairs


def _call_chat_backend(prompt: str, messages: list[dict]) -> dict:
    """Routes chat requests to FastAPI when API_BASE_URL is set, else direct Python agent."""
    api_base_url = _get_api_base_url()
    if api_base_url:
        tuple_history = _build_tuple_history(messages)
        resp = requests.post(
            f"{api_base_url}/api/chat",
            json={"message": prompt, "history": tuple_history},
            timeout=60,
        )
        resp.raise_for_status()
        data = resp.json()

        tools_used = data.get("tools_used") or []
        retrieved_chunks = data.get("retrieved_chunks") or []
        retrieval_mode = data.get("retrieval_mode")
        retrieval_results = data.get("retrieval_results") or []
        pending_booking = data.get("pending_booking")
        pending_action = data.get("pending_action") or pending_booking
        execution_status = dict(data.get("execution_status") or {})

        rag_used = bool(retrieved_chunks) or any("rag" in str(t).lower() for t in tools_used)
        workspace_tools_used = list(data.get("workspace_tools_used") or [])
        if not workspace_tools_used:
            if "get_available_slots" in tools_used or "prepare_reschedule" in tools_used:
                workspace_tools_used.append("Google Calendar (Availability)")
            if "lookup_appointment" in tools_used:
                workspace_tools_used.append("Google Sheets (Lookup)")

        if not execution_status:
            if rag_used:
                rag_status_label = (
                    "Hybrid RAG (ChromaDB + BM25)"
                    if retrieval_mode == "hybrid"
                    else "ChromaDB RAG"
                )
                execution_status[rag_status_label] = "Success"
            if "Google Calendar (Availability)" in workspace_tools_used:
                execution_status["Calendar (Availability)"] = "Success"
            if "Google Sheets (Lookup)" in workspace_tools_used:
                execution_status["Sheets (Lookup)"] = "Success"
            if pending_action:
                action_type = pending_action.get("action_type", "book")
                label_map = {
                    "book": "Booking Confirmation",
                    "cancel": "Cancellation Confirmation",
                    "reschedule": "Reschedule Confirmation",
                }
                execution_status[label_map.get(action_type, "Action Confirmation")] = (
                    "Awaiting User Confirmation"
                )

        return {
            "reply": data.get("reply", ""),
            "pending_action": pending_action,
            "pending_booking": pending_booking,
            "metadata": {
                "rag_used": rag_used,
                "retrieval_mode": retrieval_mode,
                "retrieval_results": retrieval_results,
                "workspace_tools_used": workspace_tools_used,
                "tools_used": tools_used,
                "retrieved_chunks": retrieved_chunks,
                "execution_status": execution_status,
            },
        }

    agent_mod = _get_cached_agent()

    history = [
        {"role": m["role"], "content": m["content"]}
        for m in messages
    ]
    return agent_mod.chat_with_assistant(prompt, history)


def _execute_pending_action_backend(action: dict) -> dict:
    """Routes booking, cancellation, and reschedule confirmations across FastAPI or direct mode."""
    action_type = action.get("action_type", "book")
    api_base_url = _get_api_base_url()

    if api_base_url:
        if action_type == "cancel":
            endpoint = "/api/bookings/cancel"
            tool_label = "cancel_appointment_pipeline"
            payload = {
                "email": action["email"],
                "event_id": action["event_id"],
                "row_index": int(action["row_index"]),
                "customer_name": action.get("customer_name", ""),
                "service": action.get("service", ""),
                "date": action.get("date_str", ""),
                "time": action.get("time_str", ""),
            }
            fallback_err = "We couldn't cancel your appointment right now. Please try again shortly."
        elif action_type == "reschedule":
            endpoint = "/api/bookings/reschedule"
            tool_label = "reschedule_appointment_pipeline"
            payload = {
                "email": action["email"],
                "event_id": action["event_id"],
                "row_index": int(action["row_index"]),
                "new_date": action["new_date"],
                "new_time": action["new_time"],
                "customer_name": action.get("customer_name", ""),
                "service": action.get("service", ""),
                "old_date": action.get("old_date", ""),
                "old_time": action.get("old_time", ""),
            }
            fallback_err = "We couldn't reschedule your appointment right now. Please try again shortly."
        else:
            endpoint = "/api/bookings/confirm"
            tool_label = "book_appointment_pipeline"
            payload = {
                "name": action["customer_name"],
                "email": action["email"],
                "service": action["service"],
                "date": action["date_str"],
                "time": action["time_str"],
            }
            fallback_err = "We couldn't complete your booking right now. Please try again shortly."

        resp = requests.post(
            f"{api_base_url}{endpoint}",
            json=payload,
            timeout=60,
        )
        try:
            data = resp.json()
        except ValueError:
            data = {}

        execution_status = data.get("execution_status") or {}
        if resp.ok and data.get("success"):
            cal_link = data.get("calendar_link")
            has_partial = any(
                "success" not in str(status).lower() for status in execution_status.values()
            )
            if action_type == "cancel":
                lines = [
                    f"✅ **{data.get('message')}**",
                    "",
                    f"- **Email:** {action['email']}",
                ]
                if action.get("service"):
                    lines.append(f"- **Service:** {action['service']}")
                if action.get("date_str") or action.get("time_str"):
                    lines.append(
                        f"- **Cancelled Slot:** {action.get('date_str', '')} at {action.get('time_str', '')}"
                    )
                if has_partial:
                    lines.append("")
                    lines.append(
                        "_Your Google Calendar event was removed. You can inspect step-by-step API status below._"
                    )
            elif action_type == "reschedule":
                lines = [
                    f"✅ **{data.get('message')}**",
                    "",
                    f"- **Email:** {action['email']}",
                ]
                if action.get("service"):
                    lines.append(f"- **Service:** {action['service']}")
                if action.get("old_date") or action.get("old_time"):
                    lines.append(
                        f"- **Previous Slot:** {action.get('old_date', '')} at {action.get('old_time', '')}"
                    )
                lines.append(
                    f"- **New Date & Time:** {action['new_date']} at {action['new_time']}"
                )
                if cal_link:
                    lines.append(
                        f"- **Google Calendar Event:** [View Updated Appointment]({cal_link})"
                    )
                if has_partial:
                    lines.append("")
                    lines.append(
                        "_Your slot is updated on Google Calendar. You can inspect step-by-step API status below._"
                    )
            else:
                lines = [
                    f"✅ **{data.get('message')}**",
                    "",
                    f"- **Patient:** {action['customer_name']}",
                    f"- **Email:** {action['email']}",
                    f"- **Service:** {action['service']}",
                    f"- **Date & Time:** {action['date_str']} at {action['time_str']}",
                ]
                if cal_link:
                    lines.append(
                        f"- **Google Calendar Event:** [View Appointment]({cal_link})"
                    )
                if has_partial:
                    lines.append("")
                    lines.append(
                        "_Your slot is reserved on Google Calendar. You can inspect step-by-step API status below._"
                    )
            reply = "\n".join(lines)
        else:
            err_msg = data.get("message") or data.get("detail") or fallback_err
            if not execution_status:
                execution_status = {"Backend API": f"Failed (HTTP {resp.status_code})"}
            reply = f"⚠️ {err_msg}"

        return {
            "reply": reply,
            "pending_action": None,
            "pending_booking": None,
            "metadata": {
                "rag_used": False,
                "workspace_tools_used": ["Google Calendar", "Google Sheets", "Gmail"],
                "tools_used": [tool_label],
                "retrieved_chunks": [],
                "execution_status": execution_status,
            },
        }

    agent_mod = _get_cached_agent()

    if action_type == "cancel":
        return agent_mod.execute_confirmed_cancellation(action)
    if action_type == "reschedule":
        return agent_mod.execute_confirmed_reschedule(action)
    return agent_mod.execute_confirmed_booking(action)


def process_query(prompt: str):
    """Formats chat history, fetches structured response via API or direct agent, and updates state."""
    st.session_state.pending_action = None
    st.session_state.pending_booking = None
    prior_messages = list(st.session_state.messages)

    st.session_state.messages.append({"role": "user", "content": prompt})

    try:
        result = _call_chat_backend(prompt, prior_messages)
    except Exception as e:
        logger.error("Unhandled UI error during chat processing: %s", e, exc_info=True)
        result = {
            "reply": "Sorry, something went wrong while processing your request. Please try again.",
            "pending_action": None,
            "pending_booking": None,
            "metadata": {
                "rag_used": False,
                "workspace_tools_used": [],
                "tools_used": [],
                "retrieved_chunks": [],
                "execution_status": {"App": "Failed"},
            },
        }

    st.session_state.messages.append({
        "role": "assistant",
        "content": result["reply"],
        "metadata": result.get("metadata", {}),
    })
    staged = result.get("pending_action") or result.get("pending_booking")
    st.session_state.pending_action = staged
    st.session_state.pending_booking = result.get("pending_booking")


# Render Existing Chat History
for msg in st.session_state.messages:
    avatar = "🧑‍💻" if msg["role"] == "user" else "🩺"
    with st.chat_message(msg["role"], avatar=avatar):
        st.markdown(msg["content"])
        if msg["role"] == "assistant":
            render_reasoning_expander(msg.get("metadata", {}))

# Render Human-in-the-Loop Confirmation Card for book, cancel, or reschedule actions
active_pending = st.session_state.pending_action or st.session_state.pending_booking
if active_pending:
    action_type = active_pending.get("action_type", "book")
    email_esc = html.escape(str(active_pending.get("email", "")))
    service_esc = html.escape(str(active_pending.get("service", "")))

    if action_type == "cancel":
        card_class = "confirm-card cancel-card"
        card_title = "Review &amp; Confirm Cancellation"
        confirm_label = "Confirm Cancellation"
        abort_label = "Cancel / Abort"
        spinner_text = "Cancelling your appointment..."
        tool_name = "cancel_appointment_pipeline"
        abort_reply = "Cancellation aborted. Your appointment remains active."
        abort_status = {"Cancellation Confirmation": "Aborted by User"}
        rows = []
        if active_pending.get("customer_name"):
            rows.append(("Patient", html.escape(str(active_pending.get("customer_name", "")))))
        rows.extend([
            ("Email", email_esc),
            ("Service", service_esc),
            ("Date", html.escape(str(active_pending.get("date_str", "")))),
            ("Time", html.escape(str(active_pending.get("time_str", "")))),
        ])
    elif action_type == "reschedule":
        card_class = "confirm-card reschedule-card"
        card_title = "Review &amp; Confirm Reschedule"
        confirm_label = "Confirm Reschedule"
        abort_label = "Cancel / Abort"
        spinner_text = "Rescheduling your appointment..."
        tool_name = "reschedule_appointment_pipeline"
        abort_reply = "Reschedule aborted. Your appointment remains at its current date and time."
        abort_status = {"Reschedule Confirmation": "Aborted by User"}
        old_slot = html.escape(
            f"{active_pending.get('old_date', '')} at {active_pending.get('old_time', '')}".strip()
        )
        new_slot = html.escape(
            f"{active_pending.get('new_date', '')} at {active_pending.get('new_time', '')}".strip()
        )
        rows = []
        if active_pending.get("customer_name"):
            rows.append(("Patient", html.escape(str(active_pending.get("customer_name", "")))))
        rows.extend([
            ("Email", email_esc),
            ("Service", service_esc),
            ("Current Slot", old_slot),
            ("New Slot", new_slot),
        ])
    else:
        card_class = "confirm-card"
        card_title = "Review &amp; Confirm Appointment"
        confirm_label = "Confirm Booking"
        abort_label = "Cancel / Edit"
        spinner_text = "Finalizing your appointment..."
        tool_name = "book_appointment_pipeline"
        abort_reply = "Booking cancelled. Let me know which details you'd like to update (name, email, service, date, or time)."
        abort_status = {"Booking Confirmation": "Cancelled by User"}
        rows = [
            ("Patient", html.escape(str(active_pending.get("customer_name", "")))),
            ("Email", email_esc),
            ("Service", service_esc),
            ("Date", html.escape(str(active_pending.get("date_str", "")))),
            ("Time", html.escape(str(active_pending.get("time_str", "")))),
        ]

    grid_html = "\n".join(
        f'<div class="confirm-label">{label}</div><div class="confirm-value">{val}</div>'
        for label, val in rows
    )

    st.markdown(
        f"""
        <div class="{card_class}">
            <div class="confirm-card-title">{card_title}</div>
            <div class="confirm-grid">
                {grid_html}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    col_confirm, col_cancel = st.columns(2)
    if col_confirm.button(
        confirm_label,
        type="primary",
        use_container_width=True,
        key=f"confirm_{action_type}_btn",
    ):
        with st.spinner(spinner_text):
            try:
                action_result = _execute_pending_action_backend(active_pending)
            except Exception as e:
                logger.error("Unhandled UI error during %s confirmation: %s", action_type, e, exc_info=True)
                action_result = {
                    "reply": "We couldn't complete this action right now. Please try again shortly.",
                    "pending_action": None,
                    "pending_booking": None,
                    "metadata": {
                        "rag_used": False,
                        "workspace_tools_used": ["Google Calendar", "Google Sheets", "Gmail"],
                        "tools_used": [tool_name],
                        "retrieved_chunks": [],
                        "execution_status": {
                            "Calendar": "Failed",
                            "Sheets": "Not Run",
                            "Gmail": "Not Run",
                        },
                    },
                }

        st.session_state.pending_action = None
        st.session_state.pending_booking = None
        st.session_state.messages.append({
            "role": "assistant",
            "content": action_result["reply"],
            "metadata": action_result.get("metadata", {}),
        })
        st.rerun()

    if col_cancel.button(
        abort_label,
        use_container_width=True,
        key=f"abort_{action_type}_btn",
    ):
        st.session_state.pending_action = None
        st.session_state.pending_booking = None
        st.session_state.messages.append({
            "role": "assistant",
            "content": abort_reply,
            "metadata": {
                "rag_used": False,
                "workspace_tools_used": [],
                "tools_used": [],
                "retrieved_chunks": [],
                "execution_status": abort_status,
            },
        })
        st.rerun()

# Starter Prompt Cards (Only visible when chat is empty)
if not st.session_state.messages:
    st.markdown(
        "<p style='color: #64748B; font-size: 0.82rem; font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 0.6rem;'>Suggested Queries</p>",
        unsafe_allow_html=True
    )
    col1, col2, col3 = st.columns(3)
    prompts = [
        ("💼 Services & Fees", "What services do you offer and what are your charges?"),
        ("🕒 Clinic Timings", "What are your clinic timings and cancellation policy?"),
        ("📅 Book Appointment", "I want to book a Dental Checkup for tomorrow.")
    ]
    for col, (label, full_prompt) in zip([col1, col2, col3], prompts):
        if col.button(label, use_container_width=True):
            with st.spinner("Connecting to CarePlus AI..."):
                process_query(full_prompt)
            st.rerun()

# Main Chat Input
if user_prompt := st.chat_input("Ask about treatments, prices, or book a slot..."):
    with st.spinner("Checking clinic records..."):
        process_query(user_prompt)
    st.rerun()

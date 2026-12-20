import html
import logging
import streamlit as st
from agent import chat_with_assistant, execute_confirmed_booking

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

.confirm-card-title {
    color: #38BDF8;
    font-size: 0.92rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    margin: 0 0 0.85rem 0;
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
        st.session_state.pending_booking = None
        st.rerun()

# Hero Header
st.markdown(
    """
    <div class="hero-box">
        <div class="hero-badge">● Live AI Receptionist</div>
        <h1 class="hero-title">🩺 CarePlus Clinic</h1>
        <p class="hero-subtitle">Ask about services, fees, & timings, or book an appointment synced with Google Calendar</p>
    </div>
    """,
    unsafe_allow_html=True
)

# Initialize Session State
if "messages" not in st.session_state:
    st.session_state.messages = []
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
    rag_label = "Triggered" if metadata.get("rag_used") else "Not triggered"
    workspace_tools = metadata.get("workspace_tools_used") or []
    workspace_label = ", ".join(workspace_tools) if workspace_tools else "Not triggered"
    retrieved_chunks = metadata.get("retrieved_chunks") or []
    execution_status = metadata.get("execution_status") or {}

    with st.expander("View AI Reasoning & Sources", expanded=False):
        st.markdown("**Tools & Sources**")
        st.markdown(f"- **RAG (ChromaDB):** {rag_label}")
        st.markdown(f"- **Google Workspace Tools:** {workspace_label}")

        st.markdown("**Retrieved Knowledge Base Chunks**")
        if retrieved_chunks:
            for idx, chunk in enumerate(retrieved_chunks, start=1):
                st.markdown(f"> **Chunk {idx}:** {chunk}")
        else:
            st.caption("No knowledge base chunks were retrieved for this response.")

        st.markdown("**API Execution Status**")
        if execution_status:
            for step_name, step_status in execution_status.items():
                st.markdown(f"- {_status_icon(str(step_status))} **{step_name}:** {step_status}")
        else:
            st.caption("No external booking APIs were executed.")


def process_query(prompt: str):
    """Formats chat history, fetches structured response from agent, and updates state."""
    st.session_state.pending_booking = None
    history = [
        {"role": m["role"], "content": m["content"]}
        for m in st.session_state.messages
    ]

    st.session_state.messages.append({"role": "user", "content": prompt})

    try:
        result = chat_with_assistant(prompt, history)
    except Exception as e:
        logger.error("Unhandled UI error during chat_with_assistant: %s", e, exc_info=True)
        result = {
            "reply": "Sorry, something went wrong while processing your request. Please try again.",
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
    st.session_state.pending_booking = result.get("pending_booking")


# Render Existing Chat History
for msg in st.session_state.messages:
    avatar = "🧑‍💻" if msg["role"] == "user" else "🩺"
    with st.chat_message(msg["role"], avatar=avatar):
        st.markdown(msg["content"])
        if msg["role"] == "assistant":
            render_reasoning_expander(msg.get("metadata", {}))

# Render Human-in-the-Loop Confirmation Card when a booking is staged
if st.session_state.pending_booking:
    booking = st.session_state.pending_booking
    name_esc = html.escape(str(booking.get("customer_name", "")))
    email_esc = html.escape(str(booking.get("email", "")))
    service_esc = html.escape(str(booking.get("service", "")))
    date_esc = html.escape(str(booking.get("date_str", "")))
    time_esc = html.escape(str(booking.get("time_str", "")))

    st.markdown(
        f"""
        <div class="confirm-card">
            <div class="confirm-card-title">Review &amp; Confirm Appointment</div>
            <div class="confirm-grid">
                <div class="confirm-label">Patient</div>
                <div class="confirm-value">{name_esc}</div>
                <div class="confirm-label">Email</div>
                <div class="confirm-value">{email_esc}</div>
                <div class="confirm-label">Service</div>
                <div class="confirm-value">{service_esc}</div>
                <div class="confirm-label">Date</div>
                <div class="confirm-value">{date_esc}</div>
                <div class="confirm-label">Time</div>
                <div class="confirm-value">{time_esc}</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    col_confirm, col_cancel = st.columns(2)
    if col_confirm.button("Confirm Booking", type="primary", use_container_width=True, key="confirm_booking_btn"):
        with st.spinner("Finalizing your appointment..."):
            try:
                booking_result = execute_confirmed_booking(booking)
            except Exception as e:
                logger.error("Unhandled UI error during execute_confirmed_booking: %s", e, exc_info=True)
                booking_result = {
                    "reply": "We couldn't complete your booking right now. Please try again shortly.",
                    "pending_booking": None,
                    "metadata": {
                        "rag_used": False,
                        "workspace_tools_used": ["Google Calendar", "Google Sheets", "Gmail"],
                        "tools_used": ["book_appointment_pipeline"],
                        "retrieved_chunks": [],
                        "execution_status": {
                            "Calendar": "Failed",
                            "Sheets": "Not Run",
                            "Gmail": "Not Run",
                        },
                    },
                }

        st.session_state.pending_booking = None
        st.session_state.messages.append({
            "role": "assistant",
            "content": booking_result["reply"],
            "metadata": booking_result.get("metadata", {}),
        })
        st.rerun()

    if col_cancel.button("Cancel / Edit", use_container_width=True, key="cancel_booking_btn"):
        st.session_state.pending_booking = None
        st.session_state.messages.append({
            "role": "assistant",
            "content": "Booking cancelled. Let me know which details you'd like to update (name, email, service, date, or time).",
            "metadata": {
                "rag_used": False,
                "workspace_tools_used": [],
                "tools_used": [],
                "retrieved_chunks": [],
                "execution_status": {"Booking Confirmation": "Cancelled by User"},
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

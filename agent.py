import json
import logging
import time
from datetime import datetime
from openai import (
    OpenAI,
    APIError,
    APIConnectionError,
    RateLimitError,
    APIStatusError,
)

from config import (
    GROQ_API_KEY,
    GROQ_MODEL,
    OPENROUTER_API_KEY,
    OPENROUTER_MODEL,
    TIMEZONE,
    LOCAL_TZ,
)
from rag_engine import search_clinic_knowledge_base
from google_services import (
    get_available_slots,
    book_appointment_pipeline,
    lookup_appointments_by_email,
    cancel_appointment_pipeline,
    reschedule_appointment_pipeline,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
MAX_HISTORY_TURNS = 8
LLM_MAX_TOKENS = 450
LLM_TEMPERATURE = 0.2

groq_client = (
    OpenAI(
        base_url=GROQ_BASE_URL,
        api_key=GROQ_API_KEY,
        timeout=20.0,
        max_retries=0 if OPENROUTER_API_KEY else 1,
    )
    if GROQ_API_KEY
    else None
)

openrouter_client = (
    OpenAI(
        base_url=OPENROUTER_BASE_URL,
        api_key=OPENROUTER_API_KEY,
        timeout=30.0,
        max_retries=1,
    )
    if OPENROUTER_API_KEY
    else None
)

client = groq_client or openrouter_client


def _call_llm_with_fallback(messages: list, use_groq: bool) -> tuple[object, str, bool]:
    """Calls Groq first when available and automatically falls back to OpenRouter on failure."""
    if use_groq and groq_client is not None:
        try:
            response = groq_client.chat.completions.create(
                model=GROQ_MODEL,
                messages=messages,
                tools=TOOLS,
                tool_choice="auto",
                max_tokens=LLM_MAX_TOKENS,
                temperature=LLM_TEMPERATURE,
            )
            return response, "groq", True
        except (RateLimitError, APIConnectionError, APIStatusError, APIError, Exception) as e:
            if openrouter_client is None:
                raise
            logger.warning(
                "Groq call failed (%s: %s); falling back to OpenRouter.",
                type(e).__name__,
                e,
            )

    if openrouter_client is None:
        raise RuntimeError("No LLM client configured.")

    response = openrouter_client.chat.completions.create(
        model=OPENROUTER_MODEL,
        messages=messages,
        tools=TOOLS,
        tool_choice="auto",
        max_tokens=LLM_MAX_TOKENS,
        temperature=LLM_TEMPERATURE,
    )
    return response, "openrouter", False

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_clinic_knowledge_base",
            "description": "Search the clinic RAG knowledge base for business info, timings, services, pricing, location, and policies/FAQs.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "The question or search topic (e.g., 'services and prices', 'cancellation policy', 'clinic timings').",
                    }
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_available_slots",
            "description": "Check Google Calendar for available 1-hour appointment time slots on a specific date.",
            "parameters": {
                "type": "object",
                "properties": {
                    "date_str": {
                        "type": "string",
                        "description": "The date to check in YYYY-MM-DD format (e.g., '2026-11-05').",
                    }
                },
                "required": ["date_str"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "prepare_booking_confirmation",
            "description": "Stage an appointment booking for user review and explicit confirmation ONLY AFTER collecting customer_name, email, service, date_str (YYYY-MM-DD), and time_str (HH:MM 24-hour) and verifying slot availability.",
            "parameters": {
                "type": "object",
                "properties": {
                    "customer_name": {
                        "type": "string",
                        "description": "Full name of the customer.",
                    },
                    "email": {
                        "type": "string",
                        "description": "Email address of the customer for calendar invite and Gmail confirmation.",
                    },
                    "service": {
                        "type": "string",
                        "description": "Name of the clinic service being booked (e.g., 'Dental Checkup & Scaling', 'General Consultation').",
                    },
                    "date_str": {
                        "type": "string",
                        "description": "Appointment date in YYYY-MM-DD format.",
                    },
                    "time_str": {
                        "type": "string",
                        "description": "24-hour start time slot in HH:MM format (e.g., '10:00', '14:00').",
                    },
                },
                "required": [
                    "customer_name",
                    "email",
                    "service",
                    "date_str",
                    "time_str",
                ],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lookup_appointment",
            "description": "Look up active (Confirmed or Rescheduled) appointments for a patient by email address in Google Sheets. Execute immediately when the user provides their email to check, cancel, or reschedule.",
            "parameters": {
                "type": "object",
                "properties": {
                    "email": {
                        "type": "string",
                        "description": "Email address used when booking the appointment.",
                    }
                },
                "required": ["email"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "prepare_cancellation",
            "description": "Stage an appointment cancellation for explicit user confirmation. Does NOT cancel the appointment yet. Always call lookup_appointment first; the server automatically resolves the real event_id, row_index, and service from Google Sheets using email, date_str, and time_str.",
            "parameters": {
                "type": "object",
                "properties": {
                    "email": {
                        "type": "string",
                        "description": "Patient email address.",
                    },
                    "service": {
                        "type": "string",
                        "description": "Optional service name of the appointment being cancelled.",
                    },
                    "date_str": {
                        "type": "string",
                        "description": "Appointment date in YYYY-MM-DD format.",
                    },
                    "time_str": {
                        "type": "string",
                        "description": "Appointment time in 24-hour HH:MM format (e.g., '10:00', '14:00').",
                    },
                    "customer_name": {
                        "type": "string",
                        "description": "Optional patient full name from lookup_appointment.",
                    },
                },
                "required": [
                    "email",
                    "date_str",
                    "time_str",
                ],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "prepare_reschedule",
            "description": "Verify new slot availability and stage an appointment reschedule for explicit user confirmation. Does NOT reschedule yet. Always call lookup_appointment first; the server automatically resolves the real event_id, row_index, and service from Google Sheets using email, old_date, and old_time.",
            "parameters": {
                "type": "object",
                "properties": {
                    "email": {
                        "type": "string",
                        "description": "Patient email address.",
                    },
                    "service": {
                        "type": "string",
                        "description": "Optional service name of the appointment being rescheduled.",
                    },
                    "old_date": {
                        "type": "string",
                        "description": "Current appointment date in YYYY-MM-DD format.",
                    },
                    "old_time": {
                        "type": "string",
                        "description": "Current appointment time in 24-hour HH:MM format (e.g., '10:00', '14:00').",
                    },
                    "new_date": {
                        "type": "string",
                        "description": "Requested new appointment date in YYYY-MM-DD format.",
                    },
                    "new_time": {
                        "type": "string",
                        "description": "Requested new appointment start time in 24-hour HH:MM format.",
                    },
                    "customer_name": {
                        "type": "string",
                        "description": "Optional patient full name from lookup_appointment.",
                    },
                },
                "required": [
                    "email",
                    "old_date",
                    "old_time",
                    "new_date",
                    "new_time",
                ],
            },
        },
    },
]


def _append_unique(items: list, value: str):
    if value not in items:
        items.append(value)


def _validate_booking_details(fn_args: dict) -> tuple[dict | None, str | None]:
    """Validates all 5 required booking fields before staging a confirmation card."""
    required_fields = ["customer_name", "email", "service", "date_str", "time_str"]
    cleaned = {}

    for field in required_fields:
        value = str(fn_args.get(field) or "").strip()
        if not value:
            return None, f"Missing required booking field: {field}."
        cleaned[field] = value

    if "@" not in cleaned["email"] or "." not in cleaned["email"].split("@")[-1]:
        return None, "Please provide a valid email address."

    try:
        datetime.strptime(cleaned["date_str"], "%Y-%m-%d")
    except ValueError:
        return None, "Invalid date format. Use YYYY-MM-DD."

    try:
        datetime.strptime(cleaned["time_str"], "%H:%M")
    except ValueError:
        return None, "Invalid time format. Use 24-hour HH:MM format."

    cleaned["action_type"] = "book"
    return cleaned, None


def _validate_email(email: str) -> str | None:
    cleaned = str(email or "").strip()
    if not cleaned or "@" not in cleaned or "." not in cleaned.split("@")[-1]:
        return None
    return cleaned


def _validate_row_index(raw_value) -> int | None:
    if isinstance(raw_value, bool):
        return None
    try:
        value = int(raw_value)
    except (TypeError, ValueError):
        return None
    return value if value >= 2 else None


def _normalize_date_str(date_val: str) -> str | None:
    """Normalizes common date formats to canonical YYYY-MM-DD."""
    cleaned = str(date_val or "").strip()
    if not cleaned:
        return None
    for fmt in ("%Y-%m-%d", "%B %d, %Y", "%b %d, %Y", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(cleaned, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def _normalize_time_str(time_val: str) -> str | None:
    """Normalizes common 12-hour and 24-hour time formats to canonical HH:MM."""
    cleaned = " ".join(str(time_val or "").strip().split()).upper()
    if not cleaned:
        return None
    for fmt in (
        "%H:%M",
        "%H:%M:%S",
        "%I:%M %p",
        "%I:%M:%S %p",
        "%I:%M%p",
        "%I:%M:%S%p",
        "%I %p",
        "%I%p",
    ):
        try:
            return datetime.strptime(cleaned, fmt).strftime("%H:%M")
        except ValueError:
            continue
    return None


def _resolve_appointment_from_sheets(
    email: str, target_date: str, target_time: str
) -> tuple[dict | None, str | None]:
    """Resolves real event_id, row_index, service, and customer_name from Google Sheets."""
    norm_target_date = _normalize_date_str(target_date)
    norm_target_time = _normalize_time_str(target_time)
    if not norm_target_date or not norm_target_time:
        return None, "Invalid date or time format. Use YYYY-MM-DD and HH:MM."

    appointments = lookup_appointments_by_email(email)
    if not appointments:
        return None, f"No active appointments were found for {email}."

    matched = None
    for appt in appointments:
        appt_date = _normalize_date_str(appt.get("date", ""))
        appt_time = _normalize_time_str(appt.get("time", ""))
        if appt_date == norm_target_date and appt_time == norm_target_time:
            matched = appt
            break

    if matched is None:
        summary = "; ".join(
            f"{a.get('date', '')} at {a.get('time', '')} ({a.get('service', '')})"
            for a in appointments
        )
        return (
            None,
            (
                f"No active appointment found for {email} on {norm_target_date} at {norm_target_time}. "
                f"Active appointments on file: {summary}."
            ),
        )

    event_id = str(matched.get("event_id") or "").strip()
    if not event_id:
        return (
            None,
            "This booking does not have a linked Google Calendar event ID and cannot be modified automatically. Please ask the user to contact clinic reception.",
        )

    row_index = _validate_row_index(matched.get("row_index"))
    if row_index is None:
        return (
            None,
            "The matched appointment record has an invalid row index in Google Sheets.",
        )

    return {
        "event_id": event_id,
        "row_index": row_index,
        "service": str(matched.get("service") or "").strip(),
        "customer_name": str(matched.get("customer_name") or "").strip(),
        "email": str(matched.get("email") or email).strip(),
        "date": norm_target_date,
        "time": norm_target_time,
    }, None


def _validate_cancellation_details(fn_args: dict) -> tuple[dict | None, str | None]:
    """Validates cancellation details before server-side lookup and staging."""
    email = _validate_email(fn_args.get("email", ""))
    if not email:
        return None, "Please provide a valid email address."

    date_str = _normalize_date_str(fn_args.get("date_str") or "")
    if not date_str:
        return None, "Invalid date format. Use YYYY-MM-DD."

    time_str = _normalize_time_str(fn_args.get("time_str") or "")
    if not time_str:
        return None, "Invalid time format. Use 24-hour HH:MM format."

    service = str(fn_args.get("service") or "").strip()
    customer_name = str(fn_args.get("customer_name") or "").strip()

    return {
        "email": email,
        "service": service,
        "date_str": date_str,
        "time_str": time_str,
        "customer_name": customer_name,
    }, None


def _validate_reschedule_details(fn_args: dict) -> tuple[dict | None, str | None]:
    """Validates reschedule details before server-side lookup, availability check, and staging."""
    email = _validate_email(fn_args.get("email", ""))
    if not email:
        return None, "Please provide a valid email address."

    old_date = _normalize_date_str(fn_args.get("old_date") or "")
    if not old_date:
        return None, "Invalid old_date format. Use YYYY-MM-DD."

    new_date = _normalize_date_str(fn_args.get("new_date") or "")
    if not new_date:
        return None, "Invalid new_date format. Use YYYY-MM-DD."

    old_time = _normalize_time_str(fn_args.get("old_time") or "")
    if not old_time:
        return None, "Invalid old_time format. Use 24-hour HH:MM format."

    new_time = _normalize_time_str(fn_args.get("new_time") or "")
    if not new_time:
        return None, "Invalid new_time format. Use 24-hour HH:MM format."

    if (new_date, new_time) == (old_date, old_time):
        return None, "The requested new date and time match the current appointment slot. Please pick a different time."

    service = str(fn_args.get("service") or "").strip()
    customer_name = str(fn_args.get("customer_name") or "").strip()

    return {
        "email": email,
        "service": service,
        "old_date": old_date,
        "old_time": old_time,
        "new_date": new_date,
        "new_time": new_time,
        "customer_name": customer_name,
    }, None


def chat_with_assistant(user_message: str, history: list) -> dict:
    """Runs the LLM tool loop and returns a structured reply, optional pending booking, and metadata."""
    start_time = time.perf_counter()
    use_groq = groq_client is not None
    active_provider = "groq" if use_groq else ("openrouter" if openrouter_client is not None else "none")
    today_str = datetime.now(LOCAL_TZ).strftime("%A, %Y-%m-%d")

    metadata = {
        "rag_used": False,
        "retrieval_mode": None,
        "retrieval_results": [],
        "workspace_tools_used": [],
        "tools_used": [],
        "retrieved_chunks": [],
        "execution_status": {},
    }

    system_prompt = (
        f"You are the AI Appointment Booking Assistant for CarePlus Medical & Dental Clinic.\n"
        f"Current Date: {today_str} (Timezone: {TIMEZONE}).\n\n"
        f"Follow these rules strictly:\n"
        f"1. For any question about clinic services, prices, timings, location, or policies, ALWAYS call `search_clinic_knowledge_base` first.\n"
        f"2. BOOKING: Collect 4 pieces of information: (a) Full Name, (b) Email Address, (c) Service Type, and (d) Preferred Date/Time. "
        f"Once a date is given, call `get_available_slots(date_str)` to verify real-time availability, present free slots, "
        f"and once all 5 fields (customer_name, email, service, date_str YYYY-MM-DD, time_str HH:MM 24-hour) are collected and available, "
        f"call `prepare_booking_confirmation`.\n"
        f"3. LOOKUP: When a user wants to view, check, cancel, or reschedule an existing appointment, ask for their email address if not provided. "
        f"Once they provide their email, call `lookup_appointment(email)` immediately.\n"
        f"4. Always call `lookup_appointment` to verify the appointment's exact date and time before calling `prepare_cancellation` or `prepare_reschedule` (the server resolves internal IDs directly from Google Sheets). "
        f"If the user has multiple active appointments, list them clearly and ask which one they want to cancel or reschedule.\n"
        f"5. CANCELLATION: Once the user identifies the appointment to cancel, call `prepare_cancellation` with the exact details from `lookup_appointment`. "
        f"NEVER claim an appointment is cancelled before the user explicitly clicks 'Confirm Cancellation'.\n"
        f"6. RESCHEDULING: Once the user identifies the appointment and desired new date, call `get_available_slots(new_date)` to show open slots. "
        f"Once they select a new time slot, call `prepare_reschedule` (which re-verifies slot availability and stages a confirmation card). "
        f"NEVER claim an appointment is rescheduled before the user explicitly clicks 'Confirm Reschedule'.\n"
        f"7. NEVER claim an appointment is booked, cancelled, or rescheduled before the user clicks the confirmation button on the card.\n"
        f"8. Keep responses concise, friendly, and clear."
    )

    messages = [{"role": "system", "content": system_prompt}]

    # Keep only the most recent turns to minimize input tokens and latency.
    recent_history = (history or [])[-MAX_HISTORY_TURNS:]

    # Support both dictionary and tuple history formats
    for turn in recent_history:
        if isinstance(turn, dict):
            content_val = turn.get("content", "")
            if isinstance(content_val, list):
                content_val = " ".join(
                    [b.get("text", "") if isinstance(b, dict) else str(b) for b in content_val]
                )
            messages.append({"role": turn["role"], "content": str(content_val)})
        elif isinstance(turn, (list, tuple)) and len(turn) == 2:
            if turn[0]:
                messages.append({"role": "user", "content": str(turn[0])})
            if turn[1]:
                messages.append({"role": "assistant", "content": str(turn[1])})

    messages.append({"role": "user", "content": user_message})

    try:
        for _ in range(6):
            try:
                response, active_provider, use_groq = _call_llm_with_fallback(
                    messages, use_groq
                )
            except RateLimitError as e:
                logger.warning("LLM rate limit reached (provider=%s): %s", active_provider, e)
                metadata["execution_status"]["LLM"] = "Failed (Rate Limit)"
                return {
                    "reply": "Our AI assistant is experiencing high demand right now. Please wait a few seconds and try again.",
                    "pending_action": None,
                    "pending_booking": None,
                    "metadata": metadata,
                }
            except (APIConnectionError, APIStatusError, APIError, Exception) as e:
                logger.error("LLM call failed (provider=%s): %s", active_provider, e, exc_info=True)
                metadata["execution_status"]["LLM"] = "Failed"
                return {
                    "reply": "I'm having trouble connecting to the AI service right now. Please try again in a moment.",
                    "pending_action": None,
                    "pending_booking": None,
                    "metadata": metadata,
                }

            assistant_msg = response.choices[0].message

            if not assistant_msg.tool_calls:
                return {
                    "reply": assistant_msg.content or "How else can I assist you today?",
                    "pending_action": None,
                    "pending_booking": None,
                    "metadata": metadata,
                }

            messages.append({
                "role": "assistant",
                "content": assistant_msg.content,
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments or "{}",
                        },
                    }
                    for tc in assistant_msg.tool_calls
                ],
            })

            for tool_call in assistant_msg.tool_calls:
                fn_name = tool_call.function.name
                try:
                    fn_args = json.loads(tool_call.function.arguments or "{}")
                except (json.JSONDecodeError, TypeError) as e:
                    logger.warning("Invalid JSON arguments for tool '%s': %s", fn_name, e)
                    fn_args = {}

                logger.info("Tool call: %s | args=%s", fn_name, fn_args)

                try:
                    if fn_name == "search_clinic_knowledge_base":
                        rag_result = search_clinic_knowledge_base(fn_args.get("query", ""))
                        retrieval_mode = rag_result.get("retrieval_mode", "hybrid")
                        tool_label = (
                            "Hybrid RAG (ChromaDB + BM25)"
                            if retrieval_mode == "hybrid"
                            else "ChromaDB RAG"
                        )
                        metadata["rag_used"] = True
                        metadata["retrieval_mode"] = retrieval_mode
                        _append_unique(metadata["tools_used"], tool_label)
                        for chunk in rag_result.get("chunks", []):
                            _append_unique(metadata["retrieved_chunks"], chunk)
                        existing_texts = {
                            item.get("text")
                            for item in metadata["retrieval_results"]
                            if isinstance(item, dict)
                        }
                        for item in rag_result.get("results", []):
                            item_text = item.get("text")
                            if item_text not in existing_texts:
                                metadata["retrieval_results"].append(item)
                                existing_texts.add(item_text)
                        metadata["execution_status"][tool_label] = rag_result.get("status", "Failed")
                        tool_output = rag_result.get("text", "")

                    elif fn_name == "get_available_slots":
                        slot_result = get_available_slots(fn_args.get("date_str", ""))
                        _append_unique(metadata["workspace_tools_used"], "Google Calendar (Availability)")
                        _append_unique(metadata["tools_used"], "get_available_slots")
                        metadata["execution_status"]["Calendar (Availability)"] = (
                            "Success" if slot_result.get("status") == "success" else "Failed"
                        )
                        tool_output = json.dumps(slot_result)

                    elif fn_name == "lookup_appointment":
                        email = _validate_email(fn_args.get("email", ""))
                        if not email:
                            tool_output = json.dumps({
                                "status": "error",
                                "message": "Please provide a valid email address.",
                            })
                        else:
                            appointments = lookup_appointments_by_email(email)
                            _append_unique(metadata["workspace_tools_used"], "Google Sheets (Lookup)")
                            _append_unique(metadata["tools_used"], "lookup_appointment")
                            metadata["execution_status"]["Sheets (Lookup)"] = "Success"
                            tool_output = json.dumps({
                                "status": "success",
                                "count": len(appointments),
                                "appointments": appointments,
                            })

                    elif fn_name == "prepare_booking_confirmation":
                        cleaned, validation_error = _validate_booking_details(fn_args)
                        if validation_error:
                            logger.warning("Booking staging validation failed: %s", validation_error)
                            tool_output = json.dumps({"status": "error", "message": validation_error})
                        else:
                            _append_unique(metadata["tools_used"], "prepare_booking_confirmation")
                            metadata["execution_status"]["Booking Confirmation"] = "Awaiting User Confirmation"
                            logger.info(
                                "Staged pending booking for %s on %s at %s",
                                cleaned["customer_name"],
                                cleaned["date_str"],
                                cleaned["time_str"],
                            )
                            return {
                                "reply": (
                                    "I have prepared your appointment details. Please review the confirmation card below "
                                    "and click **Confirm Booking** to finalize your appointment, or **Cancel / Edit** to make changes."
                                ),
                                "pending_action": cleaned,
                                "pending_booking": cleaned,
                                "metadata": metadata,
                            }

                    elif fn_name == "prepare_cancellation":
                        cleaned, validation_error = _validate_cancellation_details(fn_args)
                        if validation_error:
                            logger.warning("Cancellation staging validation failed: %s", validation_error)
                            tool_output = json.dumps({"status": "error", "message": validation_error})
                        else:
                            resolved, resolve_error = _resolve_appointment_from_sheets(
                                cleaned["email"],
                                cleaned["date_str"],
                                cleaned["time_str"],
                            )
                            _append_unique(metadata["workspace_tools_used"], "Google Sheets (Lookup)")
                            if resolve_error:
                                metadata["execution_status"]["Sheets (Lookup)"] = "Not Found"
                                logger.warning("Cancellation lookup resolution failed: %s", resolve_error)
                                tool_output = json.dumps({"status": "error", "message": resolve_error})
                            else:
                                metadata["execution_status"]["Sheets (Lookup)"] = "Success"
                                pending_action = {
                                    "action_type": "cancel",
                                    "customer_name": resolved["customer_name"] or cleaned["customer_name"],
                                    "email": resolved["email"],
                                    "event_id": resolved["event_id"],
                                    "row_index": resolved["row_index"],
                                    "service": resolved["service"] or cleaned["service"],
                                    "date_str": resolved["date"],
                                    "time_str": resolved["time"],
                                }
                                _append_unique(metadata["tools_used"], "prepare_cancellation")
                                metadata["execution_status"]["Cancellation Confirmation"] = "Awaiting User Confirmation"
                                logger.info(
                                    "Staged pending cancellation for %s (event_id=%s, row=%d)",
                                    pending_action["email"],
                                    pending_action["event_id"],
                                    pending_action["row_index"],
                                )
                                return {
                                    "reply": (
                                        "I have prepared the cancellation request below. Please review the details and click "
                                        "**Confirm Cancellation** to proceed, or **Cancel / Abort** to keep your appointment."
                                    ),
                                    "pending_action": pending_action,
                                    "pending_booking": None,
                                    "metadata": metadata,
                                }

                    elif fn_name == "prepare_reschedule":
                        cleaned, validation_error = _validate_reschedule_details(fn_args)
                        if validation_error:
                            logger.warning("Reschedule staging validation failed: %s", validation_error)
                            tool_output = json.dumps({"status": "error", "message": validation_error})
                        else:
                            resolved, resolve_error = _resolve_appointment_from_sheets(
                                cleaned["email"],
                                cleaned["old_date"],
                                cleaned["old_time"],
                            )
                            _append_unique(metadata["workspace_tools_used"], "Google Sheets (Lookup)")
                            if resolve_error:
                                metadata["execution_status"]["Sheets (Lookup)"] = "Not Found"
                                logger.warning("Reschedule lookup resolution failed: %s", resolve_error)
                                tool_output = json.dumps({"status": "error", "message": resolve_error})
                            else:
                                metadata["execution_status"]["Sheets (Lookup)"] = "Success"
                                slot_check = get_available_slots(cleaned["new_date"])
                                _append_unique(metadata["workspace_tools_used"], "Google Calendar (Availability)")
                                _append_unique(metadata["tools_used"], "prepare_reschedule")
                                if slot_check.get("status") != "success":
                                    metadata["execution_status"]["Calendar (Availability)"] = "Failed"
                                    tool_output = json.dumps({
                                        "status": "error",
                                        "message": slot_check.get(
                                            "message",
                                            "Unable to verify availability for the requested slot right now.",
                                        ),
                                    })
                                elif cleaned["new_time"] not in slot_check.get("slots", []):
                                    metadata["execution_status"]["Calendar (Availability)"] = "Slot Unavailable"
                                    tool_output = json.dumps({
                                        "status": "error",
                                        "message": (
                                            f"The {cleaned['new_time']} slot on {cleaned['new_date']} is not available."
                                        ),
                                        "available_slots": slot_check.get("slots", []),
                                    })
                                else:
                                    pending_action = {
                                        "action_type": "reschedule",
                                        "customer_name": resolved["customer_name"] or cleaned["customer_name"],
                                        "email": resolved["email"],
                                        "event_id": resolved["event_id"],
                                        "row_index": resolved["row_index"],
                                        "service": resolved["service"] or cleaned["service"],
                                        "old_date": resolved["date"],
                                        "old_time": resolved["time"],
                                        "new_date": cleaned["new_date"],
                                        "new_time": cleaned["new_time"],
                                    }
                                    metadata["execution_status"]["Calendar (Availability)"] = "Success"
                                    metadata["execution_status"]["Reschedule Confirmation"] = "Awaiting User Confirmation"
                                    logger.info(
                                        "Staged pending reschedule for %s (event_id=%s, row=%d -> %s %s)",
                                        pending_action["email"],
                                        pending_action["event_id"],
                                        pending_action["row_index"],
                                        pending_action["new_date"],
                                        pending_action["new_time"],
                                    )
                                    return {
                                        "reply": (
                                            "The requested new slot is available! Please review the reschedule confirmation card below "
                                            "and click **Confirm Reschedule** to update your appointment, or **Cancel / Abort** to keep your current slot."
                                        ),
                                        "pending_action": pending_action,
                                        "pending_booking": None,
                                        "metadata": metadata,
                                    }
                    else:
                        logger.warning("LLM requested unknown tool: %s", fn_name)
                        tool_output = json.dumps({"error": f"Unknown tool: {fn_name}"})
                except Exception as e:
                    logger.error("Unexpected error running tool '%s': %s", fn_name, e, exc_info=True)
                    tool_output = json.dumps({"error": "The requested tool encountered an unexpected error."})

                messages.append({
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "name": fn_name,
                    "content": str(tool_output),
                })

        return {
            "reply": "I completed the checks, please let me know how you'd like to proceed!",
            "pending_action": None,
            "pending_booking": None,
            "metadata": metadata,
        }
    finally:
        elapsed_ms = int(round((time.perf_counter() - start_time) * 1000))
        logger.info("Response generated in %d ms (provider=%s)", elapsed_ms, active_provider)


def execute_confirmed_booking(booking_details: dict) -> dict:
    """Executes the Google Workspace booking pipeline ONLY after explicit user confirmation."""
    metadata = {
        "rag_used": False,
        "workspace_tools_used": ["Google Calendar", "Google Sheets", "Gmail"],
        "tools_used": ["book_appointment_pipeline"],
        "retrieved_chunks": [],
        "execution_status": {},
    }

    try:
        result = book_appointment_pipeline(
            customer_name=booking_details["customer_name"],
            email=booking_details["email"],
            service=booking_details["service"],
            date_str=booking_details["date_str"],
            time_str=booking_details["time_str"],
        )
    except Exception as e:
        logger.error("Confirmed booking pipeline failed unexpectedly: %s", e, exc_info=True)
        metadata["execution_status"] = {
            "Calendar": "Failed",
            "Sheets": "Not Run",
            "Gmail": "Not Run",
        }
        return {
            "reply": "We ran into an unexpected issue while finalizing your booking. Please try again in a moment.",
            "pending_action": None,
            "pending_booking": None,
            "metadata": metadata,
        }

    metadata["execution_status"] = result.get("execution_status", {})
    status = result.get("status")
    cal_link = result.get("calendar_link")

    if status in ("success", "partial_success"):
        lines = [
            f"✅ **{result.get('message')}**",
            "",
            f"- **Patient:** {booking_details['customer_name']}",
            f"- **Email:** {booking_details['email']}",
            f"- **Service:** {booking_details['service']}",
            f"- **Date & Time:** {booking_details['date_str']} at {booking_details['time_str']}",
        ]
        if cal_link:
            lines.append(f"- **Google Calendar Event:** [View Appointment]({cal_link})")
        if status == "partial_success":
            lines.append("")
            lines.append(
                "_Your slot is reserved on Google Calendar. You can inspect step-by-step API status below._"
            )
        reply = "\n".join(lines)
    else:
        reply = f"⚠️ {result.get('message', 'Unable to complete your booking right now. Please try again.')}"

    return {
        "reply": reply,
        "pending_action": None,
        "pending_booking": None,
        "metadata": metadata,
    }


def execute_confirmed_cancellation(cancel_details: dict) -> dict:
    """Executes the Google Workspace cancellation pipeline ONLY after explicit user confirmation."""
    metadata = {
        "rag_used": False,
        "workspace_tools_used": ["Google Calendar", "Google Sheets", "Gmail"],
        "tools_used": ["cancel_appointment_pipeline"],
        "retrieved_chunks": [],
        "execution_status": {},
    }

    try:
        result = cancel_appointment_pipeline(
            email=cancel_details["email"],
            event_id=cancel_details["event_id"],
            row_index=cancel_details["row_index"],
            customer_name=cancel_details.get("customer_name", ""),
            service=cancel_details.get("service", ""),
            date_str=cancel_details.get("date_str", ""),
            time_str=cancel_details.get("time_str", ""),
        )
    except Exception as e:
        logger.error("Confirmed cancellation pipeline failed unexpectedly: %s", e, exc_info=True)
        metadata["execution_status"] = {
            "Calendar": "Failed",
            "Sheets": "Not Run",
            "Gmail": "Not Run",
        }
        return {
            "reply": "We ran into an unexpected issue while cancelling your appointment. Please try again in a moment.",
            "pending_action": None,
            "pending_booking": None,
            "metadata": metadata,
        }

    metadata["execution_status"] = result.get("execution_status", {})
    status = result.get("status")

    if status in ("success", "partial_success"):
        lines = [
            f"✅ **{result.get('message')}**",
            "",
            f"- **Email:** {cancel_details['email']}",
        ]
        if cancel_details.get("service"):
            lines.append(f"- **Service:** {cancel_details['service']}")
        if cancel_details.get("date_str") or cancel_details.get("time_str"):
            lines.append(
                f"- **Cancelled Slot:** {cancel_details.get('date_str', '')} at {cancel_details.get('time_str', '')}"
            )
        if status == "partial_success":
            lines.append("")
            lines.append(
                "_Your Google Calendar event was removed. You can inspect step-by-step API status below._"
            )
        reply = "\n".join(lines)
    else:
        reply = f"⚠️ {result.get('message', 'Unable to cancel your appointment right now. Please try again.')}"

    return {
        "reply": reply,
        "pending_action": None,
        "pending_booking": None,
        "metadata": metadata,
    }


def execute_confirmed_reschedule(reschedule_details: dict) -> dict:
    """Executes the Google Workspace reschedule pipeline ONLY after explicit user confirmation."""
    metadata = {
        "rag_used": False,
        "workspace_tools_used": ["Google Calendar", "Google Sheets", "Gmail"],
        "tools_used": ["reschedule_appointment_pipeline"],
        "retrieved_chunks": [],
        "execution_status": {},
    }

    try:
        result = reschedule_appointment_pipeline(
            email=reschedule_details["email"],
            event_id=reschedule_details["event_id"],
            row_index=reschedule_details["row_index"],
            new_date=reschedule_details["new_date"],
            new_time=reschedule_details["new_time"],
            customer_name=reschedule_details.get("customer_name", ""),
            service=reschedule_details.get("service", ""),
            old_date=reschedule_details.get("old_date", ""),
            old_time=reschedule_details.get("old_time", ""),
        )
    except Exception as e:
        logger.error("Confirmed reschedule pipeline failed unexpectedly: %s", e, exc_info=True)
        metadata["execution_status"] = {
            "Calendar": "Failed",
            "Sheets": "Not Run",
            "Gmail": "Not Run",
        }
        return {
            "reply": "We ran into an unexpected issue while rescheduling your appointment. Please try again in a moment.",
            "pending_action": None,
            "pending_booking": None,
            "metadata": metadata,
        }

    metadata["execution_status"] = result.get("execution_status", {})
    status = result.get("status")
    cal_link = result.get("calendar_link")

    if status in ("success", "partial_success"):
        lines = [
            f"✅ **{result.get('message')}**",
            "",
            f"- **Email:** {reschedule_details['email']}",
        ]
        if reschedule_details.get("service"):
            lines.append(f"- **Service:** {reschedule_details['service']}")
        if reschedule_details.get("old_date") or reschedule_details.get("old_time"):
            lines.append(
                f"- **Previous Slot:** {reschedule_details.get('old_date', '')} at {reschedule_details.get('old_time', '')}"
            )
        lines.append(
            f"- **New Date & Time:** {reschedule_details['new_date']} at {reschedule_details['new_time']}"
        )
        if cal_link:
            lines.append(f"- **Google Calendar Event:** [View Updated Appointment]({cal_link})")
        if status == "partial_success":
            lines.append("")
            lines.append(
                "_Your slot is updated on Google Calendar. You can inspect step-by-step API status below._"
            )
        reply = "\n".join(lines)
    else:
        reply = f"⚠️ {result.get('message', 'Unable to reschedule your appointment right now. Please try again.')}"

    return {
        "reply": reply,
        "pending_action": None,
        "pending_booking": None,
        "metadata": metadata,
    }

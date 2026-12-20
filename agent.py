import json
import logging
from datetime import datetime
from openai import (
    OpenAI,
    APIError,
    APIConnectionError,
    RateLimitError,
    APIStatusError,
)

from config import OPENROUTER_API_KEY, OPENROUTER_MODEL, TIMEZONE, LOCAL_TZ
from rag_engine import search_clinic_knowledge_base
from google_services import get_available_slots, book_appointment_pipeline

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

client = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=OPENROUTER_API_KEY,
)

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

    return cleaned, None


def chat_with_assistant(user_message: str, history: list) -> dict:
    """Runs the LLM tool loop and returns a structured reply, optional pending booking, and metadata."""
    today_str = datetime.now(LOCAL_TZ).strftime("%A, %Y-%m-%d")

    metadata = {
        "rag_used": False,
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
        f"2. When a user wants to book an appointment, you MUST collect 4 pieces of information: "
        f"(a) Customer's Full Name, (b) Email Address, (c) Service Type, and (d) Preferred Date/Time.\n"
        f"3. Once the user provides a preferred date, call `get_available_slots(date_str)` to check real-time availability on Google Calendar.\n"
        f"4. Present the available time slots clearly and ask the user to select their slot (and provide any missing info like name or email).\n"
        f"5. Once you have all 5 fields (customer_name, email, service, date_str in YYYY-MM-DD, time_str in HH:MM 24-hour format) "
        f"and have verified slot availability, call `prepare_booking_confirmation` to present a confirmation card to the user.\n"
        f"6. NEVER tell the user that the appointment is already booked or confirmed before they explicitly click 'Confirm Booking'."
    )

    messages = [{"role": "system", "content": system_prompt}]

    # Support both dictionary and tuple history formats
    for turn in history:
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

    for _ in range(4):
        try:
            response = client.chat.completions.create(
                model=OPENROUTER_MODEL,
                messages=messages,
                tools=TOOLS,
                tool_choice="auto",
            )
        except RateLimitError as e:
            logger.warning("OpenRouter rate limit reached: %s", e)
            metadata["execution_status"]["LLM"] = "Failed (Rate Limit)"
            return {
                "reply": "Our AI assistant is experiencing high demand right now. Please wait a few seconds and try again.",
                "pending_booking": None,
                "metadata": metadata,
            }
        except (APIConnectionError, APIStatusError, APIError, Exception) as e:
            logger.error("LLM call failed: %s", e, exc_info=True)
            metadata["execution_status"]["LLM"] = "Failed"
            return {
                "reply": "I'm having trouble connecting to the AI service right now. Please try again in a moment.",
                "pending_booking": None,
                "metadata": metadata,
            }

        assistant_msg = response.choices[0].message

        if not assistant_msg.tool_calls:
            return {
                "reply": assistant_msg.content or "How else can I assist you today?",
                "pending_booking": None,
                "metadata": metadata,
            }

        messages.append(assistant_msg)

        for tool_call in assistant_msg.tool_calls:
            fn_name = tool_call.function.name
            try:
                fn_args = json.loads(tool_call.function.arguments)
            except json.JSONDecodeError as e:
                logger.warning("Invalid JSON arguments for tool '%s': %s", fn_name, e)
                fn_args = {}

            logger.info("Tool call: %s | args=%s", fn_name, fn_args)

            try:
                if fn_name == "search_clinic_knowledge_base":
                    rag_result = search_clinic_knowledge_base(fn_args.get("query", ""))
                    metadata["rag_used"] = True
                    _append_unique(metadata["tools_used"], "ChromaDB RAG")
                    for chunk in rag_result.get("chunks", []):
                        _append_unique(metadata["retrieved_chunks"], chunk)
                    metadata["execution_status"]["ChromaDB RAG"] = rag_result.get("status", "Failed")
                    tool_output = rag_result.get("text", "")

                elif fn_name == "get_available_slots":
                    slot_result = get_available_slots(fn_args.get("date_str", ""))
                    _append_unique(metadata["workspace_tools_used"], "Google Calendar (Availability)")
                    _append_unique(metadata["tools_used"], "get_available_slots")
                    metadata["execution_status"]["Calendar (Availability)"] = (
                        "Success" if slot_result.get("status") == "success" else "Failed"
                    )
                    tool_output = json.dumps(slot_result)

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
                            "pending_booking": cleaned,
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
        "pending_booking": None,
        "metadata": metadata,
    }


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
        "pending_booking": None,
        "metadata": metadata,
    }

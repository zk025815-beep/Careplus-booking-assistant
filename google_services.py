import os
import base64
import logging
from datetime import datetime, timedelta
from email.mime.text import MIMEText
import streamlit as st
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from config import (
    SCOPES,
    CREDENTIALS_FILE,
    TOKEN_FILE,
    SPREADSHEET_ID,
    TIMEZONE,
    LOCAL_TZ,
    BUSINESS_START_HOUR,
    BUSINESS_END_HOUR,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

_services = None


def init_google_services():
    """Authenticates via Streamlit Secrets / token.json (or local OAuth fallback) and returns clients."""
    # 1. Auto-create token.json from environment or Streamlit Secrets if running on Cloud
    if not os.path.exists(TOKEN_FILE):
        token_data = os.getenv("GOOGLE_TOKEN_JSON")
        if not token_data:
            try:
                token_data = st.secrets.get("GOOGLE_TOKEN_JSON")
            except Exception:
                token_data = None

        if token_data:
            with open(TOKEN_FILE, "w") as f:
                f.write(token_data.strip())

    # 2. Load credentials from token.json if available
    creds = None
    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    # 3. Refresh expired token or run local OAuth flow as fallback
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            with open(TOKEN_FILE, "w") as token_file:
                token_file.write(creds.to_json())
        elif os.path.exists(CREDENTIALS_FILE):
            flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
            creds = flow.run_local_server(port=0, prompt="consent")
            with open(TOKEN_FILE, "w") as token_file:
                token_file.write(creds.to_json())
        else:
            raise FileNotFoundError(
                "token.json not found. Add GOOGLE_TOKEN_JSON to Streamlit Cloud Secrets."
            )

    calendar_service = build("calendar", "v3", credentials=creds)
    sheets_service = build("sheets", "v4", credentials=creds)
    gmail_service = build("gmail", "v1", credentials=creds)
    logger.info("Google Workspace services initialized successfully.")
    return calendar_service, sheets_service, gmail_service


def get_google_services():
    """Lazily initializes and caches Google API clients so imports never crash the app."""
    global _services
    if _services is None:
        try:
            _services = init_google_services()
        except Exception as e:
            logger.error("Failed to initialize Google services: %s", e, exc_info=True)
            return None, None, None
    return _services


def get_available_slots(date_str: str) -> dict:
    """Checks Google Calendar for free 1-hour slots on a specific date (YYYY-MM-DD)."""
    try:
        target_date = datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError:
        logger.warning("Invalid date format received for availability check: '%s'", date_str)
        return {
            "status": "error",
            "slots": [],
            "message": "Invalid date format. Please use YYYY-MM-DD.",
        }

    calendar_service, _, _ = get_google_services()
    if calendar_service is None:
        return {
            "status": "error",
            "slots": [],
            "message": "Google Calendar is currently unavailable. Please try again later.",
        }

    try:
        day_start = LOCAL_TZ.localize(
            target_date.replace(hour=BUSINESS_START_HOUR, minute=0, second=0)
        )
        day_end = LOCAL_TZ.localize(
            target_date.replace(hour=BUSINESS_END_HOUR, minute=0, second=0)
        )

        body = {
            "timeMin": day_start.isoformat(),
            "timeMax": day_end.isoformat(),
            "timeZone": TIMEZONE,
            "items": [{"id": "primary"}],
        }
        events_result = calendar_service.freebusy().query(body=body).execute()
        busy_intervals = events_result["calendars"]["primary"]["busy"]

        available_slots = []
        current_slot = day_start

        while current_slot + timedelta(hours=1) <= day_end:
            slot_end = current_slot + timedelta(hours=1)
            is_conflict = False

            for busy in busy_intervals:
                busy_start = datetime.fromisoformat(
                    busy["start"].replace("Z", "+00:00")
                ).astimezone(LOCAL_TZ)
                busy_end = datetime.fromisoformat(
                    busy["end"].replace("Z", "+00:00")
                ).astimezone(LOCAL_TZ)

                if max(current_slot, busy_start) < min(slot_end, busy_end):
                    is_conflict = True
                    break

            if not is_conflict:
                available_slots.append(current_slot.strftime("%H:%M"))

            current_slot = slot_end

        logger.info("Found %d available slots on %s", len(available_slots), date_str)
        return {
            "status": "success",
            "slots": available_slots,
            "message": "Availability retrieved.",
        }
    except (HttpError, Exception) as e:
        logger.error(
            "Google Calendar availability lookup failed for %s: %s",
            date_str,
            e,
            exc_info=True,
        )
        return {
            "status": "error",
            "slots": [],
            "message": "Unable to check Google Calendar availability right now. Please try again shortly.",
        }


def create_calendar_event(
    customer_name: str, email: str, service: str, date_str: str, time_str: str
) -> str:
    """Creates a real 1-hour appointment on Google Calendar."""
    calendar_service, _, _ = get_google_services()
    if calendar_service is None:
        raise RuntimeError("Google Calendar service is not initialized.")

    start_dt = LOCAL_TZ.localize(
        datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M")
    )
    end_dt = start_dt + timedelta(hours=1)

    event_body = {
        "summary": f"{service} - {customer_name}",
        "description": (
            f"Booked via AI Assistant.\nCustomer: {customer_name}\n"
            f"Email: {email}\nService: {service}"
        ),
        "start": {"dateTime": start_dt.isoformat(), "timeZone": TIMEZONE},
        "end": {"dateTime": end_dt.isoformat(), "timeZone": TIMEZONE},
        "attendees": [{"email": email}],
    }

    event = (
        calendar_service.events()
        .insert(calendarId="primary", body=event_body)
        .execute()
    )
    cal_link = event.get("htmlLink")
    logger.info("Created Google Calendar event for %s on %s at %s", customer_name, date_str, time_str)
    return cal_link


def save_to_google_sheets(
    customer_name: str, email: str, service: str, date_str: str, time_str: str
):
    """Appends a new booking record into the Google Sheet."""
    _, sheets_service, _ = get_google_services()
    if sheets_service is None:
        raise RuntimeError("Google Sheets service is not initialized.")

    timestamp = datetime.now(LOCAL_TZ).strftime("%Y-%m-%d %H:%M:%S")
    row_values = [[
        timestamp,
        customer_name,
        email,
        service,
        date_str,
        time_str,
        "Confirmed",
    ]]

    sheets_service.spreadsheets().values().append(
        spreadsheetId=SPREADSHEET_ID,
        range="A:G",
        valueInputOption="USER_ENTERED",
        body={"values": row_values},
    ).execute()
    logger.info("Saved booking to Google Sheets for %s (%s %s)", customer_name, date_str, time_str)


def send_confirmation_email(
    customer_name: str,
    email: str,
    service: str,
    date_str: str,
    time_str: str,
    cal_link: str,
):
    """Sends a real confirmation email to the customer using the Gmail API."""
    _, _, gmail_service = get_google_services()
    if gmail_service is None:
        raise RuntimeError("Gmail service is not initialized.")

    subject = f"Appointment Confirmed: {service} on {date_str}"
    body_text = (
        f"Hello {customer_name},\n\n"
        f"Your appointment has been successfully booked!\n\n"
        f"Details:\n"
        f"- Service: {service}\n"
        f"- Date: {date_str}\n"
        f"- Time: {time_str} ({TIMEZONE})\n"
        f"- Calendar Link: {cal_link}\n\n"
        f"Thank you for choosing CarePlus Medical & Dental Clinic!\n"
        f"Best regards,\nAI Booking Assistant"
    )

    message = MIMEText(body_text)
    message["to"] = email
    message["subject"] = subject

    raw_message = base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")
    gmail_service.users().messages().send(
        userId="me", body={"raw": raw_message}
    ).execute()
    logger.info("Sent confirmation email to %s", email)


def book_appointment_pipeline(
    customer_name: str, email: str, service: str, date_str: str, time_str: str
) -> dict:
    """Re-verifies slot availability, creates Calendar event, logs to Sheet, and sends Gmail."""
    execution_status = {
        "Calendar": "Not Run",
        "Sheets": "Not Run",
        "Gmail": "Not Run",
    }

    # Step 1: Re-check slot availability right before booking to avoid race conditions
    slot_check = get_available_slots(date_str)
    if slot_check["status"] != "success":
        execution_status["Calendar"] = "Failed"
        return {
            "status": "error",
            "message": slot_check["message"],
            "calendar_link": None,
            "execution_status": execution_status,
        }

    if time_str not in slot_check["slots"]:
        logger.warning("Slot %s on %s is no longer available.", time_str, date_str)
        execution_status["Calendar"] = "Failed (Slot Unavailable)"
        available_text = ", ".join(slot_check["slots"]) or "None"
        return {
            "status": "error",
            "message": (
                f"Sorry, the {time_str} slot on {date_str} is no longer available. "
                f"Available slots: {available_text}."
            ),
            "calendar_link": None,
            "execution_status": execution_status,
        }

    # Step 2: Create Google Calendar event (critical step)
    try:
        cal_link = create_calendar_event(
            customer_name, email, service, date_str, time_str
        )
        execution_status["Calendar"] = "Success"
    except (HttpError, ValueError, Exception) as e:
        logger.error("Google Calendar event creation failed: %s", e, exc_info=True)
        execution_status["Calendar"] = "Failed"
        return {
            "status": "error",
            "message": "We couldn't create your calendar appointment right now. Please try again in a moment.",
            "calendar_link": None,
            "execution_status": execution_status,
        }

    # Step 3: Log booking in Google Sheets (non-blocking on failure)
    try:
        save_to_google_sheets(customer_name, email, service, date_str, time_str)
        execution_status["Sheets"] = "Success"
    except (HttpError, Exception) as e:
        logger.error("Google Sheets logging failed: %s", e, exc_info=True)
        execution_status["Sheets"] = "Failed"

    # Step 4: Send confirmation email via Gmail (non-blocking on failure)
    try:
        send_confirmation_email(
            customer_name, email, service, date_str, time_str, cal_link
        )
        execution_status["Gmail"] = "Success"
    except (HttpError, Exception) as e:
        logger.error("Gmail confirmation email failed: %s", e, exc_info=True)
        execution_status["Gmail"] = "Failed"

    failed_steps = [
        name for name, status in execution_status.items() if status != "Success"
    ]
    if not failed_steps:
        final_status = "success"
        message = f"Appointment confirmed for {customer_name} on {date_str} at {time_str}."
    else:
        final_status = "partial_success"
        message = (
            f"Appointment confirmed on Google Calendar for {customer_name} on {date_str} at {time_str}, "
            f"but the following follow-up step(s) encountered an issue: {', '.join(failed_steps)}. "
            "Our clinic team has been alerted."
        )

    return {
        "status": final_status,
        "message": message,
        "calendar_link": cal_link,
        "execution_status": execution_status,
    }

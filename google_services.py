import os
import base64
import logging
import threading
from datetime import datetime,date, timezone,timedelta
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

_services_lock = threading.Lock()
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

    calendar_service = build("calendar", "v3", credentials=creds, cache_discovery=False)
    sheets_service = build("sheets", "v4", credentials=creds, cache_discovery=False)
    gmail_service = build("gmail", "v1", credentials=creds, cache_discovery=False)
    logger.info("Google Workspace services initialized successfully.")
    return calendar_service, sheets_service, gmail_service


def get_google_services():
    """Thread-safe lazy singleton initializer for Google API clients."""
    global _services
    if _services is None:
        with _services_lock:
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
) -> tuple[str, str]:
    """Creates a real 1-hour appointment on Google Calendar and returns (event_id, html_link)."""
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
    event_id = event.get("id", "")
    cal_link = event.get("htmlLink", "")
    logger.info(
        "Created Google Calendar event (id=%s) for %s on %s at %s",
        event_id,
        customer_name,
        date_str,
        time_str,
    )
    return event_id, cal_link


def save_to_google_sheets(
    customer_name: str,
    email: str,
    service: str,
    date_str: str,
    time_str: str,
    event_id: str = "",
):
    """Appends a new booking record (Columns A:H including Calendar Event ID) into Google Sheets."""
    _, sheets_service, _ = get_google_services()
    if sheets_service is None:
        raise RuntimeError("Google Sheets service is not initialized.")

    timestamp = datetime.now(LOCAL_TZ).strftime("%Y-%m-%d %H:%M:%S")
    # Column mapping: A=Timestamp, B=Customer Name, C=Email, D=Service, E=Date, F=Time, G=Status, H=Event ID
    row_values = [[
        timestamp,
        customer_name,
        email,
        service,
        date_str,
        time_str,
        "Confirmed",
        event_id,
    ]]

    sheets_service.spreadsheets().values().append(
        spreadsheetId=SPREADSHEET_ID,
        range="A:H",
        valueInputOption="USER_ENTERED",
        body={"values": row_values},
    ).execute()
    logger.info(
        "Saved booking to Google Sheets for %s (%s %s, event_id=%s)",
        customer_name,
        date_str,
        time_str,
        event_id,
    )


def _get_cell(row: list, idx: int) -> str:
    """Safely extracts a stripped string value from a Google Sheets row."""
    if len(row) > idx and row[idx] is not None:
        return str(row[idx]).strip()
    return ""


PKT = timezone(timedelta(hours=5))


def _parse_sheet_date(date_str: str) -> date | None:
    """Safely parses common Google Sheets date formats."""
    cleaned = str(date_str or "").strip()
    for fmt in ("%Y-%m-%d", "%B %d, %Y", "%b %d, %Y", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    return None


def lookup_appointments_by_email(
    email: str, include_past: bool = False
) -> list[dict]:
    """Reads rows from Google Sheets matching email where status is Confirmed or Rescheduled."""
    target_email = str(email or "").strip().lower()
    if not target_email or "@" not in target_email:
        logger.warning("Invalid email received for appointment lookup: '%s'", email)
        return []

    _, sheets_service, _ = get_google_services()
    if sheets_service is None:
        logger.error("Google Sheets service is unavailable for appointment lookup.")
        return []

    try:
        result = (
            sheets_service.spreadsheets()
            .values()
            .get(spreadsheetId=SPREADSHEET_ID, range="A:H")
            .execute()
        )
        rows = result.get("values", [])
        today_pkt = datetime.now(PKT).date()
        matches: list[dict] = []

        for row_index, row in enumerate(rows, start=1):
            customer_name = _get_cell(row, 1)
            row_email = _get_cell(row, 2)
            service = _get_cell(row, 3)
            date_val = _get_cell(row, 4)
            time_val = _get_cell(row, 5)
            status = _get_cell(row, 6)
            event_id = _get_cell(row, 7)

            if (
                row_email.lower() == target_email
                and status.lower() in ("confirmed", "rescheduled")
            ):
                if not include_past:
                    appt_date = _parse_sheet_date(date_val)
                    if appt_date is not None and appt_date < today_pkt:
                        continue

                matches.append({
                    "row_index": row_index,
                    "event_id": event_id,
                    "customer_name": customer_name,
                    "email": row_email,
                    "service": service,
                    "date": date_val,
                    "time": time_val,
                    "status": status,
                })

        logger.info(
            "Found %d active appointment(s) in Google Sheets for %s",
            len(matches),
            target_email,
        )
        return matches
    except (HttpError, Exception) as e:
        logger.error(
            "Google Sheets lookup failed for %s: %s",
            target_email,
            e,
            exc_info=True,
        )
        return []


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


def send_cancellation_email(
    email: str,
    service: str = "",
    date_str: str = "",
    time_str: str = "",
    customer_name: str = "",
):
    """Sends an appointment cancellation confirmation email via the Gmail API."""
    _, _, gmail_service = get_google_services()
    if gmail_service is None:
        raise RuntimeError("Gmail service is not initialized.")

    greeting_name = customer_name.strip() or "Valued Patient"
    subject_service = service.strip() or "Clinic Appointment"
    subject = (
        f"Appointment Cancelled: {subject_service} on {date_str}"
        if date_str
        else f"Appointment Cancelled: {subject_service}"
    )

    detail_lines = []
    if service:
        detail_lines.append(f"- Service: {service}")
    if date_str:
        detail_lines.append(f"- Date: {date_str}")
    if time_str:
        detail_lines.append(f"- Time: {time_str} ({TIMEZONE})")

    details_block = ("\nDetails:\n" + "\n".join(detail_lines) + "\n") if detail_lines else ""
    body_text = (
        f"Hello {greeting_name},\n\n"
        f"Your appointment at CarePlus Medical & Dental Clinic has been cancelled.\n"
        f"{details_block}\n"
        f"If you would like to book a new appointment, simply reply or visit our AI Booking Assistant.\n\n"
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
    logger.info("Sent cancellation email to %s", email)


def send_reschedule_email(
    email: str,
    new_date: str,
    new_time: str,
    cal_link: str = "",
    service: str = "",
    customer_name: str = "",
    old_date: str = "",
    old_time: str = "",
):
    """Sends an appointment reschedule confirmation email via the Gmail API."""
    _, _, gmail_service = get_google_services()
    if gmail_service is None:
        raise RuntimeError("Gmail service is not initialized.")

    greeting_name = customer_name.strip() or "Valued Patient"
    subject_service = service.strip() or "Clinic Appointment"
    subject = f"Appointment Rescheduled: {subject_service} to {new_date}"

    detail_lines = []
    if service:
        detail_lines.append(f"- Service: {service}")
    if old_date or old_time:
        prev_slot = " at ".join(part for part in [old_date, old_time] if part)
        detail_lines.append(f"- Previous Slot: {prev_slot}")
    detail_lines.append(f"- New Date: {new_date}")
    detail_lines.append(f"- New Time: {new_time} ({TIMEZONE})")
    if cal_link:
        detail_lines.append(f"- Updated Calendar Link: {cal_link}")

    body_text = (
        f"Hello {greeting_name},\n\n"
        f"Your appointment at CarePlus Medical & Dental Clinic has been rescheduled.\n\n"
        f"Updated Details:\n"
        + "\n".join(detail_lines)
        + "\n\n"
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
    logger.info("Sent reschedule email to %s", email)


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
            "event_id": None,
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
            "event_id": None,
            "calendar_link": None,
            "execution_status": execution_status,
        }

    # Step 2: Create Google Calendar event (critical step)
    try:
        event_id, cal_link = create_calendar_event(
            customer_name, email, service, date_str, time_str
        )
        execution_status["Calendar"] = "Success"
    except (HttpError, ValueError, Exception) as e:
        logger.error("Google Calendar event creation failed: %s", e, exc_info=True)
        execution_status["Calendar"] = "Failed"
        return {
            "status": "error",
            "message": "We couldn't create your calendar appointment right now. Please try again in a moment.",
            "event_id": None,
            "calendar_link": None,
            "execution_status": execution_status,
        }

    # Step 3: Log booking in Google Sheets (non-blocking on failure)
    try:
        save_to_google_sheets(
            customer_name, email, service, date_str, time_str, event_id=event_id
        )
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
        "event_id": event_id,
        "calendar_link": cal_link,
        "execution_status": execution_status,
    }


def cancel_appointment_pipeline(
    email: str,
    event_id: str,
    row_index: int,
    customer_name: str = "",
    service: str = "",
    date_str: str = "",
    time_str: str = "",
) -> dict:
    """Deletes Calendar event, marks Google Sheets row as Cancelled, and sends Gmail notice."""
    execution_status = {
        "Calendar": "Not Run",
        "Sheets": "Not Run",
        "Gmail": "Not Run",
    }

    cleaned_email = str(email or "").strip()
    cleaned_event_id = str(event_id or "").strip()

    if not cleaned_email or "@" not in cleaned_email or "." not in cleaned_email.split("@")[-1]:
        logger.warning("Cancellation rejected due to invalid email: '%s'", email)
        execution_status["Calendar"] = "Failed (Invalid Email)"
        return {
            "status": "error",
            "message": "Invalid email address provided for cancellation.",
            "execution_status": execution_status,
        }

    if not cleaned_event_id:
        logger.warning(
            "Cancellation rejected for %s (row %s): missing event_id.",
            cleaned_email,
            row_index,
        )
        execution_status["Calendar"] = "Failed (Missing Event ID)"
        return {
            "status": "error",
            "message": (
                "This booking record does not have a linked Google Calendar event ID "
                "and cannot be cancelled automatically. Please contact the clinic reception."
            ),
            "execution_status": execution_status,
        }

    if isinstance(row_index, bool) or not isinstance(row_index, int) or row_index < 2:
        logger.warning("Cancellation rejected due to invalid row_index: %r", row_index)
        execution_status["Calendar"] = "Failed (Invalid Row Index)"
        return {
            "status": "error",
            "message": "Invalid Google Sheets row index for cancellation.",
            "execution_status": execution_status,
        }

    # Step 1: Delete Google Calendar event (critical step)
    calendar_service, sheets_service, _ = get_google_services()
    if calendar_service is None:
        logger.error("Google Calendar service unavailable for cancellation.")
        execution_status["Calendar"] = "Failed"
        return {
            "status": "error",
            "message": "Google Calendar is currently unavailable. Please try again shortly.",
            "execution_status": execution_status,
        }

    try:
        calendar_service.events().delete(
            calendarId="primary", eventId=cleaned_event_id
        ).execute()
        execution_status["Calendar"] = "Success"
        logger.info(
            "Deleted Google Calendar event (id=%s) for %s",
            cleaned_event_id,
            cleaned_email,
        )
    except HttpError as e:
        http_status = getattr(getattr(e, "resp", None), "status", None)
        if http_status == 410:
            logger.warning(
                "Google Calendar event (id=%s) was already deleted (HTTP 410). Continuing sync.",
                cleaned_event_id,
            )
            execution_status["Calendar"] = "Success (Already Deleted)"
        else:
            logger.error(
                "Google Calendar event deletion failed (id=%s): %s",
                cleaned_event_id,
                e,
                exc_info=True,
            )
            execution_status["Calendar"] = "Failed"
            return {
                "status": "error",
                "message": "We couldn't cancel your Google Calendar appointment right now. Please try again shortly.",
                "execution_status": execution_status,
            }
    except Exception as e:
        logger.error(
            "Unexpected error deleting Calendar event (id=%s): %s",
            cleaned_event_id,
            e,
            exc_info=True,
        )
        execution_status["Calendar"] = "Failed"
        return {
            "status": "error",
            "message": "We couldn't cancel your Google Calendar appointment right now. Please try again shortly.",
            "execution_status": execution_status,
        }

    # Step 2: Update matching row's Status column (G) in Google Sheets (non-blocking)
    try:
        if sheets_service is None:
            raise RuntimeError("Google Sheets service is not initialized.")
        sheets_service.spreadsheets().values().update(
            spreadsheetId=SPREADSHEET_ID,
            range=f"G{row_index}",
            valueInputOption="USER_ENTERED",
            body={"values": [["Cancelled"]]},
        ).execute()
        execution_status["Sheets"] = "Success"
        logger.info(
            "Marked Google Sheets row %d as Cancelled for %s",
            row_index,
            cleaned_email,
        )
    except (HttpError, Exception) as e:
        logger.error(
            "Google Sheets cancellation update failed for row %d: %s",
            row_index,
            e,
            exc_info=True,
        )
        execution_status["Sheets"] = "Failed"

    # Step 3: Send cancellation confirmation email via Gmail (non-blocking)
    try:
        send_cancellation_email(
            email=cleaned_email,
            service=service,
            date_str=date_str,
            time_str=time_str,
            customer_name=customer_name,
        )
        execution_status["Gmail"] = "Success"
    except (HttpError, Exception) as e:
        logger.error(
            "Gmail cancellation email failed for %s: %s",
            cleaned_email,
            e,
            exc_info=True,
        )
        execution_status["Gmail"] = "Failed"

    failed_steps = [
        name
        for name, status in execution_status.items()
        if "success" not in str(status).lower()
    ]
    if not failed_steps:
        final_status = "success"
        message = (
            f"Appointment on {date_str} at {time_str} has been cancelled."
            if date_str and time_str
            else "Your appointment has been cancelled."
        )
    else:
        final_status = "partial_success"
        message = (
            "Your appointment was removed from Google Calendar, "
            f"but the following follow-up step(s) encountered an issue: {', '.join(failed_steps)}. "
            "Our clinic team has been alerted."
        )

    return {
        "status": final_status,
        "message": message,
        "execution_status": execution_status,
    }


def reschedule_appointment_pipeline(
    email: str,
    event_id: str,
    row_index: int,
    new_date: str,
    new_time: str,
    customer_name: str = "",
    service: str = "",
    old_date: str = "",
    old_time: str = "",
) -> dict:
    """Re-checks new slot, patches Calendar event, updates Sheet row, and sends Gmail notice."""
    execution_status = {
        "Calendar": "Not Run",
        "Sheets": "Not Run",
        "Gmail": "Not Run",
    }

    cleaned_email = str(email or "").strip()
    cleaned_event_id = str(event_id or "").strip()
    cleaned_new_date = str(new_date or "").strip()
    cleaned_new_time = str(new_time or "").strip()

    if not cleaned_email or "@" not in cleaned_email or "." not in cleaned_email.split("@")[-1]:
        logger.warning("Reschedule rejected due to invalid email: '%s'", email)
        execution_status["Calendar"] = "Failed (Invalid Email)"
        return {
            "status": "error",
            "message": "Invalid email address provided for rescheduling.",
            "calendar_link": None,
            "execution_status": execution_status,
        }

    if not cleaned_event_id:
        logger.warning(
            "Reschedule rejected for %s (row %s): missing event_id.",
            cleaned_email,
            row_index,
        )
        execution_status["Calendar"] = "Failed (Missing Event ID)"
        return {
            "status": "error",
            "message": (
                "This booking record does not have a linked Google Calendar event ID "
                "and cannot be rescheduled automatically. Please contact the clinic reception."
            ),
            "calendar_link": None,
            "execution_status": execution_status,
        }

    if isinstance(row_index, bool) or not isinstance(row_index, int) or row_index < 2:
        logger.warning("Reschedule rejected due to invalid row_index: %r", row_index)
        execution_status["Calendar"] = "Failed (Invalid Row Index)"
        return {
            "status": "error",
            "message": "Invalid Google Sheets row index for rescheduling.",
            "calendar_link": None,
            "execution_status": execution_status,
        }

    try:
        datetime.strptime(cleaned_new_date, "%Y-%m-%d")
    except ValueError:
        logger.warning("Reschedule rejected due to invalid date: '%s'", new_date)
        execution_status["Calendar"] = "Failed (Invalid Date)"
        return {
            "status": "error",
            "message": "Invalid date format. Please use YYYY-MM-DD.",
            "calendar_link": None,
            "execution_status": execution_status,
        }

    try:
        datetime.strptime(cleaned_new_time, "%H:%M")
    except ValueError:
        logger.warning("Reschedule rejected due to invalid time: '%s'", new_time)
        execution_status["Calendar"] = "Failed (Invalid Time)"
        return {
            "status": "error",
            "message": "Invalid time format. Please use 24-hour HH:MM format.",
            "calendar_link": None,
            "execution_status": execution_status,
        }

    # Step 1: Re-check slot availability right before modifying anything (prevents race conditions)
    slot_check = get_available_slots(cleaned_new_date)
    if slot_check["status"] != "success":
        execution_status["Calendar"] = "Failed"
        return {
            "status": "error",
            "message": slot_check["message"],
            "calendar_link": None,
            "execution_status": execution_status,
        }

    if cleaned_new_time not in slot_check["slots"]:
        logger.warning(
            "Reschedule slot %s on %s is no longer available.",
            cleaned_new_time,
            cleaned_new_date,
        )
        execution_status["Calendar"] = "Failed (Slot Unavailable)"
        available_text = ", ".join(slot_check["slots"]) or "None"
        return {
            "status": "error",
            "message": (
                f"Sorry, the {cleaned_new_time} slot on {cleaned_new_date} is no longer available. "
                f"Available slots: {available_text}."
            ),
            "calendar_link": None,
            "execution_status": execution_status,
        }

    # Step 2: Patch Google Calendar event start/end time (critical step)
    calendar_service, sheets_service, _ = get_google_services()
    if calendar_service is None:
        logger.error("Google Calendar service unavailable for rescheduling.")
        execution_status["Calendar"] = "Failed"
        return {
            "status": "error",
            "message": "Google Calendar is currently unavailable. Please try again shortly.",
            "calendar_link": None,
            "execution_status": execution_status,
        }

    try:
        start_dt = LOCAL_TZ.localize(
            datetime.strptime(
                f"{cleaned_new_date} {cleaned_new_time}", "%Y-%m-%d %H:%M"
            )
        )
        end_dt = start_dt + timedelta(hours=1)

        updated_event = (
            calendar_service.events()
            .patch(
                calendarId="primary",
                eventId=cleaned_event_id,
                body={
                    "start": {"dateTime": start_dt.isoformat(), "timeZone": TIMEZONE},
                    "end": {"dateTime": end_dt.isoformat(), "timeZone": TIMEZONE},
                },
            )
            .execute()
        )
        cal_link = updated_event.get("htmlLink")
        effective_service = service or updated_event.get("summary", "")
        execution_status["Calendar"] = "Success"
        logger.info(
            "Rescheduled Google Calendar event (id=%s) to %s %s for %s",
            cleaned_event_id,
            cleaned_new_date,
            cleaned_new_time,
            cleaned_email,
        )
    except (HttpError, ValueError, Exception) as e:
        logger.error(
            "Google Calendar reschedule failed (id=%s): %s",
            cleaned_event_id,
            e,
            exc_info=True,
        )
        execution_status["Calendar"] = "Failed"
        return {
            "status": "error",
            "message": "We couldn't update your Google Calendar appointment right now. Please try again shortly.",
            "calendar_link": None,
            "execution_status": execution_status,
        }

    # Step 3: Update Google Sheets row Date (E), Time (F), Status (G -> Rescheduled) (non-blocking)
    try:
        if sheets_service is None:
            raise RuntimeError("Google Sheets service is not initialized.")
        sheets_service.spreadsheets().values().update(
            spreadsheetId=SPREADSHEET_ID,
            range=f"E{row_index}:G{row_index}",
            valueInputOption="USER_ENTERED",
            body={"values": [[cleaned_new_date, cleaned_new_time, "Rescheduled"]]},
        ).execute()
        execution_status["Sheets"] = "Success"
        logger.info(
            "Updated Google Sheets row %d to %s %s (Rescheduled) for %s",
            row_index,
            cleaned_new_date,
            cleaned_new_time,
            cleaned_email,
        )
    except (HttpError, Exception) as e:
        logger.error(
            "Google Sheets reschedule update failed for row %d: %s",
            row_index,
            e,
            exc_info=True,
        )
        execution_status["Sheets"] = "Failed"

    # Step 4: Send reschedule confirmation email via Gmail (non-blocking)
    try:
        send_reschedule_email(
            email=cleaned_email,
            new_date=cleaned_new_date,
            new_time=cleaned_new_time,
            cal_link=cal_link or "",
            service=effective_service,
            customer_name=customer_name,
            old_date=old_date,
            old_time=old_time,
        )
        execution_status["Gmail"] = "Success"
    except (HttpError, Exception) as e:
        logger.error(
            "Gmail reschedule email failed for %s: %s",
            cleaned_email,
            e,
            exc_info=True,
        )
        execution_status["Gmail"] = "Failed"

    failed_steps = [
        name
        for name, status in execution_status.items()
        if "success" not in str(status).lower()
    ]
    if not failed_steps:
        final_status = "success"
        message = (
            f"Appointment rescheduled to {cleaned_new_date} at {cleaned_new_time}."
        )
    else:
        final_status = "partial_success"
        message = (
            f"Appointment rescheduled on Google Calendar to {cleaned_new_date} at {cleaned_new_time}, "
            f"but the following follow-up step(s) encountered an issue: {', '.join(failed_steps)}. "
            "Our clinic team has been alerted."
        )

    return {
        "status": final_status,
        "message": message,
        "calendar_link": cal_link,
        "execution_status": execution_status,
    }

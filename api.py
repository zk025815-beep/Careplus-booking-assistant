import logging
import os
from datetime import datetime

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

import google_services
from agent import chat_with_assistant
from config import (
    GROQ_API_KEY,
    GROQ_MODEL,
    OPENROUTER_API_KEY,
    OPENROUTER_MODEL,
    TOKEN_FILE,
)
from google_services import (
    book_appointment_pipeline,
    cancel_appointment_pipeline,
    get_available_slots,
    reschedule_appointment_pipeline,
)
from rag_engine import collection
from schemas import (
    BookingCancelRequest,
    BookingCancelResponse,
    BookingConfirmRequest,
    BookingConfirmResponse,
    BookingRescheduleRequest,
    BookingRescheduleResponse,
    ChatRequest,
    ChatResponse,
    HealthResponse,
    SlotsResponse,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


def _parse_cors_origins() -> list[str]:
    raw = os.getenv("CORS_ORIGINS", "").strip()
    if not raw:
        return ["*"]
    origins = [origin.strip() for origin in raw.split(",") if origin.strip()]
    return origins or ["*"]


cors_origins = _parse_cors_origins()

app = FastAPI(
    title="CarePlus Clinic AI API",
    version="1.0.0",
    description="REST API backend for CarePlus Medical & Dental Clinic AI Assistant.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=(cors_origins != ["*"]),
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", response_model=HealthResponse, tags=["System"])
def health_check() -> HealthResponse:
    """Checks ChromaDB, LLM configuration, and Google Workspace readiness without blocking OAuth."""
    components: dict[str, dict] = {}

    # 1. ChromaDB check
    try:
        doc_count = collection.count()
        components["chromadb"] = {
            "status": "healthy",
            "document_count": doc_count,
        }
    except Exception as exc:
        logger.error("Health check failed for ChromaDB: %s", exc, exc_info=True)
        components["chromadb"] = {
            "status": "unhealthy",
            "error": "ChromaDB unavailable",
        }

    # 2. LLM configuration check
    llm_configured = bool(GROQ_API_KEY or OPENROUTER_API_KEY)
    primary_provider = "groq" if GROQ_API_KEY else ("openrouter" if OPENROUTER_API_KEY else "none")
    components["llm"] = {
        "status": "configured" if llm_configured else "missing_api_key",
        "provider": primary_provider,
        "model": GROQ_MODEL if GROQ_API_KEY else OPENROUTER_MODEL,
        "fallback_configured": bool(GROQ_API_KEY and OPENROUTER_API_KEY),
    }

    # 3. Google services check (non-blocking: inspect state and token presence only)
    if google_services._services is not None:
        components["google_services"] = {
            "status": "healthy",
            "initialized": True,
        }
    elif os.path.exists(TOKEN_FILE) or bool(os.getenv("GOOGLE_TOKEN_JSON")):
        components["google_services"] = {
            "status": "configured",
            "initialized": False,
        }
    else:
        components["google_services"] = {
            "status": "unconfigured",
            "initialized": False,
        }

    is_healthy = (
        components["chromadb"]["status"] == "healthy"
        and components["llm"]["status"] == "configured"
        and components["google_services"]["status"] in ("healthy", "configured")
    )
    overall_status = "healthy" if is_healthy else "degraded"

    return HealthResponse(status=overall_status, components=components)


@app.post("/api/chat", response_model=ChatResponse, tags=["Chat"])
def chat_endpoint(payload: ChatRequest) -> ChatResponse:
    """Processes a chat message through the CarePlus AI agent and returns a structured response."""
    logger.info(
        "POST /api/chat | message_len=%d | history_turns=%d",
        len(payload.message),
        len(payload.history),
    )
    try:
        result = chat_with_assistant(payload.message, payload.history)
        metadata = result.get("metadata") or {}
        return ChatResponse(
            reply=result.get("reply", ""),
            tools_used=metadata.get("tools_used", []),
            workspace_tools_used=metadata.get("workspace_tools_used", []),
            retrieved_chunks=metadata.get("retrieved_chunks", []),
            retrieval_mode=metadata.get("retrieval_mode"),
            retrieval_results=metadata.get("retrieval_results", []),
            pending_action=result.get("pending_action"),
            pending_booking=result.get("pending_booking"),
            execution_status=metadata.get("execution_status", {}),
        )
    except Exception as exc:
        logger.error("Unhandled error in POST /api/chat: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Internal error while processing chat request.",
        ) from exc


@app.get("/api/slots", response_model=SlotsResponse, tags=["Appointments"])
def get_slots_endpoint(
    date: str = Query(..., description="Date in YYYY-MM-DD format"),
) -> SlotsResponse:
    """Returns available 1-hour appointment slots for the requested date."""
    cleaned_date = date.strip()
    try:
        datetime.strptime(cleaned_date, "%Y-%m-%d")
    except ValueError as exc:
        logger.warning("GET /api/slots invalid date format: '%s'", date)
        raise HTTPException(
            status_code=400,
            detail="Invalid date format. Please use YYYY-MM-DD.",
        ) from exc

    logger.info("GET /api/slots | date=%s", cleaned_date)
    try:
        result = get_available_slots(cleaned_date)
    except Exception as exc:
        logger.error(
            "Unhandled error in GET /api/slots for %s: %s",
            cleaned_date,
            exc,
            exc_info=True,
        )
        raise HTTPException(
            status_code=500,
            detail="Unable to retrieve available slots.",
        ) from exc

    if result.get("status") != "success":
        error_msg = result.get("message", "Unable to retrieve available slots.")
        logger.error("GET /api/slots failed for %s: %s", cleaned_date, error_msg)
        raise HTTPException(status_code=500, detail=error_msg)

    return SlotsResponse(
        date=cleaned_date,
        slots=result.get("slots", []),
        message=result.get("message", "Availability retrieved."),
    )


@app.post(
    "/api/bookings/confirm",
    response_model=BookingConfirmResponse,
    tags=["Appointments"],
)
def confirm_booking_endpoint(payload: BookingConfirmRequest):
    """Executes the Google Workspace booking pipeline after explicit user confirmation."""
    logger.info(
        "POST /api/bookings/confirm | service=%s | date=%s | time=%s",
        payload.service,
        payload.date,
        payload.time,
    )
    try:
        result = book_appointment_pipeline(
            customer_name=payload.name,
            email=payload.email,
            service=payload.service,
            date_str=payload.date,
            time_str=payload.time,
        )
    except Exception as exc:
        logger.error(
            "Unhandled error in POST /api/bookings/confirm: %s", exc, exc_info=True
        )
        raise HTTPException(
            status_code=500,
            detail="Unexpected error while confirming booking.",
        ) from exc

    status = result.get("status")
    execution_status = result.get("execution_status", {})
    message = result.get("message", "")
    cal_link = result.get("calendar_link")

    if status in ("success", "partial_success"):
        return BookingConfirmResponse(
            success=True,
            message=message,
            execution_status=execution_status,
            calendar_link=cal_link,
        )

    calendar_status = str(execution_status.get("Calendar", ""))
    is_client_error = (
        "Slot Unavailable" in calendar_status or "Invalid date" in message
    )
    response_body = BookingConfirmResponse(
        success=False,
        message=message or "Unable to complete your booking right now.",
        execution_status=execution_status,
        calendar_link=None,
    )

    if is_client_error:
        logger.warning(
            "Booking rejected (400) for %s %s: %s",
            payload.date,
            payload.time,
            response_body.message,
        )
        return JSONResponse(status_code=400, content=response_body.model_dump())

    logger.error(
        "Booking failed (500) for %s %s: %s",
        payload.date,
        payload.time,
        response_body.message,
    )
    return JSONResponse(status_code=500, content=response_body.model_dump())


@app.post(
    "/api/bookings/cancel",
    response_model=BookingCancelResponse,
    tags=["Appointments"],
)
def cancel_booking_endpoint(payload: BookingCancelRequest):
    """Executes the Google Workspace cancellation pipeline after explicit user confirmation."""
    logger.info(
        "POST /api/bookings/cancel | email=%s | event_id=%s | row_index=%d",
        payload.email,
        payload.event_id,
        payload.row_index,
    )
    try:
        result = cancel_appointment_pipeline(
            email=payload.email,
            event_id=payload.event_id,
            row_index=payload.row_index,
            customer_name=payload.customer_name,
            service=payload.service,
            date_str=payload.date,
            time_str=payload.time,
        )
    except Exception as exc:
        logger.error(
            "Unhandled error in POST /api/bookings/cancel: %s", exc, exc_info=True
        )
        raise HTTPException(
            status_code=500,
            detail="Unexpected error while cancelling appointment.",
        ) from exc

    status = result.get("status")
    execution_status = result.get("execution_status", {})
    message = result.get("message", "")

    if status in ("success", "partial_success"):
        return BookingCancelResponse(
            success=True,
            message=message,
            execution_status=execution_status,
        )

    calendar_status = str(execution_status.get("Calendar", ""))
    is_client_error = (
        "Missing Event ID" in calendar_status
        or "Invalid" in calendar_status
        or "Invalid" in message
    )
    response_body = BookingCancelResponse(
        success=False,
        message=message or "Unable to cancel your appointment right now.",
        execution_status=execution_status,
    )

    if is_client_error:
        logger.warning(
            "Cancellation rejected (400) for event_id=%s: %s",
            payload.event_id,
            response_body.message,
        )
        return JSONResponse(status_code=400, content=response_body.model_dump())

    logger.error(
        "Cancellation failed (500) for event_id=%s: %s",
        payload.event_id,
        response_body.message,
    )
    return JSONResponse(status_code=500, content=response_body.model_dump())


@app.post(
    "/api/bookings/reschedule",
    response_model=BookingRescheduleResponse,
    tags=["Appointments"],
)
def reschedule_booking_endpoint(payload: BookingRescheduleRequest):
    """Executes the Google Workspace reschedule pipeline after explicit user confirmation."""
    logger.info(
        "POST /api/bookings/reschedule | email=%s | event_id=%s | row_index=%d | new=%s %s",
        payload.email,
        payload.event_id,
        payload.row_index,
        payload.new_date,
        payload.new_time,
    )
    try:
        result = reschedule_appointment_pipeline(
            email=payload.email,
            event_id=payload.event_id,
            row_index=payload.row_index,
            new_date=payload.new_date,
            new_time=payload.new_time,
            customer_name=payload.customer_name,
            service=payload.service,
            old_date=payload.old_date,
            old_time=payload.old_time,
        )
    except Exception as exc:
        logger.error(
            "Unhandled error in POST /api/bookings/reschedule: %s", exc, exc_info=True
        )
        raise HTTPException(
            status_code=500,
            detail="Unexpected error while rescheduling appointment.",
        ) from exc

    status = result.get("status")
    execution_status = result.get("execution_status", {})
    message = result.get("message", "")
    cal_link = result.get("calendar_link")

    if status in ("success", "partial_success"):
        return BookingRescheduleResponse(
            success=True,
            message=message,
            execution_status=execution_status,
            calendar_link=cal_link,
        )

    calendar_status = str(execution_status.get("Calendar", ""))
    is_client_error = (
        "Slot Unavailable" in calendar_status
        or "Missing Event ID" in calendar_status
        or "Invalid" in calendar_status
        or "Invalid" in message
    )
    response_body = BookingRescheduleResponse(
        success=False,
        message=message or "Unable to reschedule your appointment right now.",
        execution_status=execution_status,
        calendar_link=None,
    )

    if is_client_error:
        logger.warning(
            "Reschedule rejected (400) for event_id=%s (%s %s): %s",
            payload.event_id,
            payload.new_date,
            payload.new_time,
            response_body.message,
        )
        return JSONResponse(status_code=400, content=response_body.model_dump())

    logger.error(
        "Reschedule failed (500) for event_id=%s (%s %s): %s",
        payload.event_id,
        payload.new_date,
        payload.new_time,
        response_body.message,
    )
    return JSONResponse(status_code=500, content=response_body.model_dump())


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("api:app", host="0.0.0.0", port=8000, reload=True)

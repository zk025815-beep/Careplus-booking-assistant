from datetime import datetime
from pydantic import BaseModel, Field, field_validator


class ChatRequest(BaseModel):
    """Request payload for the conversational AI endpoint."""

    message: str = Field(
        ...,
        min_length=1,
        description="User message to send to the clinic assistant.",
    )
    history: list[tuple[str, str]] = Field(
        default_factory=list,
        description="Previous conversation turns as (user_message, assistant_message) tuples.",
    )

    @field_validator("message")
    @classmethod
    def validate_message_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Message cannot be empty.")
        return cleaned


class ChatResponse(BaseModel):
    """Response payload returned by the conversational AI endpoint."""

    reply: str
    tools_used: list[str] = Field(default_factory=list)
    workspace_tools_used: list[str] = Field(default_factory=list)
    retrieved_chunks: list[str] = Field(default_factory=list)
    retrieval_mode: str | None = None
    retrieval_results: list[dict] = Field(default_factory=list)
    pending_action: dict | None = None
    pending_booking: dict | None = None
    execution_status: dict[str, str] = Field(default_factory=dict)


class BookingConfirmRequest(BaseModel):
    """Request payload to confirm and execute a staged appointment booking."""

    name: str = Field(..., min_length=1, description="Patient full name.")
    email: str = Field(..., min_length=3, description="Patient email address.")
    service: str = Field(..., min_length=1, description="Clinic service name.")
    date: str = Field(..., description="Appointment date in YYYY-MM-DD format.")
    time: str = Field(..., description="Appointment start time in 24-hour HH:MM format.")

    @field_validator("name", "service")
    @classmethod
    def validate_non_empty_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be empty.")
        return cleaned

    @field_validator("email")
    @classmethod
    def validate_email_format(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or "@" not in cleaned or "." not in cleaned.split("@")[-1]:
            raise ValueError("Please provide a valid email address.")
        return cleaned

    @field_validator("date")
    @classmethod
    def validate_date_format(cls, value: str) -> str:
        cleaned = value.strip()
        try:
            datetime.strptime(cleaned, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError("Invalid date format. Use YYYY-MM-DD.") from exc
        return cleaned

    @field_validator("time")
    @classmethod
    def validate_time_format(cls, value: str) -> str:
        cleaned = value.strip()
        try:
            datetime.strptime(cleaned, "%H:%M")
        except ValueError as exc:
            raise ValueError("Invalid time format. Use 24-hour HH:MM format.") from exc
        return cleaned


class BookingConfirmResponse(BaseModel):
    """Response payload summarizing booking execution results."""

    success: bool
    message: str
    execution_status: dict
    calendar_link: str | None = None


class BookingCancelRequest(BaseModel):
    """Request payload to confirm and execute an appointment cancellation."""

    email: str = Field(..., min_length=3, description="Patient email address.")
    event_id: str = Field(..., min_length=1, description="Google Calendar event ID.")
    row_index: int = Field(..., ge=2, description="1-based Google Sheets row index.")
    customer_name: str = Field(default="", description="Optional patient full name.")
    service: str = Field(default="", description="Optional clinic service name.")
    date: str = Field(default="", description="Optional appointment date (YYYY-MM-DD).")
    time: str = Field(default="", description="Optional appointment time (HH:MM).")

    @field_validator("email")
    @classmethod
    def validate_cancel_email(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or "@" not in cleaned or "." not in cleaned.split("@")[-1]:
            raise ValueError("Please provide a valid email address.")
        return cleaned

    @field_validator("event_id")
    @classmethod
    def validate_cancel_event_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("event_id cannot be empty.")
        return cleaned


class BookingCancelResponse(BaseModel):
    """Response payload summarizing appointment cancellation execution results."""

    success: bool
    message: str
    execution_status: dict[str, str]


class BookingRescheduleRequest(BaseModel):
    """Request payload to confirm and execute an appointment reschedule."""

    email: str = Field(..., min_length=3, description="Patient email address.")
    event_id: str = Field(..., min_length=1, description="Google Calendar event ID.")
    row_index: int = Field(..., ge=2, description="1-based Google Sheets row index.")
    new_date: str = Field(..., description="New appointment date in YYYY-MM-DD format.")
    new_time: str = Field(..., description="New appointment start time in 24-hour HH:MM format.")
    customer_name: str = Field(default="", description="Optional patient full name.")
    service: str = Field(default="", description="Optional clinic service name.")
    old_date: str = Field(default="", description="Optional previous date (YYYY-MM-DD).")
    old_time: str = Field(default="", description="Optional previous time (HH:MM).")

    @field_validator("email")
    @classmethod
    def validate_reschedule_email(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or "@" not in cleaned or "." not in cleaned.split("@")[-1]:
            raise ValueError("Please provide a valid email address.")
        return cleaned

    @field_validator("event_id")
    @classmethod
    def validate_reschedule_event_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("event_id cannot be empty.")
        return cleaned

    @field_validator("new_date")
    @classmethod
    def validate_reschedule_date(cls, value: str) -> str:
        cleaned = value.strip()
        try:
            datetime.strptime(cleaned, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError("Invalid date format. Use YYYY-MM-DD.") from exc
        return cleaned

    @field_validator("new_time")
    @classmethod
    def validate_reschedule_time(cls, value: str) -> str:
        cleaned = value.strip()
        try:
            datetime.strptime(cleaned, "%H:%M")
        except ValueError as exc:
            raise ValueError("Invalid time format. Use 24-hour HH:MM format.") from exc
        return cleaned


class BookingRescheduleResponse(BaseModel):
    """Response payload summarizing appointment reschedule execution results."""

    success: bool
    message: str
    execution_status: dict[str, str]
    calendar_link: str | None = None


class SlotsResponse(BaseModel):
    """Response payload listing available appointment slots for a date."""

    date: str
    slots: list[str] = Field(default_factory=list)
    message: str = ""


class HealthResponse(BaseModel):
    """Response payload reporting service and dependency health."""

    status: str
    components: dict

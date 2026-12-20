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
    retrieved_chunks: list[str] = Field(default_factory=list)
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


class SlotsResponse(BaseModel):
    """Response payload listing available appointment slots for a date."""

    date: str
    slots: list[str] = Field(default_factory=list)
    message: str = ""


class HealthResponse(BaseModel):
    """Response payload reporting service and dependency health."""

    status: str
    components: dict

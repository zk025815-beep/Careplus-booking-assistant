import os
import pytz
from dotenv import load_dotenv

load_dotenv()


def get_secret(key: str, default: str | None = None) -> str | None:
    """Reads a config value from environment variables first, then Streamlit secrets."""
    val = os.getenv(key)
    if val is not None and val.strip():
        return val.strip()
    try:
        import streamlit as st

        secret_val = st.secrets.get(key)
        if secret_val is not None:
            secret_str = str(secret_val).strip()
            if secret_str:
                return secret_str
    except Exception:
        pass
    return default


GROQ_API_KEY = get_secret("GROQ_API_KEY")
GROQ_MODEL = get_secret("GROQ_MODEL", "openai/gpt-oss-120b")
OPENROUTER_API_KEY = get_secret("OPENROUTER_API_KEY")
OPENROUTER_MODEL = get_secret("OPENROUTER_MODEL", "openai/gpt-4o-mini")
SPREADSHEET_ID = get_secret("SPREADSHEET_ID", "1fPCCECo7NI_oYgOq21LMpKtmfbWTI5lY3K_a238lYWk")
TIMEZONE = get_secret("TIMEZONE", "Asia/Karachi")
LOCAL_TZ = pytz.timezone(TIMEZONE)

BUSINESS_START_HOUR = 9
BUSINESS_END_HOUR = 17

SCOPES = [
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/gmail.send",
]

CREDENTIALS_FILE = "credentials.json"
TOKEN_FILE = "token.json"

if not GROQ_API_KEY and not OPENROUTER_API_KEY:
    raise ValueError(
        "Missing LLM API key: set GROQ_API_KEY and/or OPENROUTER_API_KEY in .env or Streamlit secrets!"
    )
"""Settings, read from environment variables or a .env file (prefix CHATBOT_)."""

from functools import lru_cache
from typing import Literal

from dotenv import load_dotenv
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Export .env into os.environ so provider SDKs (ANTHROPIC_API_KEY, ...) see it too.
load_dotenv()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CHATBOT_", env_file=".env", extra="ignore")

    model: str = "demo"

    ofbiz_mode: Literal["mock", "live"] = "mock"
    ofbiz_base_url: str = "https://localhost:8443/rest/suprabhat"
    ofbiz_username: str = ""
    ofbiz_password: SecretStr = SecretStr("")
    ofbiz_verify_tls: bool = True
    ofbiz_timeout_seconds: float = 20.0

    redis_url: str | None = None
    session_ttl_seconds: int = 86_400  # matches WhatsApp's 24-hour service window
    max_history_messages: int = 30


@lru_cache
def get_settings() -> Settings:
    return Settings()

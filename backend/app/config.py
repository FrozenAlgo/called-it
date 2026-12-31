import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


BACKEND_DIRECTORY = Path(__file__).resolve().parents[1]
load_dotenv(BACKEND_DIRECTORY / ".env")


@dataclass(frozen=True)
class Settings:
    supabase_url: str
    supabase_service_role_key: str
    frontend_origin: str
    gemini_api_key: str
    gemini_model: str
    ai_provider: str
    ollama_base_url: str
    ollama_model: str


def get_settings() -> Settings:
    return Settings(
        supabase_url=os.getenv("SUPABASE_URL", "").strip(),
        supabase_service_role_key=os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip(),
        frontend_origin=os.getenv("FRONTEND_ORIGIN", "http://localhost:3000").strip(),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "").strip() or "gemini-3.5-flash-lite",
        ai_provider=os.getenv("AI_PROVIDER", "api").strip().lower() or "api",
        ollama_base_url=(
            os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").strip().rstrip("/")
            or "http://localhost:11434"
        ),
        ollama_model=os.getenv("OLLAMA_MODEL", "").strip() or "qwen2.5:0.5b",
    )

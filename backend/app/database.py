from functools import lru_cache
from typing import Any, Protocol
from urllib.parse import urlparse

from fastapi import HTTPException, status
from supabase import Client, create_client

from app.config import get_settings


class DatabaseClient(Protocol):
    def table(self, table_name: str) -> Any: ...


class LazySupabaseClient:
    def table(self, table_name: str) -> Any:
        return _get_configured_supabase_client().table(table_name)


@lru_cache(maxsize=1)
def _create_supabase_client(supabase_url: str, service_role_key: str) -> Client:
    return create_client(supabase_url, service_role_key)


def _get_configured_supabase_client() -> Client:
    settings = get_settings()
    parsed_url = urlparse(settings.supabase_url)

    if not settings.supabase_url or not settings.supabase_service_role_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Supabase is not configured. Set SUPABASE_URL and "
                "SUPABASE_SERVICE_ROLE_KEY in backend/.env."
            ),
        )

    if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="SUPABASE_URL must be a valid HTTP or HTTPS URL.",
        )

    return _create_supabase_client(
        settings.supabase_url,
        settings.supabase_service_role_key,
    )


def get_supabase_client() -> DatabaseClient:
    # Defer configuration checks until after FastAPI validates request data.
    return LazySupabaseClient()


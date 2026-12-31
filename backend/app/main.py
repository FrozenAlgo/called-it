import logging

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.routes.predictions import router as predictions_router
from app.services.predictions import SupabaseOperationError


logging.basicConfig(level=logging.INFO)
settings = get_settings()

app = FastAPI(
    title="Called It API",
    description="Backend API for esports and gaming predictions.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type"],
)


@app.exception_handler(SupabaseOperationError)
async def handle_supabase_operation_error(
    request: Request,
    error: SupabaseOperationError,
) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_502_BAD_GATEWAY,
        content={"detail": "The Supabase request failed. Check the backend logs."},
    )


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


app.include_router(predictions_router)

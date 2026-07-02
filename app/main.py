import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api.router import api_router
from app.core.config import get_settings
from app.core.logging import configure_logging


settings = get_settings()
configure_logging()
logger = logging.getLogger("approval.http")

app = FastAPI(
    title="Approval Service",
    version="1.0.0",
    description="Workspace-scoped content approval workflow.",
)
app.include_router(api_router)


@app.exception_handler(RequestValidationError)
async def validation_error_without_input(
    _request: Request, exc: RequestValidationError
) -> JSONResponse:

    safe_errors = [
        {
            "loc": list(error["loc"]),
            "msg": error["msg"],
            "type": error["type"],
        }
        for error in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": safe_errors})

@app.middleware("http")
async def request_metadata_logging(request: Request, call_next):
    request_id = str(uuid.uuid4())
    started = time.monotonic()
    response = await call_next(request)
    elapsed_ms = round((time.monotonic() - started) * 1000, 2)

    logger.info(
        "request_completed request_id=%s method=%s path=%s status=%s duration_ms=%s",
        request_id,
        request.method,
        request.url.path,
        response.status_code,
        elapsed_ms,
    )
    response.headers["X-Request-Id"] = request_id
    return response

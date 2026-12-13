"""Meeting Intelligence FastAPI application."""
import logging
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import init_meeting_intelligence_db
from ai_assistant_shared.model_adapter import create_model_registry
from meeting_intelligence.api.routes_estimation import router as estimation_router
from meeting_intelligence.api.routes_meetings import router as meetings_router
from meeting_intelligence.api.routes_proposals import router as proposals_router
from meeting_intelligence.api.routes_requirements import router as requirements_router
from meeting_intelligence.api.routes_verification import router as verification_router
from meeting_intelligence.workflow import MeetingWorkflow, init_workflow

logger = logging.getLogger(__name__)


def create_app(settings=None, registry=None, knowledge_transport=None):
    @asynccontextmanager
    async def lifespan(app):
        effective_settings = settings or get_settings()
        init_meeting_intelligence_db(effective_settings.meeting_intelligence_db_path)
        init_workflow(effective_settings)
        model_registry = registry if registry is not None else create_model_registry()
        app.state.workflow = MeetingWorkflow(effective_settings, model_registry, knowledge_transport)
        try:
            yield
        finally:
            await model_registry.close_all()

    app = FastAPI(title="Meeting Intelligence API", version="0.2.0", lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    @app.middleware("http")
    async def local_requests(request: Request, call_next):
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            allowed_origins = {f"http://{host}:{port}" for host in ("127.0.0.1", "localhost")
                               for port in (get_settings().dashboard_port, get_settings().meeting_intelligence_port)}
            origin = request.headers.get("origin")
            if origin and origin not in allowed_origins:
                return JSONResponse({"detail": "Local origin required"}, status_code=403)
        response = await call_next(request)
        response.headers["X-Request-ID"] = uuid4().hex[:12]
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        return JSONResponse({"detail": "Invalid request"}, status_code=422)

    @app.exception_handler(Exception)
    async def internal_error(request, exc):
        logger.error("Meeting request failed: %s", type(exc).__name__)
        return JSONResponse({"detail": "Internal server error"}, status_code=500)

    @app.get("/health")
    async def health():
        return {"status": "healthy", "service": "meeting-intelligence"}

    for router in (meetings_router, requirements_router, verification_router, estimation_router, proposals_router):
        app.include_router(router, prefix="/api/v1")
    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=get_settings().meeting_intelligence_port)

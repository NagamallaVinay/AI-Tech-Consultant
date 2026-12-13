"""Meeting Intelligence FastAPI application."""
import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import init_meeting_intelligence_db
from ai_assistant_shared.model_adapter import create_model_registry
from ai_assistant_shared.security import detect_prompt_injection

from meeting_intelligence.api.routes_meetings import router as meetings_router
from meeting_intelligence.api.routes_requirements import router as requirements_router
from meeting_intelligence.api.routes_verification import router as verification_router
from meeting_intelligence.api.routes_estimation import router as estimation_router
from meeting_intelligence.api.routes_proposals import router as proposals_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

model_registry = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global model_registry

    settings = get_settings()

    logger.info("Initializing Meeting Intelligence database...")
    init_meeting_intelligence_db(settings.meeting_intelligence_db_path)

    logger.info("Initializing model registry...")
    model_registry = create_model_registry()

    app.state.model_registry = model_registry
    app.state.settings = settings

    logger.info(f"Meeting Intelligence started on port {settings.meeting_intelligence_port}")

    yield

    logger.info("Shutting down Meeting Intelligence...")
    if model_registry:
        await model_registry.close_all()


app = FastAPI(
    title="Meeting Intelligence API",
    description="Multi-agent requirement extraction, verification, estimation, and proposal generation",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_request_id(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4())[:8])
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response


@app.middleware("http")
async def prompt_injection_check(request: Request, call_next):
    settings = get_settings()
    if settings.prompt_injection_detection and request.method in ("POST", "PUT", "PATCH"):
        body = await request.body()
        if body:
            try:
                text = body.decode("utf-8")
                result = detect_prompt_injection(text)
                if result.detected:
                    logger.warning(f"Prompt injection blocked: {result.details}")
                    return JSONResponse(
                        status_code=400,
                        content={"error": "Request blocked: potential prompt injection detected"},
                    )
            except Exception:
                pass
    return await call_next(request)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.exception(f"Unhandled error: {exc}")
    return JSONResponse(
        status_code=500,
        content={"error": "Internal server error", "request_id": request.state.request_id},
    )


@app.get("/health")
async def health_check():
    settings = get_settings()
    return {
        "status": "healthy",
        "service": "meeting-intelligence",
        "version": "0.1.0",
        "port": settings.meeting_intelligence_port,
        "dependencies": {
            "database": "connected",
            "model_registry": "initialized" if model_registry else "not initialized",
        },
    }


app.include_router(meetings_router, prefix="/api/v1")
app.include_router(requirements_router, prefix="/api/v1")
app.include_router(verification_router, prefix="/api/v1")
app.include_router(estimation_router, prefix="/api/v1")
app.include_router(proposals_router, prefix="/api/v1")


if __name__ == "__main__":
    import uvicorn
    settings = get_settings()
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=settings.meeting_intelligence_port,
        reload=False,
    )
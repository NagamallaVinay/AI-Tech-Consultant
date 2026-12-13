"""Knowledge Brain FastAPI application."""
import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import init_knowledge_brain_db
from ai_assistant_shared.model_adapter import create_model_registry
from ai_assistant_shared.security import detect_prompt_injection

from knowledge_brain.api.routes_ingest import router as ingest_router
from knowledge_brain.api.routes_search import router as search_router
from knowledge_brain.api.routes_feedback import router as feedback_router
from knowledge_brain.api.routes_sync import router as sync_router
from knowledge_brain.api.routes_images import router as images_router
from knowledge_brain.api.routes_workspace import router as workspace_router
from knowledge_brain.api.routes_inbox_model import router as inbox_model_router

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

# Global model registry
model_registry = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler."""
    global model_registry

    settings = get_settings()

    # Initialize database
    logger.info("Initializing Knowledge Brain database...")
    init_knowledge_brain_db(settings.knowledge_brain_db_path)

    # Initialize model registry
    logger.info("Initializing model registry...")
    model_registry = create_model_registry()

    # Store in app state
    app.state.model_registry = model_registry
    app.state.settings = settings

    logger.info(f"Knowledge Brain started on port {settings.knowledge_brain_port}")

    yield

    # Cleanup
    logger.info("Shutting down Knowledge Brain...")
    if model_registry:
        await model_registry.close_all()


app = FastAPI(
    title="Knowledge Brain API",
    description="Multimodal document ingestion, hybrid RAG, and grounded answers",
    version="0.1.0",
    lifespan=lifespan,
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Request ID middleware
@app.middleware("http")
async def add_request_id(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4())[:8])
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response


# Global exception handler
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.exception(f"Unhandled error: {exc}")
    return JSONResponse(
        status_code=500,
        content={"error": "Internal server error", "request_id": request.state.request_id},
    )


# Prompt injection detection middleware
@app.middleware("http")
async def prompt_injection_check(request: Request, call_next):
    settings = get_settings()
    if (settings.prompt_injection_detection and request.method in ("POST", "PUT", "PATCH")
            and request.headers.get("content-type", "").split(";", 1)[0] == "application/json"
            and request.url.path in {"/api/v1/search", "/api/v1/answer"}):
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
                pass  # Ignore detection errors
    return await call_next(request)


# Health endpoint
@app.get("/health")
async def health_check():
    """Health check endpoint."""
    settings = get_settings()
    return {
        "status": "healthy",
        "service": "knowledge-brain",
        "version": "0.1.0",
        "port": settings.knowledge_brain_port,
        "dependencies": {
            "database": "connected",
            "model_registry": "initialized" if model_registry else "not initialized",
        },
    }


# API routes
app.include_router(ingest_router, prefix="/api/v1")
app.include_router(search_router, prefix="/api/v1")
app.include_router(feedback_router, prefix="/api/v1")
app.include_router(sync_router, prefix="/api/v1")
app.include_router(images_router, prefix="/api/v1")
app.include_router(workspace_router, prefix="/api/v1")
app.include_router(inbox_model_router, prefix="/api/v1")


if __name__ == "__main__":
    import uvicorn
    settings = get_settings()
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=settings.knowledge_brain_port,
        reload=False,
    )
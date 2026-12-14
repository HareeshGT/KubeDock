"""Standalone, headless KubeDock ASGI application."""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import _CURRENT_ROLE, _CURRENT_USER, _session_from_header, router, runtime

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    runtime.close()


app = FastAPI(
    title="KubeDock Web",
    description="Standalone browser control plane for remote infrastructure.",
    version="0.2.0",
    lifespan=lifespan,
)
@app.middleware("http")
async def bind_audit_identity(request, call_next):
    user = _session_from_header(request.headers.get("Authorization"))
    username = user["sub"] if user else ""
    role = "admin" if user else "viewer"
    user_token = _CURRENT_USER.set(username)
    role_token = _CURRENT_ROLE.set(role)
    try:
        return await call_next(request)
    finally:
        _CURRENT_USER.reset(user_token)
        _CURRENT_ROLE.reset(role_token)


app.include_router(router)
if STATIC.exists():
    app.mount("/assets", StaticFiles(directory=STATIC), name="assets")


@app.get("/", include_in_schema=False)
async def index():
    return FileResponse(STATIC / "index.html")

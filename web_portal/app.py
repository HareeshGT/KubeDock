"""Standalone, headless KubeDock ASGI application."""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import router, runtime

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
app.include_router(router)
if STATIC.exists():
    app.mount("/assets", StaticFiles(directory=STATIC), name="assets")


@app.get("/", include_in_schema=False)
async def index():
    return FileResponse(STATIC / "index.html")

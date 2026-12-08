"""Standalone ASGI entry point for the KubeDock web migration."""
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Runtime attachment is intentionally explicit; never invent a connected state.
    app.state.runtime = None
    yield
    runtime = getattr(app.state, "runtime", None)
    if runtime is not None and callable(getattr(runtime, "shutdown", None)):
        runtime.shutdown()

app = FastAPI(title="KubeDock Web", version="0.1.0", lifespan=lifespan)
if STATIC.exists():
    app.mount("/assets", StaticFiles(directory=STATIC), name="assets")

@app.get("/api/health", tags=["system"])
async def health():
    return {"status": "online", "application": "KubeDock Web", "runtime_attached": app.state.runtime is not None}

@app.get("/", include_in_schema=False)
async def index():
    return FileResponse(STATIC / "index.html")

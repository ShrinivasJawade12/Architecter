"""Application entry point for Project Architect.

This is the file you run (`python app.py`). It:
  1. Loads configuration from the `.env` file (API keys, model routing, etc.).
  2. Sets up logging.
  3. Creates the FastAPI app and enables CORS.
  4. Registers a catch-all error handler so unexpected exceptions return a clean
     500 instead of leaking a stack trace to the client.
  5. Mounts the three routers that make up the API:
       - auth_router      → login / register / logout       (routers/auth.py)
       - projects_router  → the 4-stage pipeline controller  (routers/projects.py)
       - general_router   → health, model info, logs, SPA    (routers/general.py)
  6. Starts the Uvicorn web server when run directly.

The actual product logic lives in the `routers/` package; this file only wires
everything together.
"""
from __future__ import annotations

import logging
import os
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from dotenv import load_dotenv

from routers.auth import router as auth_router
from routers.projects import router as projects_router
from routers.general import router as general_router

load_dotenv()

# --- Logging Setup -----------------------------------------------------------
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("project_architect.app")

app = FastAPI(title="Project Architect", version="1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",")],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def _unhandled(request: Request, exc: Exception):
    """Catch-all handler: log the full traceback server-side, but return a
    generic 500 to the client so internal details never leak."""
    log.exception("unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"error": "internal error"})


# --- Include Routers ---------------------------------------------------------
app.include_router(auth_router)
app.include_router(projects_router)
app.include_router(general_router)

if __name__ == "__main__":
    import uvicorn

    # Auto-reload is convenient but on Windows + OneDrive-synced folders it will
    # watch a huge tree and restart constantly (each restart prints a scary
    # KeyboardInterrupt mid-import — harmless, but noisy). So: default reload ON,
    # but scope the watcher to THIS app's own .py files only, and let RELOAD=0
    # turn it off entirely for a stable run.
    reload = os.getenv("RELOAD", "1") not in ("0", "false", "False")
    here = os.path.dirname(os.path.abspath(__file__))
    uvicorn.run(
        "app:app",
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "8000")),
        reload=reload,
        reload_dirs=[here] if reload else None,
        reload_includes=["*.py"] if reload else None,
    )

"""Miscellaneous API: health, model discovery, generation logs, live progress,
and serving the single-page app.

  - GET /healthz                              → liveness + which LLMs are configured
  - GET /api/models                           → providers and their available models
  - GET /api/logs/{id}                        → the saved AI outputs for a project
  - GET /api/logs/{id}/{log_id}               → one full log entry
  - GET /api/projects/{id}/progress           → Server-Sent Events live agent feed
  - GET /                                      → the index.html web app
"""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
import httpx
from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse

from . import utils

log = logging.getLogger("project_architect.routers.general")
router = APIRouter(tags=["general"])

HERE = Path(__file__).parent.parent
FRONTEND = HERE / "static"          # the single-page app lives in static/


@router.get("/healthz")
def healthz():
    """Liveness probe: reports the provider chain, the active model, which
    provider clients initialised, and whether web research is enabled."""
    head = utils.LLM_CHAIN[0] if utils.LLM_CHAIN else None
    return {
        "status": "ok",
        "chain": utils.LLM_CHAIN,
        "provider": head,
        "model": utils.model_for(head) if head else None,
        "clients": {p: utils.get_client(p) is not None for p in utils.LLM_CHAIN},
        "llm_configured": utils.get_llm_client() is not None,
        "web_research": utils.research_enabled(),
    }


@router.get("/api/models")
def list_models():
    """List each provider in the chain, whether it's reachable, its default
    model, and (for local Ollama) the models it currently has installed."""
    providers: dict[str, dict] = {}
    for p in utils.LLM_CHAIN:
        preset = utils._preset(p)
        info = {"available": utils.get_client(p) is not None,
                "default_model": utils.model_for(p), "models": []}
        if preset.get("local"):
            try:
                tags_url = utils.base_url(p).rstrip("/").removesuffix("/v1") + "/api/tags"
                r = httpx.get(tags_url, timeout=3)
                info["models"] = [m["name"] for m in r.json().get("models", [])]
                info["available"] = True
            except Exception as e:
                log.info("ollama tags unavailable: %s", e)
                info["available"] = False
        providers[p] = info
    return {"chain": utils.LLM_CHAIN, "providers": providers}


@router.get("/api/providers/{provider}/status")
def provider_status(provider: str):
    """Check whether a single provider is reachable and which models it has.

    Used by the UI to verify the local Ollama backup BEFORE starting a project,
    so it can show a 'please install / pull the model' popup instead of failing.
    Works for any provider — even ones not in the active chain (like Ollama)."""
    if provider not in utils.PROVIDERS:
        raise HTTPException(404, "unknown provider")
    preset = utils._preset(provider)
    info = {"provider": provider, "available": utils.get_client(provider) is not None,
            "models": []}
    if preset.get("local"):
        # A local client object always 'exists'; the real test is reaching it.
        info["available"] = False
        try:
            tags_url = utils.base_url(provider).rstrip("/").removesuffix("/v1") + "/api/tags"
            r = httpx.get(tags_url, timeout=3)
            info["models"] = [m["name"] for m in r.json().get("models", [])]
            info["available"] = True
        except Exception as e:
            log.info("%s not reachable: %s", provider, e)
    return info


@router.get("/api/logs/{thread_id}")
def get_logs(
    thread_id: str,
    include_output: bool = Query(False, description="Set true to include full LLM output text"),
    authorization: str | None = Header(None),
):
    """Return the generation log for a project — all LLM/CrewAI outputs per stage/version."""
    user = utils._require_user(authorization)
    if not utils.owns_project(user["id"], thread_id):
        raise HTTPException(404, "project not found")
    rows = utils.get_generation_logs(thread_id)
    if not include_output:
        for r in rows:
            r.pop("output", None)
    return {"thread_id": thread_id, "logs": rows}


@router.get("/api/logs/{thread_id}/{log_id}")
def get_log_entry(
    thread_id: str,
    log_id: int,
    authorization: str | None = Header(None),
):
    """Return a single generation log entry with the full output text."""
    user = utils._require_user(authorization)
    if not utils.owns_project(user["id"], thread_id):
        raise HTTPException(404, "project not found")
    rows = utils.get_generation_logs(thread_id)
    entry = next((r for r in rows if r["id"] == log_id), None)
    if not entry:
        raise HTTPException(404, "log entry not found")
    return entry


@router.get("/api/projects/{thread_id}/progress")
async def progress_stream(
    thread_id: str,
    since: int = Query(0, description="Resume from this event seq; pass -1 to tail only NEW events"),
    authorization: str | None = Header(None),
):
    """SSE stream of agent progress events for a running generation.

    The browser cannot set an Authorization header on a native EventSource, so the
    frontend consumes this with fetch()+ReadableStream and passes the token normally.
    Each event:  data: {"seq":3,"stage":"architect","agent":"Data Modeler","message":"...","ts":"..."}
    The cursor is driven by `seq` (not a counted index) so trimming the server-side
    buffer never causes skipped or duplicated events. Stream closes after a stage's
    "…complete" event or 90 s of silence.
    """
    user = utils._require_user(authorization)
    if not utils.owns_project(user["id"], thread_id):
        raise HTTPException(404, "project not found")

    async def event_generator():
        # since < 0 means "tail": start from the current head so only events
        # emitted after this connection are delivered (no stale-replay on refine).
        cursor = utils.progress_head(thread_id) if since < 0 else since
        silence = 0.0
        max_silence = 90.0  # seconds before auto-close
        interval = 0.4      # poll interval in seconds

        while silence < max_silence:
            events = utils.get_progress(thread_id, since=cursor)
            if events:
                silence = 0.0
                for evt in events:
                    yield f"data: {json.dumps(evt)}\n\n"
                    cursor = evt["seq"] + 1
                    if evt.get("message", "").lower().endswith("complete"):
                        yield "data: {\"done\": true}\n\n"
                        return
            else:
                silence += interval

            await asyncio.sleep(interval)

        yield "data: {\"done\": true, \"reason\": \"timeout\"}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/")
def index():
    """Serve the single-page web app (static/index.html)."""
    return FileResponse(FRONTEND / "index.html")

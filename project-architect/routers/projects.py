"""The pipeline controller — the API that drives a project through all 4 stages.

A "project" is one idea moving through Discovery → Architect → Implementer →
Builder. Each stage is a separate LangGraph (built in graph.py) that PAUSES at a
human-approval gate. This module:

  - POST /api/projects                 → create a project, run Discovery
  - GET  /api/projects                 → list the caller's projects
  - GET  /api/projects/{id}            → current state snapshot
  - POST /api/projects/{id}/respond    → approve / refine / answer / retry, which
                                          resumes the paused graph and, on approve,
                                          auto-starts the next stage
  - DELETE /api/projects/{id}          → delete a project

`_snapshot()` flattens the LangGraph state into the JSON the frontend renders.
Each stage uses its own checkpoint thread id (`{thread_id}-{stage}`) so the four
graphs don't clobber each other.
"""
from __future__ import annotations

import json
import logging
import threading
import uuid
from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from langgraph.types import Command

from . import utils
from . import spec
from .graph import (build_discovery_graph, build_architect_graph,
                    build_implementer_graph, build_builder_graph)

log = logging.getLogger("project_architect.routers.projects")
router = APIRouter(prefix="/api/projects", tags=["projects"])

graphs = {
    "discovery": build_discovery_graph(),
    "architect": build_architect_graph(),
    "implementer": build_implementer_graph(),
    "builder": build_builder_graph(),
}
_lock = threading.Lock()
MAX_IDEA_CHARS = 5000


class StartReq(BaseModel):
    """Body for creating a project: the idea + an optional provider/model override."""
    idea: str
    provider: str | None = None
    model: str | None = None


class RespondReq(BaseModel):
    """Body for advancing a project.

    action   : 'approve' | 'refine' | 'answer' | 'retry'
    feedback : refine notes (for action='refine')
    text     : the user's answer text (for discovery action='answer')
    """
    action: str
    feedback: str | None = None
    text: str | None = None
    override: bool = False   # approve despite spec-gate blocks (recorded in the audit)


def _config(thread_id: str, stage: str):
    """LangGraph config selecting this project's per-stage checkpoint thread."""
    return {"configurable": {"thread_id": f"{thread_id}-{stage}"}}


_STAGES_ORDER = ["discovery", "architect", "implementer", "builder"]
_ARTIFACT_KEY = {"architect": "architecture", "implementer": "implementation",
                 "builder": "build"}
_NEXT_STAGE = {s: _STAGES_ORDER[i + 1] for i, s in enumerate(_STAGES_ORDER[:-1])}


def _get_stage(thread_id: str):
    """Return the most advanced stage that has a checkpoint. Prefers later
    stages (implementer > architect > discovery). This is also used to detect
    a 'stuck' state where an upstream graph finished but its successor never
    started — the caller is expected to handle that via auto-advance."""
    for stg in reversed(_STAGES_ORDER):
        snap = graphs[stg].get_state(_config(thread_id, stg))
        if snap.created_at is not None:
            return stg
    return "discovery"


def _error_snapshot(thread_id: str, stage: str, message: str) -> dict:
    """Build a response describing a generation error so the frontend can show
    a retry affordance instead of a dead-end 'Generating…' screen."""
    stg = stage or _get_stage(thread_id)
    snap = graphs[stg].get_state(_config(thread_id, stg))
    values = snap.values or {}
    return {
        "thread_id": thread_id,
        "status": "error",
        "stage": values.get("current_stage", stg),
        "message": message or "An error occurred while generating this stage.",
        "state": {
            "idea": values.get("idea"),
            "conversation": values.get("conversation", []),
            "requirements": values.get("requirements"),
            "architecture": values.get("architecture"),
            "implementation": values.get("implementation"),
            "build": values.get("build"),
            "refine_history": values.get("refine_history", {}),
            "audit": values.get("audit", []),
            "research": values.get("research", {}),
            "spec_changes": values.get("spec_changes", []),
            "quality": values.get("quality", {}),
        },
    }


def _snapshot(thread_id: str):
    stg = _get_stage(thread_id)
    snap = graphs[stg].get_state(_config(thread_id, stg))
    values = snap.values
    pending = None
    for task in snap.tasks:
        if task.interrupts:
            pending = task.interrupts[0].value
            break

    done = not snap.next
    # If the graph is done but it is not the final stage, we are in a transition
    # gap (upstream finished, downstream not yet started). Surface the NEXT
    # stage so the frontend renders the right pipeline position.
    current_stage = (pending or {}).get("stage") if pending else values.get("current_stage", stg)
    is_fully_done = (stg == "builder" and done)

    resp = {
        "thread_id": thread_id,
        "status": "done" if is_fully_done else "awaiting_approval",
        "stage": current_stage,
        "state": {
            "idea": values.get("idea"),
            "conversation": values.get("conversation", []),
            "requirements": values.get("requirements"),
            "architecture": values.get("architecture"),
            "implementation": values.get("implementation"),
            "build": values.get("build"),
            "refine_history": values.get("refine_history", {}),
            "audit": values.get("audit", []),
            "research": values.get("research", {}),
            "spec_changes": values.get("spec_changes", []),
            "quality": values.get("quality", {}),
        },
    }
    if pending:
        for k, v in pending.items():
            if k != "stage":
                resp[k] = v
    else:
        # No interrupt pending but artifact may already exist in state (e.g.
        # during a transition gap). Fall back to state so the frontend doesn't
        # render the dead-end "Generating…" card.
        art = values.get(_ARTIFACT_KEY.get(stg, ""))
        if art and isinstance(art, dict) and art.get("content"):
            resp["artifact"] = art
    pend = _pending_artifacts(resp)
    try:
        resp["spec"] = spec.trace(values, pend)
        if resp["status"] == "awaiting_approval":
            resp["gate"] = spec.gate_check(resp["stage"], values, pend)
    except Exception as e:  # spec view must never break the main snapshot
        log.warning("spec trace failed for %s: %s", thread_id, e)
    return resp


def _pending_artifacts(resp: dict) -> dict:
    """The draft waiting at the current gate, keyed like the state artifacts."""
    stage = resp.get("stage")
    if stage == "discovery":
        return {"requirements": resp.get("message", "")} if resp.get("mode") == "ready" else {}
    art = resp.get("artifact") or {}
    if stage == "builder":
        return {"build": art} if art else {}
    key = _ARTIFACT_KEY.get(stage)
    return {key: art.get("content", "")} if key and art.get("content") else {}


@router.get("")
def list_my_projects(authorization: str | None = Header(None)):
    """List all projects owned by the signed-in user (most recent first)."""
    user = utils._require_user(authorization)
    return {"projects": utils.list_projects(user["id"])}


@router.post("")
def create_project(req: StartReq, authorization: str | None = Header(None)):
    """Create a project from an idea and run the Discovery stage to its first gate.

    Returns the initial snapshot (the first discovery question or brief)."""
    user = utils._require_user(authorization)
    idea = (req.idea or "").strip()
    if not idea:
        raise HTTPException(400, "idea is required")
    if len(idea) > MAX_IDEA_CHARS:
        raise HTTPException(413, f"idea too long (max {MAX_IDEA_CHARS} chars)")
    thread_id = uuid.uuid4().hex[:12]
    provider = (req.provider or "").strip().lower()
    llm = {"provider": provider, "model": (req.model or "").strip()} if provider in utils.PROVIDERS else {}
    log.info("create project %s by %s (llm=%s)", thread_id, user["username"], llm or "default")
    with _lock:
        graphs["discovery"].invoke({"idea": idea, "thread_id": thread_id, "llm": llm, "current_stage": "discovery"}, _config(thread_id, "discovery"))
    utils.add_project(user["id"], thread_id, idea)
    return _snapshot(thread_id)


@router.get("/{thread_id}")
def get_project(thread_id: str, authorization: str | None = Header(None)):
    """Return the current state snapshot for one of the caller's projects."""
    user = utils._require_user(authorization)
    if not utils.owns_project(user["id"], thread_id):
        raise HTTPException(404, "project not found")
    snap = graphs["discovery"].get_state(_config(thread_id, "discovery"))
    if snap.created_at is None:
        raise HTTPException(404, "project not found")
    return _snapshot(thread_id)


@router.delete("/{thread_id}")
def delete_project_route(thread_id: str, authorization: str | None = Header(None)):
    """Delete one of the caller's projects."""
    user = utils._require_user(authorization)
    if not utils.owns_project(user["id"], thread_id):
        raise HTTPException(404, "project not found")
    utils.delete_project(user["id"], thread_id)
    return {"status": "deleted"}


@router.get("/{thread_id}/spec")
def get_spec(thread_id: str, authorization: str | None = Header(None)):
    """Spec + traceability matrix + gate status for the project."""
    user = utils._require_user(authorization)
    if not utils.owns_project(user["id"], thread_id):
        raise HTTPException(404, "project not found")
    snap = _snapshot(thread_id)
    return {"spec": snap.get("spec"), "gate": snap.get("gate"), "stage": snap.get("stage")}


@router.get("/{thread_id}/spec/export")
def export_spec(thread_id: str, authorization: str | None = Header(None)):
    """Download the project as spec-sdlc-kit artifacts (docs/sdlc/<slug>/ + src/)
    — drop the zip into a repo and continue with /sdlc in Claude Code."""
    user = utils._require_user(authorization)
    if not utils.owns_project(user["id"], thread_id):
        raise HTTPException(404, "project not found")
    stg = _get_stage(thread_id)
    values = graphs[stg].get_state(_config(thread_id, stg)).values or {}
    done = _snapshot(thread_id)["status"] == "done"
    slug, data = spec.export_zip(values, values.get("current_stage", stg), done)
    try:
        spec.write_to_workspace(thread_id, values, values.get("current_stage", stg), done)
    except Exception as e:
        log.warning("workspace export failed for %s: %s", thread_id, e)
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{slug}-sdlc.zip"'})


class ChangeReq(BaseModel):
    """A requirement change request (dynamic requirements)."""
    change: str
    proposed: str | None = None   # the previewed spec (apply step)
    override: bool = False        # apply although the new spec fails lint (audited)


def _latest_values(thread_id: str) -> tuple[str, dict]:
    stg = _get_stage(thread_id)
    return stg, dict(graphs[stg].get_state(_config(thread_id, stg)).values or {})


def _propose_change(values: dict, change: str) -> str:
    old = (values.get("requirements") or {}).get("content", "")
    if utils.get_llm_client() is None:
        return spec.stub_change(old, change)
    chain, model = utils._chain_for(values)
    raw = utils.complete_llm([
        {"role": "system", "content": spec.CHANGE_OPS_SYSTEM},
        {"role": "user", "content": spec.ids_for_prompt(values) + "\n\n# Current approved spec\n" + old
         + "\n\n# CHANGE REQUEST\n" + change.strip()},
    ], stage="discovery", model=model, json_mode=True, chain=chain).strip()
    try:
        ops = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
    except Exception:
        raise RuntimeError("the agent did not return valid change operations")
    # The model only names WHAT changes; the code applies it and assigns the IDs,
    # so existing IDs can never be renumbered or silently dropped.
    return spec.apply_ops(old, ops)


@router.post("/{thread_id}/change/preview")
def preview_change(thread_id: str, req: ChangeReq, authorization: str | None = Header(None)):
    """Step 1 of a requirement change: propose the updated spec and show its impact
    (added / changed / withdrawn IDs and the design rows, tasks and tests that go stale).
    Nothing is changed yet."""
    user = utils._require_user(authorization)
    if not utils.owns_project(user["id"], thread_id):
        raise HTTPException(404, "project not found")
    if not (req.change or "").strip():
        raise HTTPException(400, "describe the change")
    _, values = _latest_values(thread_id)
    if not (values.get("requirements") or {}).get("content"):
        raise HTTPException(409, "The spec is not approved yet — answer in Discovery instead.")
    try:
        proposed = _propose_change(values, req.change)
    except Exception as e:
        log.warning("change preview failed for %s: %s", thread_id, e)
        raise HTTPException(502, f"The Product & Scrum agent could not update the spec ({type(e).__name__}). "
                                 "Check the model/API key and try again.")
    old = values["requirements"]["content"]
    return {"proposed": proposed, "impact": spec.impact(old, proposed, values),
            "from_version": values["requirements"].get("version", 1)}


@router.post("/{thread_id}/change/apply")
def apply_change(thread_id: str, req: ChangeReq, authorization: str | None = Header(None)):
    """Step 2: lock in the new spec version and re-run the pipeline from the Architect,
    which REVISES its previous design for the changed IDs (and so on downstream at
    each gate). The change, its impact and the user are recorded in the audit log."""
    user = utils._require_user(authorization)
    if not utils.owns_project(user["id"], thread_id):
        raise HTTPException(404, "project not found")
    proposed = (req.proposed or "").strip()
    if not proposed or not (req.change or "").strip():
        raise HTTPException(400, "change and proposed spec are required (run preview first)")
    stg, values = _latest_values(thread_id)
    old = (values.get("requirements") or {}).get("content", "")
    if not old:
        raise HTTPException(409, "The spec is not approved yet.")
    imp = spec.impact(old, proposed, values)
    if imp["no_op"]:
        raise HTTPException(409, "The proposed spec has no requirement changes.")
    blocking = [f"{i['id']}: {i['msg']}" for i in imp["lint"] if i["level"] == "block"]
    if blocking and spec.STRICT and not req.override:
        raise HTTPException(409, {"error": "spec_gate", "stage": "discovery", "blocking": blocking,
                                  "fix": "Rephrase the change so every criterion is a testable SHALL statement."})

    version = (values["requirements"].get("version") or 1) + 1
    note = spec.change_feedback(req.change, imp, version)
    rh = dict(values.get("refine_history", {}))
    for s in ("architect", "implementer", "builder"):
        rh[s] = list(rh.get(s, [])) + [note]
    entry = {"version": version, "change": req.change.strip(), "by": user["username"],
             "ts": utils._now(), "from_stage": stg,
             "added": [x["id"] for x in imp["added"]], "changed": [x["id"] for x in imp["changed"]],
             "removed": [x["id"] for x in imp["removed"]], "stale": imp["stale"],
             "override": bool(blocking)}
    new_state = {
        **values,
        "requirements": {"content": proposed, "version": version},
        "refine_history": rh,
        "spec_changes": list(values.get("spec_changes", [])) + [entry],
        "audit": list(values.get("audit", [])) + [{
            "stage": "discovery", "action": "change", "version": version,
            "feedback": req.change.strip() + (" [LINT OVERRIDE]" if blocking else ""), "ts": utils._now()}],
        "current_stage": "architect",
        "last_decision": {},
    }
    log.info("spec change v%s on %s by %s (from %s): %s", version, thread_id,
             user["username"], stg, entry)
    try:
        with _lock:
            # Persist the new spec on the (finished) Discovery thread first, so a
            # failed re-run + "retry" restarts the Architect from the NEW spec.
            graphs["discovery"].update_state(
                _config(thread_id, "discovery"),
                {k: new_state[k] for k in ("requirements", "refine_history", "spec_changes", "audit")},
                as_node="discovery_gate")
            for s in ("architect", "implementer", "builder"):
                graphs["architect"].checkpointer.delete_thread(f"{thread_id}-{s}")
            graphs["architect"].invoke(new_state, _config(thread_id, "architect"))
    except Exception as e:
        log.exception("change apply failed for %s: %s", thread_id, e)
        return _error_snapshot(thread_id, "architect", str(e))
    out = _snapshot(thread_id)
    utils.touch_project(thread_id, out["status"])
    return out


def _start_next_stage(thread_id: str, from_stage: str, source_state: dict) -> str | None:
    """Transition to the next pipeline stage. Returns the next stage name, or
    None if there is no next stage. Safe to call repeatedly — if the next
    graph already has a checkpoint, it is treated as already started."""
    order = _STAGES_ORDER
    try:
        idx = order.index(from_stage)
    except ValueError:
        return None
    if idx + 1 >= len(order):
        return None
    nxt = order[idx + 1]
    next_state = dict(source_state)
    next_state["current_stage"] = nxt
    cfg = _config(thread_id, nxt)
    # If the next graph already ran, don't re-invoke (avoids clobbering state).
    existing = graphs[nxt].get_state(cfg)
    if existing.created_at is not None and existing.next:
        log.info("stage %s already in progress for %s", nxt, thread_id)
        return nxt
    log.info("%s complete, starting %s for %s", from_stage, nxt, thread_id)
    graphs[nxt].invoke(next_state, cfg)
    return nxt


@router.post("/{thread_id}/respond")
def respond(thread_id: str, req: RespondReq, authorization: str | None = Header(None)):
    """Advance a project at its current gate.

    Resumes the paused stage graph with the user's decision:
      - 'answer'  : submit discovery answers (loops discovery)
      - 'approve' : accept the artifact; auto-starts the NEXT stage
      - 'refine'  : regenerate this stage with feedback
      - 'retry'   : re-run a failed/stuck generation
    Also self-heals 'stuck' projects where a stage finished but its successor
    never started. Returns the fresh snapshot."""
    user = utils._require_user(authorization)
    if not utils.owns_project(user["id"], thread_id):
        raise HTTPException(404, "project not found")
    if req.action not in ("approve", "refine", "answer", "retry"):
        raise HTTPException(400, "action must be 'approve', 'refine', 'answer', or 'retry'")

    stg = _get_stage(thread_id)
    snap = graphs[stg].get_state(_config(thread_id, stg))
    if snap.created_at is None:
        raise HTTPException(404, "project not found")

    # --- Stuck-project recovery ------------------------------------------------
    # If the current stage graph has finished but the NEXT stage never started
    # (e.g. a crash during transition), the previous code returned 409 and the
    # project was permanently stuck. Instead, detect the gap and resume the
    # forward transition automatically. This also powers the "retry" action.
    if not snap.next:
        order = _STAGES_ORDER
        is_last = (stg == order[-1])
        if is_last:
            # Already fully complete — nothing to do.
            out = _snapshot(thread_id)
            utils.touch_project(thread_id, out["status"])
            return out
        # Forward the project to the next stage instead of 409'ing.
        log.info("respond %s: %s finished with no next, auto-advancing", thread_id, stg)
        try:
            with _lock:
                _start_next_stage(thread_id, stg, snap.values)
        except Exception as e:
            log.exception("auto-advance failed for %s: %s", thread_id, e)
            return _error_snapshot(thread_id, stg, str(e))
        out = _snapshot(thread_id)
        utils.touch_project(thread_id, out["status"])
        return out

    # --- Spec-driven gate ---------------------------------------------------------
    # 'approve' only passes when the spec (Discovery) / its traceability
    # (Architect, Implementer) / its tests (Builder) are complete. A user may
    # override explicitly; the override is written to the audit trail.
    if req.action == "approve":
        cur = _snapshot(thread_id)
        gate = cur.get("gate") or {"ok": True}
        if not gate.get("ok") and not req.override:
            raise HTTPException(409, {"error": "spec_gate", "stage": cur.get("stage"),
                                      "blocking": gate["blocking"], "fix": gate["fix"]})
        if not gate.get("ok"):
            log.warning("spec gate OVERRIDDEN by %s on %s at %s: %s", user["username"],
                        thread_id, cur.get("stage"), gate["blocking"])
            req.feedback = "[SPEC GATE OVERRIDE] " + "; ".join(gate["blocking"])

    # --- Normal approve / refine / answer --------------------------------------
    decision = {
        "action": "approve" if req.action == "retry" else req.action,
        "feedback": req.feedback or "",
        "text": req.text or "",
    }
    log.info("respond %s action=%s stage=%s", thread_id, req.action, stg)
    try:
        with _lock:
            graphs[stg].invoke(Command(resume=decision), _config(thread_id, stg))
            new_snap = graphs[stg].get_state(_config(thread_id, stg))
            if not new_snap.next:
                _start_next_stage(thread_id, stg, new_snap.values)
    except Exception as e:
        log.exception("respond failed for %s at %s: %s", thread_id, stg, e)
        return _error_snapshot(thread_id, stg, str(e))

    out = _snapshot(thread_id)
    utils.touch_project(thread_id, out["status"])
    return out

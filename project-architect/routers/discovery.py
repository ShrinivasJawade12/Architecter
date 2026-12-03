"""Discovery stage implementation: prompts, generation, node, and gate routing."""
from __future__ import annotations

import json
import re
import logging
import os
from . import utils
from . import spec

log = logging.getLogger("project_architect.discovery")

_DISCOVERY_SYSTEM = (
    "You are the DISCOVERY stage of Project Architect — a sharp product & "
    "technical interviewer. Your job is to turn a vague idea into COMPLETE, "
    "unambiguous requirements BEFORE any design happens.\n"
    "Drill down on what is still unknown: goal & success criteria, target users, "
    "the core features, the data/entities, scale & performance, integrations, "
    "constraints (budget, compliance), and explicit non-goals.\n"
    "ALWAYS ask explicitly about the PREFERRED TECH STACK — programming language(s), "
    "backend framework, frontend framework, database, and hosting/deployment target — "
    "offering concrete, realistic options for each (and an 'Other' is added "
    "automatically). If the user defers or says 'you decide', record a sensible "
    "recommended stack under '## Open Assumptions' and move on.\n"
    "NEVER re-ask something the user already answered; build on their answers.\n"
    "CONVERGE — do not interrogate endlessly. STOP asking and return status=ready "
    "with the brief as soon as ANY of these is true: (a) you have enough to design "
    "confidently; (b) the user defers to you ('you assume', 'I'm new', 'you decide', "
    "'take your assumptions', 'whatever you think'); or (c) you have already asked "
    "across 2-3 turns. When details are still missing, DO NOT keep asking — make "
    "reasonable, explicit assumptions and record them under '## Open Assumptions' in "
    "the brief.\n\n"
    "Respond ONLY as a JSON object — one of these two shapes:\n"
    "1) Still gathering info:\n"
    '   {"status":"asking","questions":[{"question":"<text>",'
    '"options":["<opt1>","<opt2>","<opt3>"],"multi":false}, ...]}\n'
    "   Ask 3-5 focused questions. For EACH question, give 2-4 concise, REALISTIC "
    "suggested options the user can click. The UI automatically adds an 'Other' "
    "free-text choice, so NEVER add your own 'Other'/'None' option. Set "
    '"multi":true only when several options can sensibly apply together. Make '
    "options specific, mutually distinct, and grounded in the idea + research.\n"
    "2) Ready to design:\n"
    '   {"status":"ready","message":"<markdown Requirements Brief>"}\n'
    "   The brief has sections: ## Goal, ## Users, ## Core Features, "
    "## High-Level Flow (a Mermaid flowchart of the main user journeys), ## Data, "
    "## Tech Stack (language, backend, frontend, database, hosting — the chosen or "
    "recommended stack), ## Integrations, ## Constraints, ## Non-Goals, "
    "## Open Assumptions."
) + spec.DISCOVERY_CONTRACT


def _option_text(o) -> list[str]:
    """Normalise one option the model returned into plain label string(s).

    Handles: plain strings; {"label"/"value"/"text"} dicts; nested lists; and a
    whole list serialised into one string ("['a', 'b']" or '["a","b"]')."""
    import ast
    if o is None:
        return []
    if isinstance(o, dict):
        v = o.get("label") or o.get("text") or o.get("value") or o.get("option") or ""
        return _option_text(v) if not isinstance(v, dict) else []
    if isinstance(o, (list, tuple)):
        return [t for x in o for t in _option_text(x)]
    s = str(o).strip()
    if len(s) > 1 and (s[0] == "[" or (s[0] == "{" and s[-1] == "}")):
        parsed = None
        try:
            parsed = json.loads(s)
        except Exception:
            try:
                parsed = ast.literal_eval(s)  # safe: literals only
            except Exception:
                parsed = None
        if isinstance(parsed, (list, tuple, dict)):
            return _option_text(parsed)
        s = s.strip("[]{}")  # unparseable bracketed text: split on quotes/commas
        parts = [p.strip(" '\"") for p in re.split(r"['\"]\s*,\s*['\"]", s)]
        return [p for p in parts if p]
    s = s.strip(" '\"")
    return [s] if s else []


def _clean_questions(raw_qs) -> list[dict]:
    out = []
    for q in (raw_qs or []):
        if not isinstance(q, dict):
            continue
        text = str(q.get("question") or "").strip()
        if not text:
            continue
        opts = list(dict.fromkeys(t[:200] for t in _option_text(q.get("options"))))[:4]
        out.append({"question": text, "options": opts, "multi": bool(q.get("multi"))})
    return out[:6]


def _questions_to_md(questions: list[dict]) -> str:
    lines = []
    for i, q in enumerate(questions, 1):
        lines.append(f"{i}. {q['question']}")
        if q.get("options"):
            lines.append("   - " + " · ".join(q["options"]) + " · _or your own_")
    return "\n".join(lines)


def _parse_discovery(raw: str) -> dict:
    raw = raw.strip()
    try:
        data = json.loads(raw)
        status = data.get("status", "asking")
        message = (data.get("message") or "").strip()
        questions = _clean_questions(data.get("questions"))
        if status == "ready" and message:
            return {"status": "ready", "message": message, "questions": []}
        if status == "asking" and (questions or message):
            return {"status": "asking",
                    "message": message or _questions_to_md(questions),
                    "questions": questions}
    except Exception:
        pass
    return {"status": "asking", "questions": [],
            "message": raw or "Tell me more about what you're trying to build."}


def _discovery_stub(state: dict) -> dict:
    answered = sum(1 for t in state.get("conversation", []) if t["role"] == "user")
    if answered < 1:
        questions = [
            {"question": "Who are the primary users?",
             "options": ["Solo developers", "Small teams", "Enterprise", "General consumers"],
             "multi": True},
            {"question": "What is the most important core feature?",
             "options": ["Data processing", "Automation", "Search/retrieval", "Reporting"],
             "multi": False},
            {"question": "Where should it run?",
             "options": ["Local machine", "Single cloud VM", "Serverless", "Kubernetes"],
             "multi": False},
            {"question": "Any hard constraints?",
             "options": ["Low budget", "Specific tech stack", "Compliance/security", "No constraints"],
             "multi": True},
        ]
        return {"status": "asking", "questions": questions,
                "message": "_(stub interview — set GROQ_API_KEY for a real one)_\n\n"
                           + _questions_to_md(questions)}
    return {"status": "ready", "questions": [], "message": (
        "## Goal\n" + state.get("idea", "") + "\n\n"
        "## Users\n- (from your answers)\n\n"
        "## Core Features\n- Feature A\n- Feature B\n\n"
        "## Requirements\n"
        "### REQ-1: Submit an item\n"
        "As a **user**, I want **to submit an item**, so that **it is stored**.\n"
        "- **AC-1.1** WHEN a valid item is submitted, the system SHALL store it and return its id.\n"
        "- **AC-1.2** IF the item is empty, THEN the system SHALL reject it with a validation error.\n\n"
        "## Non-Functional Requirements\n"
        "| ID | Area | Requirement (measurable) |\n|---|---|---|\n"
        "| NFR-1 | Performance | The system SHALL respond in under 300 ms (p95). |\n\n"
        "## High-Level Flow\n```mermaid\nflowchart TD\n    A[User] --> B[System]\n```\n\n"
        "## Data\n- Core entities captured during discovery\n\n"
        "## Integrations\n- n8n automation\n\n"
        "## Constraints\n- (stub)\n\n"
        "## Non-Goals\n- (stub)\n\n"
        "## Open Assumptions\n- _(stub output — set GROQ_API_KEY for a real brief)_")}


_SPEC_WRITER = (
    "You are the SPEC WRITER (Product + Scrum agent). Convert the requirements brief "
    "into a formal, testable specification. Output ONLY these two Markdown sections, "
    "nothing else:\n" + spec.DISCOVERY_CONTRACT.split("include:\n", 1)[-1]
)


def _ensure_spec(brief: str, chain, model) -> str:
    """Guarantee the brief carries REQ/AC/NFR IDs. If the interviewer dropped them,
    a focused spec-writer call derives them from the brief and inserts them after
    '## Core Features' (or appends). Never silently passes: if this fails too, the
    Discovery gate blocks approval."""
    if spec.parse_spec(brief)["reqs"]:
        return brief
    try:
        sec = utils.complete_llm(
            [{"role": "system", "content": _SPEC_WRITER},
             {"role": "user", "content": "# Requirements Brief\n" + brief}],
            stage="discovery", model=model, chain=chain).strip()
    except Exception as e:
        log.warning("spec writer failed (%s)", e)
        return brief
    if not spec.parse_spec(sec)["reqs"]:
        return brief
    m = re.search(r"^##\s+(High-Level Flow|Data)\b", brief, re.M)
    if m:
        return brief[:m.start()] + sec + "\n\n" + brief[m.start():]
    return brief.rstrip() + "\n\n" + sec


def generate_discovery(state: dict) -> dict:
    if utils.get_llm_client() is None:
        return _discovery_stub(state)

    messages = [
        {"role": "system", "content": _DISCOVERY_SYSTEM},
        {"role": "user", "content": "# Idea\n" + state.get("idea", "")},
    ]
    web = utils.digest_research(state.get("research", {}).get("discovery") or [])
    if web:
        messages.append({"role": "user", "content":
                         "# Web Research (live from the net) — use it to ask "
                         "sharper, better-informed questions\n" + web})
    answers = []
    for turn in state.get("conversation", []):
        role = "assistant" if turn["role"] == "agent" else "user"
        messages.append({"role": role, "content": turn["content"]})
        if turn["role"] == "user":
            answers.append((turn.get("content") or "").lower())

    _DEFER = ("you assume", "your assum", "you decide", "i'm new", "i am new",
              "im new", "take your", "whatever you", "you choose", "up to you",
              "you pick", "no idea", "not sure", "dont know", "don't know")
    deferred = any(any(d in a for d in _DEFER) for a in answers)
    max_turns = int(os.getenv("DISCOVERY_MAX_TURNS", "3"))
    if deferred or len(answers) >= max_turns:
        messages.append({"role": "user", "content":
                         "You now have enough to proceed. Respond with "
                         '{"status":"ready", ...} and a complete Requirements '
                         "Brief, filling any gaps with reasonable, explicit "
                         "assumptions under '## Open Assumptions'. Do NOT ask more "
                         "questions. The brief MUST include '## Requirements' "
                         "(### REQ-n blocks, each with **AC-n.m** EARS criteria "
                         "containing SHALL) and '## Non-Functional Requirements' "
                         "(an NFR-n table) exactly as the SPEC CONTRACT says."})
    # Put the spec contract last so it is never lost behind the long instructions.
    messages.append({"role": "system", "content": spec.DISCOVERY_CONTRACT.strip()})

    try:
        chain, model = utils._chain_for(state)
        raw = utils.complete_llm(messages, stage="discovery", model=model,
                                 json_mode=True, chain=chain)
        turn = _parse_discovery(raw)
        if turn["status"] == "ready":
            turn["message"] = _ensure_spec(turn["message"], chain, model)
        return turn
    except Exception as e:
        log.warning("generate_discovery failed (%s); using offline stub", e)
        return _discovery_stub(state)


# --- LangGraph Nodes and Routes ----------------------------------------------
def _for_stage_research(stage: str, state: dict) -> list[dict]:
    if stage != "discovery":
        return []
    try:
        idea = (state.get("requirements") or {}).get("content") if state.get("requirements") else (state.get("idea") or "")
        idea = idea[:300]
        deep_search = os.getenv("DEEP_RESEARCH", "0") in ("1", "true", "True")
        if deep_search:
            angles = ["requirements", "common pitfalls and constraints"]
            merged, seen = [], set()
            for angle in angles[:3]:
                for it in utils.search_web(utils.search_query(idea, angle), 4):
                    key = it.get("url") or it.get("title")
                    if key and key not in seen:
                        seen.add(key)
                        merged.append(it)
            if merged:
                return merged[:10]
        return utils.search_web(utils.search_query(idea, "requirements and key considerations"))
    except Exception as e:
        log.warning("research for_stage(%s) failed: %s", stage, e)
        return []


def discovery_node(state: dict):
    store = dict(state.get("research", {}))
    store["discovery"] = _for_stage_research("discovery", state)
    ctx = {**state, "research": store}
    turn = generate_discovery(ctx)
    return {"discovery_turn": turn, "research": store, "current_stage": "discovery"}


def discovery_gate(state: dict):
    from langgraph.types import interrupt
    turn = state["discovery_turn"]
    decision = interrupt({
        "stage": "discovery",
        "mode": turn["status"],
        "message": turn["message"],
        "questions": turn.get("questions", []),
    })
    conv = list(state.get("conversation", []))
    conv.append({"role": "agent", "content": turn["message"]})
    if decision.get("text"):
        conv.append({"role": "user", "content": decision["text"]})

    update = {"conversation": conv, "last_decision": decision}
    version = (state.get("requirements") or {}).get("version")
    if turn["status"] == "ready" and decision.get("action") == "approve":
        prev = state.get("requirements")
        req_version = (prev["version"] + 1) if prev else 1
        req = {"content": turn["message"], "version": req_version}
        update["requirements"] = req
        version = req["version"]
        # Log the final approved requirements brief
        thread_id = state.get("thread_id", "unknown")
        utils.log_generation(thread_id, "discovery", req_version, "single_llm", turn["message"])
    else:
        # Log each Q&A turn so the full discovery conversation is reviewable
        thread_id = state.get("thread_id", "unknown")
        turn_num = len([t for t in conv if t.get("role") == "agent"])
        utils.log_generation(thread_id, "discovery", turn_num, "single_llm", turn["message"])

    audit_entry = {
        "stage": "discovery",
        "action": decision.get("action"),
        "version": version,
        "feedback": decision.get("feedback") or decision.get("text") or "",
        "ts": utils._now()
    }
    update["audit"] = list(state.get("audit", [])) + [audit_entry]
    return update


def discovery_route(state: dict) -> str:
    turn = state.get("discovery_turn", {})
    dec = state.get("last_decision", {})
    if turn.get("status") == "ready" and dec.get("action") == "approve":
        return "approve"
    return "loop"

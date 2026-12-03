"""Implementer stage: turns an approved system design into an exhaustive,
step-by-step build guide so any developer can implement it."""
from __future__ import annotations

import logging
import os
import textwrap
from . import utils
from . import spec
from . import deep_agent

try:
    from crewai import Agent, Task, Crew, Process
    CREWAI_AVAILABLE = True
except ImportError:
    CREWAI_AVAILABLE = False

log = logging.getLogger("project_architect.implementer")

# ---------------------------------------------------------------------------
# Rules shared with the reflection / review pass
# ---------------------------------------------------------------------------
_SYSTEM_RULES = (
    "RULES:\n"
    "1. Build exactly what the approved spec and design require — every file, function and "
    "endpoint serves a spec ID. Never re-design: the Architect already chose the stack, "
    "components and data model.\n"
    "2. Be precise: exact package versions, commands, function signatures, env var names, "
    "table/column names, HTTP codes and error messages.\n"
    "3. Describe logic, not code: step-by-step behaviour, validation, error handling and edge cases.\n"
    "4. Be complete but not padded — length follows the size of the spec. Never write "
    "'similar to above'.\n"
    "5. A missing detail goes under '## Assumptions'. Output only the requested sections."
)

_SYSTEM_PROMPT = (
    "You are the DEVELOPER agent. Turn the approved design into an implementation plan the "
    "Tester agent can build and test from.\n\n" + _SYSTEM_RULES + "\n\n"
    "SECTIONS (in this order):\n"
    "## 1. Project Setup — runtime versions, scaffold commands, dependencies (name, version, why), "
    "environment variables.\n"
    "## 2. File Structure — the full tree in a code block, one comment per file.\n"
    "## 3. File-by-File Logic — `### <path>` per file: purpose; data structures (fields, types, "
    "validation); each function's signature and step-by-step logic with errors and edge cases; "
    "routes (method, path, auth, request, responses); which spec IDs it implements.\n"
    "## 4. Database Schema — tables, columns with types and constraints, indexes (with reason).\n"
    "## 5. API Reference — table | Method | Path | Auth | Request | Success | Errors | Spec IDs |.\n"
    "## 6. Automation Workflow — only if the spec needs automation: n8n-style nodes and a Mermaid "
    "`flowchart TD`; otherwise write 'Not required by the spec'.\n"
    "## 7. Run & Deploy — exact local and container commands.\n"
    "## 8. Test Plan — per AC/NFR: test name (test_ac_1_1_<behaviour>), input, expected result.\n"
    "MERMAID: alphanumeric node IDs, quoted labels, `A -->|label| B` edges, no `<`/`>` in labels."
) + spec.PLAN_CONTRACT

# Sectioned generation: one focused LLM call per section, then stitched (keeps each
# request inside the model's limits). Each entry is (exact heading, guidance).
_SECTIONS: list[tuple[str, str]] = [
    ("## 1. Project Setup",
     "Runtime versions, scaffold commands, every dependency (name, version, why), every "
     "environment variable (name, purpose, example)."),
    ("## 2. File Structure",
     "The complete directory tree in a code block, with a one-line comment per file."),
    ("## 3. File-by-File Logic",
     "A `### <path>` sub-heading for EVERY file in the tree: purpose; data structures; each "
     "function's signature and step-by-step logic including validation, errors (HTTP code + "
     "message) and edge cases; routes; and the spec IDs the file implements."),
    ("## 4. Database Schema",
     "Every table: columns with types and PK/FK/UNIQUE/NOT NULL/DEFAULT, relationships, and "
     "indexes with the query they serve."),
    ("## 5. API Reference",
     "Table | Method | Path | Auth | Request | Success | Errors | Spec IDs |, then a short "
     "walkthrough of the most complex endpoint."),
    ("## 6. Automation Workflow",
     "Only if the spec requires automation: each n8n-style node (trigger, input, output) and a "
     "Mermaid `flowchart TD` with labelled edges. Otherwise write 'Not required by the spec'."),
    ("## 7. Run & Deploy",
     "Exact commands for local run, tests, container build and run, and a smoke check."),
    ("## 8. Test Plan",
     "For every AC and NFR: test name test_ac_<n>_<m>_<behaviour> (or test_nfr_<n>_…), input, "
     "expected result. Plus one end-to-end scenario."),
    ("## 9. Task Breakdown & Traceability",
     "A numbered task list T-1 … T-n; each task names the file(s) it touches and the spec IDs it "
     "satisfies, e.g. `T-1 (AC-1.1, AC-1.2) — routers/auth.py: …`. Then a Markdown table "
     "| Requirement | Task(s) | Test(s) | with ONE row for EVERY AC-* and NFR-* ID listed under "
     "'Spec IDs' in the context. Tests are named after the criterion (test_ac_1_1_…)."),
]


# ---------------------------------------------------------------------------
# Per-agent task prompts for CrewAI
# ---------------------------------------------------------------------------
_BACKEND_ENGINEER_TASK = (
    "You are the SENIOR BACKEND ENGINEER on this implementation crew.\n\n"
    "Your job: design the complete backend implementation blueprint for the system "
    "described in the context below. Focus on server-side logic, APIs, and database.\n\n"
    "Deliver ALL of the following — be hyper-specific:\n\n"
    "1. **Project Setup** — exact runtime versions, CLI scaffold commands, every "
    "dependency with its purpose (name + version + why), every environment variable.\n\n"
    "2. **Complete File & Folder Structure** — full directory tree in a fenced code block "
    "with a one-line comment per file.\n\n"
    "3. **Backend File-by-File Logic** — for EVERY backend file (app entry, routers, "
    "services, models, db layer, middleware, utils):\n"
    "   - Purpose, imports, data structures (every field typed and explained),\n"
    "   - Every function: name, signature, step-by-step internal logic algorithm, "
    "validation rules, exact error codes and messages, edge cases,\n"
    "   - Exact DB operations: table, columns, JOINs, WHERE clauses, ORDER BY,\n"
    "   - Route definitions: method, path, auth guard, request/response shape field by field.\n\n"
    "4. **Database Schema** — every table: name, every column (type, PK/FK/UNIQUE/NOT NULL/"
    "DEFAULT, business meaning), all relationships, all indexes with justification.\n\n"
    "5. **API Endpoint Reference** — Markdown table + paragraph walkthrough for the "
    "2-3 most complex endpoints.\n\n"
    "Stay grounded in the approved architecture. Do not invent components not in the design.\n"
    "Output only the 5 sections above. No preamble."
)

_DEVOPS_ENGINEER_TASK = (
    "You are the DEVOPS & QA ENGINEER on this implementation crew.\n\n"
    "Your job: design the automation, deployment, and testing blueprint for the system "
    "described in the context below.\n\n"
    "Deliver ALL of the following — be hyper-specific:\n\n"
    "1. **Frontend File-by-File Logic** — for EVERY frontend file (components, pages, "
    "stores, utils, entry points):\n"
    "   - Purpose, imports, data structures,\n"
    "   - Every function/component: step-by-step internal logic, event handlers "
    "(what user actions trigger what logic, what API calls are made, how responses "
    "are rendered, what loading/error states are shown),\n"
    "   - How this file connects to others.\n\n"
    "2. **n8n / Automation Workflow Guide** — describe every n8n node (trigger type, "
    "webhook URLs, expected payloads, credentials, data flow between nodes). Then produce "
    "a HIGHLY DETAILED Mermaid `flowchart TD` inside a ```mermaid block. Each node MUST "
    "represent a real n8n node with its exact name and what data it processes. Label every "
    "edge with the exact JSON payload or trigger condition that flows through it.\n"
    "   MERMAID RULES: alphanumeric node IDs only, wrap labels with spaces in double quotes, "
    "use `A -->|label| B` for edges, no `<` or `>` inside labels, no Markdown inside block.\n\n"
    "3. **Running & Deployment** — exact local dev commands, Docker build/run commands, "
    "environment-specific notes, verification steps to confirm the system is working.\n\n"
    "4. **Testing & Verification Plan** — test framework (and why), for every critical "
    "function: what to test, sample input, expected output, edge cases. Integration test: "
    "describe the full end-to-end flow. Manual verification checklist.\n\n"
    "Stay grounded in the approved architecture. Do not invent components not in the design.\n"
    "Output only the 4 sections above. No preamble."
)

_LEAD_IMPLEMENTER_SYNTHESIS = (
    "You are the LEAD IMPLEMENTER. Your crew has already produced:\n"
    "- A complete backend implementation blueprint (setup, file structure, backend "
    "file-by-file logic, DB schema, API reference) from the Backend Engineer.\n"
    "- A complete DevOps and QA blueprint (frontend logic, n8n automation, deployment, "
    "testing) from the DevOps/QA Engineer.\n\n"
    "Their outputs are available to you as task context above.\n\n"
    "Your job: synthesise BOTH crew reports into ONE final, unified implementation "
    "document. Incorporate ALL details from both reports — do NOT discard, summarise, "
    "or skip anything. Merge them into the required output contract sections below.\n\n"
)


# ---------------------------------------------------------------------------
# Stub used when no LLM key is configured
# ---------------------------------------------------------------------------
def _stub_content(state: dict, feedback: list) -> str:
    idea = state.get("idea", "your idea")
    arch = (state.get("architecture") or {}).get("content", "")
    arch_preview = arch[:300] + "…" if len(arch) > 300 else arch
    note = (
        f"\n> _Regenerated after feedback:_ "
        f"{'; '.join(f for f in feedback if f)}\n"
        if feedback else ""
    )
    body = f"""## 1. Project Setup & Prerequisites
- Python 3.12+, pip, virtualenv
- `python -m venv .venv && .venv/Scripts/activate`
- `pip install fastapi uvicorn httpx python-dotenv`

## 2. Complete File & Folder Structure
```
project/
├── app.py              # FastAPI entry point
├── routers/
│   └── api.py          # API route handlers
├── models/
│   └── schemas.py      # Pydantic request/response models
├── db.py               # Database connection & queries
├── .env                # Environment variables
├── requirements.txt    # Pinned dependencies
└── index.html          # Frontend SPA
```
{note}
## 3. File-by-File Implementation Blueprint
### `app.py`
- Import FastAPI, mount static files, include routers
- `def lifespan(app)` → initialize DB on startup

### `routers/api.py`
- `@router.post("/api/start")` → main entry endpoint
- `@router.get("/api/status/{{id}}")` → check processing status

### `models/schemas.py`
- `class StartRequest(BaseModel): idea: str`
- `class StatusResponse(BaseModel): id: str, status: str, result: dict`

### `db.py`
- `def init_db()` → CREATE TABLE statements
- `def insert_record(...)` → parameterized INSERT
- `def get_record(id)` → SELECT by primary key

## 4. Database Setup & Migration
```sql
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    idea TEXT NOT NULL,
    status TEXT DEFAULT 'pending',
    result TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
```

## 5. API Endpoint Reference
| Method | Path | Auth | Request Body | Response |
|--------|------|------|-------------|----------|
| POST | /api/start | No | `{{"idea":"..."}}` | `{{"id":"...","status":"pending"}}` |
| GET | /api/status/{{id}} | No | — | `{{"id":"...","status":"...","result":{{}}}}` |

## 6. n8n / Automation Workflow Guide
Create a Webhook node → HTTP Request node → respond with result.
Payload: `{{"idea": "..."}}`

## 7. Running & Deployment
```bash
uvicorn app:app --reload --port 8000
```

## 8. Testing & Verification Plan
```bash
curl -X POST http://localhost:8000/api/start -H "Content-Type: application/json" -d '{{"idea":"test"}}'
```

> _(Stub output — set GROQ_API_KEY for a real implementation guide based on: {arch_preview})_
"""
    return textwrap.dedent(body).strip()




def _build_context_prompt(state: dict, feedback: list) -> str:
    """Assemble the context string for every agent task.

    The approved system design is the primary (and largest) input here; it plus
    the requirements brief, discovery chat, and any prior draft are passed through
    utils.compress_context() — split + summarised, never truncated — so the prompt
    stays under the model's per-request token limit instead of 413-ing."""
    chain, model = utils._chain_for(state)
    provider = chain[0] if chain else "groq"
    stage_model = utils.model_for(provider, "implementer") or model or ""
    budget = utils.context_budget_for(stage_model)  # scales to this model's TPM

    parts = []

    idea = state.get("idea", "")
    if idea:
        parts.append(f"# Project Idea\n{idea}")  # short — kept verbatim

    # The system design is the core input — give it its own (larger) budget.
    arch = state.get("architecture")
    if arch and arch.get("content"):
        design = utils.compress_context(arch["content"], budget, chain, model,
                                        "Approved system design")
        parts.append("# Approved System Design (from Architect)\n" + design)

    # Requirements brief + discovery conversation → one compressed "Background".
    bg = []
    req = state.get("requirements")
    if req and req.get("content"):
        bg.append("## Approved Requirements Brief (from Discovery)\n" + req["content"])
    conv = state.get("conversation", []) or []
    chat_lines = []
    for t in conv:
        who = "User" if t.get("role") == "user" else "Assistant"
        c = (t.get("content") or "").strip()
        if c:
            chat_lines.append(f"{who}: {c}")
    if chat_lines:
        bg.append("## Discovery Conversation History\n" + "\n".join(chat_lines))
    if bg:
        background = utils.compress_context("\n\n".join(bg), budget // 2, chain, model,
                                            "Requirements & discovery")
        parts.append("# Background\n" + background)

    ids = spec.ids_for_prompt(state)
    if ids:
        parts.append(ids)  # verbatim — every ID must be traced to a task

    if feedback:
        rounds = "\n".join(f"{i}. {f}" for i, f in enumerate(feedback, 1) if f)
        prev = utils.compress_context(state.get("implementation", {}).get("content", ""),
                                      budget // 2, chain, model, "Previous implementation draft")
        parts.append("# Previous Implementation Draft (condensed)\n" + prev)
        parts.append(
            "# Reviewer Feedback — address EVERY point in the revised output\n" + rounds
        )

    deep = deep_agent.research_block(state, "implementer")
    if deep:
        parts.append(deep)

    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# Main generation function
# ---------------------------------------------------------------------------
def generate_implementer(state: dict) -> str:
    feedback = state.get("refine_history", {}).get("implementer", [])
    context_prompt = _build_context_prompt(state, feedback)

    if utils.get_llm_client() is None:
        return _stub_content(state, feedback), "stub"

    chain, model = utils._chain_for(state)
    provider = chain[0] if chain else "groq"
    # A model the user picked in the UI (model) wins over the stage default.
    llm_model = model or utils.model_for(provider, "implementer")

    thread_id = state.get("thread_id", "unknown")
    utils.emit_progress(thread_id, "implementer", "system", "Starting implementer stage")

    # ── Sectioned generation (primary) ────────────────────────────────────────
    # One focused LLM call per section, then stitched — so the blueprint can be
    # long and complete even though a single request's output is TPM-capped.
    if os.getenv("IMPLEMENTER_SECTIONED", "1") not in ("0", "false", "False"):
        try:
            def _on_section(heading: str):
                utils.emit_progress(thread_id, "implementer", "Builder",
                                    "Writing " + heading.lstrip("# ").strip())
            content = utils.generate_sectioned(
                "implementer", _SYSTEM_PROMPT, context_prompt, _SECTIONS,
                chain, model, on_section=_on_section)
            # NOTE: no whole-document reflect pass here — the full stitched blueprint
            # (sum of all sections) far exceeds a single request's token budget, so
            # reflecting on it at once would 413. Each section is already generated
            # under the full system rules. Mermaid fixing below is per-block (safe).
            utils.emit_progress(thread_id, "implementer", "system", "Fixing Mermaid diagram syntax")
            content = utils._fix_mermaid(content, chain, model, stage="implementer")
            utils.emit_progress(thread_id, "implementer", "system", "Implementer stage complete")
            return content, "sectioned"
        except Exception as e:
            log.warning("sectioned implementer failed (%s); falling back to crew/single", e)

    if CREWAI_AVAILABLE and os.getenv("USE_CREWAI", "1") not in ("0", "false", "False"):
        try:
            llm = utils.make_crewai_llm(provider, llm_model)

            # ── Agents ────────────────────────────────────────────────────────
            backend_engineer = Agent(
                role="Senior Backend Engineer",
                goal=(
                    "Produce a hyper-detailed backend implementation blueprint: project setup, "
                    "full file structure, file-by-file logic for every backend file, "
                    "database schema, and API endpoint reference."
                ),
                backstory=(
                    "You are a senior backend engineer with 12 years of experience building "
                    "production APIs and database schemas. You write implementation specs so "
                    "detailed that junior developers can follow them without guessing."
                ),
                allow_delegation=False,
                verbose=True,
                llm=llm,
            )

            devops_engineer = Agent(
                role="DevOps & QA Engineer",
                goal=(
                    "Produce a hyper-detailed DevOps, frontend, automation, and testing blueprint: "
                    "frontend file-by-file logic, n8n workflow guide with Mermaid diagram, "
                    "deployment commands, and a complete testing plan."
                ),
                backstory=(
                    "You are a DevOps and QA expert who has shipped and operated dozens of "
                    "production systems. You specialise in automation workflows, zero-downtime "
                    "deployments, and test coverage that prevents regressions."
                ),
                allow_delegation=False,
                verbose=True,
                llm=llm,
            )

            lead_implementer = Agent(
                role="Lead Implementer",
                goal=(
                    "Synthesise the backend and DevOps crew reports into a single, definitive, "
                    "exhaustive implementation document following the exact output contract."
                ),
                backstory=(
                    "You are a principal engineer who has led the implementation of complex "
                    "distributed systems. You take specialised crew inputs and merge them into "
                    "a master build guide that is both complete and immediately actionable."
                ),
                allow_delegation=False,
                verbose=True,
                llm=llm,
            )

            # ── Tasks (sequential — outputs chain into synthesis) ─────────────
            utils.emit_progress(thread_id, "implementer", "Backend Engineer", "Designing file structure, backend logic, DB schema, and API reference")
            backend_task = Task(
                description=_BACKEND_ENGINEER_TASK + "\n\n# System Context\n" + context_prompt,
                expected_output=(
                    "Project setup (runtimes, CLI commands, dependencies, env vars), "
                    "complete directory tree, backend file-by-file logic (sections A-G for each file), "
                    "full database schema with indexes, and API endpoint reference table."
                ),
                agent=backend_engineer,
            )

            utils.emit_progress(thread_id, "implementer", "DevOps & QA Engineer", "Designing frontend logic, n8n automation, deployment, and testing plan")
            devops_task = Task(
                description=_DEVOPS_ENGINEER_TASK + "\n\n# System Context\n" + context_prompt,
                expected_output=(
                    "Frontend file-by-file logic (sections A-G), n8n automation workflow "
                    "description with a valid Mermaid flowchart TD diagram, exact deployment "
                    "commands, and a complete testing and verification plan."
                ),
                agent=devops_engineer,
            )

            utils.emit_progress(thread_id, "implementer", "Lead Implementer", "Synthesising all specs into the final implementation blueprint")
            synthesis_task = Task(
                description=(
                    _LEAD_IMPLEMENTER_SYNTHESIS
                    + _SYSTEM_PROMPT
                    + "\n\n# System Context\n" + context_prompt
                ),
                expected_output=(
                    "A complete, unified Markdown implementation document with EXACTLY these "
                    "sections in order: " + ", ".join(h for h, _ in _SECTIONS) + ". "
                    "Complete but not padded. All Mermaid blocks must be valid."
                ),
                agent=lead_implementer,
                context=[backend_task, devops_task],
            )

            crew = Crew(
                agents=[backend_engineer, devops_engineer, lead_implementer],
                tasks=[backend_task, devops_task, synthesis_task],
                process=Process.sequential,
                verbose=True,
            )

            utils.emit_progress(thread_id, "implementer", "system", "Running crew — this may take a minute")
            # Coarsely reserve TPM for the crew's internal calls (3 agents).
            utils.reserve_tpm(provider, llm_model, utils._tok(context_prompt) * 3)
            result = crew.kickoff()
            utils.emit_progress(thread_id, "implementer", "system", "Fixing Mermaid diagram syntax")
            content = utils._fix_mermaid(str(result), chain, model, stage="implementer")
            utils.emit_progress(thread_id, "implementer", "system", "Implementer stage complete")
            return content, "crewai"

        except Exception as e:
            log.warning("CrewAI implementer failed (%s); falling back to single LLM", e)

    # ── Single-LLM fallback ───────────────────────────────────────────────────
    try:
        draft = utils._complete_generation(_SYSTEM_PROMPT, context_prompt, "implementer", chain, model)

        if os.getenv("THINK", "0") in ("1", "true", "True"):
            draft = utils._think_generation("implementer", context_prompt, draft, chain, model)

        if os.getenv("REFLECT", "1") not in ("0", "false", "False"):
            draft = utils._reflect_generation(
                "implementer", context_prompt, draft, _SYSTEM_RULES, chain, model
            )

        draft = utils._fix_mermaid(draft, chain, model, stage="implementer")
        return (draft or _stub_content(state, feedback)), "single_llm"
    except Exception as e:
        log.warning("generate(implementer) failed (%s); using offline stub", e)
        return _stub_content(state, feedback), "stub"


# ---------------------------------------------------------------------------
# LangGraph node
# ---------------------------------------------------------------------------
def _with_trace(state: dict, content: str, stub: bool = False) -> str:
    """Guarantee the task/traceability section (mapped for offline stubs,
    UNMAPPED for an LLM that dropped it — so the gate blocks)."""
    ids = spec.spec_ids(spec.parse_spec((state.get("requirements") or {}).get("content", "")))
    if ids and stub and not spec.trace_section(content):
        tasks = "\n".join(f"- T-{n} ({i}) — implement and test {i}" for n, i in enumerate(ids, 1))
        rows = "\n".join(f"| {i} | T-{n} | `test_{i.lower().replace('-', '_').replace('.', '_')}` |"
                         for n, i in enumerate(ids, 1))
        return (content.rstrip() + "\n\n## 9. Task Breakdown & Traceability\n" + tasks
                + "\n\n| Requirement | Task(s) | Test(s) |\n|---|---|---|\n" + rows + "\n")
    return spec.fill_trace(content, state, "## 9. Task Breakdown & Traceability",
                           "| Requirement | Task(s) | Test(s) |", "implementation plan")


def implementer_node(state: dict):
    # Fresh progress bucket so the SSE stream only sees THIS stage's events
    # (and never replays the architect stage's "…complete" and closes early).
    utils.clear_progress(state.get("thread_id", "unknown"))
    ctx, _ = deep_agent.prepare("implementer", {**state, "research": {**state.get("research", {}), "implementer": []}})
    store = ctx.get("research", {})

    prev = state.get("implementation")
    version = (prev["version"] + 1) if prev else 1

    content, method = generate_implementer(ctx)
    content = _with_trace(state, content, method == "stub")
    quality = dict(ctx.get("quality") or {})
    if method != "stub":
        content, quality["implementer"] = deep_agent.improve(
            "implementer", ctx, content, _SYSTEM_RULES,
            finalize=lambda c: _with_trace(state, c))
    art = {"content": content, "version": version}

    thread_id = state.get("thread_id", "unknown")
    feedback = state.get("refine_history", {}).get("implementer", [])
    utils.log_generation(thread_id, "implementer", version, method, content, feedback)

    return {
        "implementation": art,
        "research": store,
        "quality": quality,
        "current_stage": "implementer",
    }

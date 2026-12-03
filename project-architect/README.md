# Project Architect

Turn a one-line idea into **working, test-proven software** — through a guided, you-approve-every-step
pipeline. You describe what you want; the app interviews you, designs the system, writes the build
plan, then generates real code and runs its tests. Nothing moves forward without your sign-off.

> Built with FastAPI + LangGraph + CrewAI, served as a single-page web app. Runs on Groq's free
> tier (cloud) or a local Ollama model.

---

## Contents
1. [What it does (the big picture)](#1-what-it-does-the-big-picture)
2. [The 4 stages — what happens and what you do](#2-the-4-stages--what-happens-and-what-you-do)
3. [First-time setup (do this once)](#3-first-time-setup-do-this-once)
4. [Run it](#4-run-it)
5. [Using the app, step by step](#5-using-the-app-step-by-step)
6. [Choosing a model (cloud vs local backup)](#6-choosing-a-model-cloud-vs-local-backup)
7. [Configuration reference (`.env`)](#7-configuration-reference-env)
8. [Troubleshooting](#8-troubleshooting)
9. [Project layout](#9-project-layout)

---

## 1. What it does (the big picture)

Most AI tools give you **advice** — a wall of text you still have to execute yourself. Project
Architect instead **does the work and proves it**, pausing at every stage so you stay in control:

```
  Your idea
     │
     ▼
  ① Discovery  ──►  ② System Design  ──►  ③ Implementer  ──►  ④ Build & Test
   (interview)        (architecture)       (build plan)       (real code + tests)
     │                   │                    │                    │
     └─ you approve ─────┴─ you approve ──────┴─ you approve ──────┴─ done ✓
        or refine           or refine            or refine
```

Each stage produces a document (or code) you can read, **download as Markdown**, and either
**Approve** (move on) or **Refine** (regenerate with your feedback). Your context — idea, answers,
chosen tech stack, prior decisions — is carried forward automatically, so refining one thing never
means re-explaining everything.

---

## 2. The 4 stages — what happens and what you do

| # | Stage | What the app does | What YOU do |
|---|-------|-------------------|-------------|
| 1 | **Discovery** | Interviews you with quick, clickable questions (users, features, data, scale, **preferred tech stack**, constraints) and writes a requirements brief. | Answer the questions (or click options). When the brief looks right, **Approve**. |
| 2 | **System Design** | Specialist agents design components, data model, security, and diagrams. | Read it. **Approve**, or **Refine** with notes ("use Postgres not Mongo"). |
| 3 | **Implementer** | Expands the design into a file-by-file build blueprint (setup, APIs, DB schema, n8n automation, tests). | **Approve** or **Refine**. |
| 4 | **Build & Test** | Writes **real, runnable code** in your chosen stack and **runs the tests** in an isolated workspace; shows ✅/❌ + the code + an n8n automation diagram. | Review the result. **Approve** to finish, or **Refine**. |

> "Refine" sends the stage back with your feedback and regenerates. "Approve" locks it and starts
> the next stage automatically.

---

## 3. First-time setup (do this once)

**You need:** Python 3.10+ (3.12 recommended) and a free **Groq API key** → https://console.groq.com/keys

From inside the `project-architect/` folder:

### Windows (PowerShell)
```powershell
python -m venv .venv                      # 1. create a virtual environment
.\.venv\Scripts\Activate.ps1              # 2. activate it
pip install -r requirements.txt           # 3. install dependencies
python -m playwright install chromium     # 4. browser for web research (optional)
```

### macOS / Linux (bash)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
```

### Add your API key
Open the **`.env`** file (it already exists) and set your key:
```ini
GROQ_API_KEY=gsk_your_key_here
```
That's the only required setting. (Everything else has sensible defaults — see §7.)

> No key? The app still runs, but each stage returns a tiny offline **stub** instead of real output.

---

## 4. Run it

```powershell
# with the virtual environment activated:
python app.py
```
Open **http://127.0.0.1:8000** in your browser. First time, **register** a local account
(username + password, stored locally).

---

## 5. Using the app, step by step

1. **Describe your idea** in the box (e.g. *"a service that transcribes podcasts and emails me a
   summary"*) and press **↑** (or Enter).
2. **Discovery** asks a few questions — click the suggested options or type your own, then **Send**.
   Keep going until it says *requirements ready*, then click **Approve → start design**.
3. **System Design** appears. Read it. If something's off, type feedback and click **Refine**;
   otherwise **Approve →**.
4. **Implementer** produces the build blueprint. **Approve** or **Refine**.
5. **Build & Test** writes real code and runs the tests — you'll see ✅/❌, the files, and an n8n
   flow diagram. **Approve** to finish.
6. Every artifact has a **↓ .md** button to download it. Past projects appear in the left sidebar.

> Watching it work: while a stage generates, you'll see live agent activity (e.g. "Data Modeler…",
> "Writing code…"). Large stages can take 30–90s on the free tier.

---

## 6. Choosing a model (cloud vs local backup)

On the start screen there's a **Model** dropdown:

- **Groq · cloud (default)** — uses the configured cloud models. Fast, free tier.
- **Ollama · Mistral (local backup)** — runs everything on a local, lightweight **Mistral 7B**.
  Use it when the cloud is rate-limited or you're offline.

**To enable the local option (once):** install [Ollama](https://ollama.com), then:
```powershell
ollama pull mistral
```
Now pick *"Ollama · Mistral (local)"* and start. If Ollama isn't running or the model isn't pulled,
the app shows a **popup with the exact fix** and falls back to Groq — so you can't get stuck.

---

## 7. Configuration reference (`.env`)

Everything is controlled from `.env` — you never edit code to change providers or models.

**Provider & keys**
| Variable | Example | Meaning |
|----------|---------|---------|
| `LLM_PROVIDER` / `LLM_CHAIN` | `groq` / `groq,groq2` | Active provider and failover order |
| `GROQ_API_KEY` / `GROQ_API_KEY_2` | `gsk_…` | Your Groq key(s); the 2nd is an optional backup |
| `OLLAMA_MODEL` | `mistral` | Local model for the "Ollama" UI option |

**Per-stage models** (each Groq model has its own daily token budget — spreading them makes the free tier last)
| Variable | Default |
|----------|---------|
| `MODEL_DISCOVERY` | `llama-3.3-70b-versatile` |
| `MODEL_ARCHITECT` | `openai/gpt-oss-120b` |
| `MODEL_IMPLEMENTER` | `qwen/qwen3-32b` |
| `MODEL_BUILDER` | `openai/gpt-oss-120b` |
| `MODEL_SUMMARY` | = `MODEL_DISCOVERY` |

**Behaviour toggles**
| Variable | Default | What it does |
|----------|---------|--------------|
| `HOST` / `PORT` | `127.0.0.1` / `8000` | Where the server listens |
| `WEB_RESEARCH` | `1` | Live web research in Discovery (needs Playwright) |
| `USE_CREWAI` | `1` | Multi-agent crew for design/implementation (`0` = single LLM) |
| `IMPLEMENTER_SECTIONED` | `1` | Build the blueprint one section per call (longer output) |
| `BUILDER_RUN_TESTS` | `1` | Actually run the generated tests (`0` = skip) |
| `FALLBACK_MODELS` | gpt-oss, qwen, llama, 8b | Models to fail over to when one is rate-limited |
| `REFLECT` | `1` | Extra self-review pass after a draft |

---

## 8. Troubleshooting

| Symptom | Fix |
|---------|-----|
| **`429 … tokens per day (TPD) Limit 100000`** | You've spent a model's **daily** free budget. The app auto-switches to another model; if all are spent, wait for the reset, add `GROQ_API_KEY_2`, or upgrade your Groq tier. |
| **`python` not found** | Activate the venv, or run `.venv\Scripts\python.exe app.py`. |
| **Playwright / web-research errors** | Run `python -m playwright install chromium`, or set `WEB_RESEARCH=0`. |
| **Ollama popup keeps appearing** | Make sure Ollama is running and you ran `ollama pull mistral`. |
| **Port already in use** | Change `PORT` in `.env`. |
| **Stages return a stub** | No API key — set `GROQ_API_KEY` in `.env`. |

---

## 9. Project layout

```
project-architect/
├─ app.py                  # Start here:  python app.py
├─ static/index.html       # The web UI (served at GET /)
├─ requirements.txt        # Python dependencies
├─ .env                    # Your config (keys, models) — not committed
├─ data/                   # SQLite databases (accounts + saved projects), auto-created
└─ routers/                # The backend
   ├─ discovery.py         # Stage 1 — requirements interview
   ├─ architect.py         # Stage 2 — system design
   ├─ implementer.py       # Stage 3 — build blueprint
   ├─ builder.py           # Stage 4 — writes real code & runs tests
   ├─ projects.py          # Drives a project through the 4 stages
   ├─ graph.py             # The LangGraph pipeline + approval gates
   ├─ auth.py              # Login / register
   ├─ general.py           # Health, model status, logs, live progress
   └─ utils.py             # LLM calls, model routing, throttling, failover
```

New to the code? Start at `app.py`, then `routers/projects.py` (the controller), then a single
stage like `routers/discovery.py`. Every file has a module docstring explaining its role.

---

## 10. Spec-driven development (AI Agent for Spec-Driven Delivery · POC suite)

Project Architect is now the **POC Development suite** of the AI agent for spec-driven delivery. It uses
the same conventions as the open **spec-sdlc-kit** that is installed in this repo (`sdlc/`, `.claude/`).

**The spec is the source of truth.** The Discovery brief (from the Product & Scrum agent) carries
stable IDs: `REQ-n` user stories, `AC-n.m` acceptance criteria in **EARS** form ("WHEN …, the
system SHALL …") and measurable `NFR-n`. Every later stage must trace back to those IDs.

| Role agent | Stage | Gate (blocks **Approve** until…) |
|---|---|---|
| Product & Scrum | discovery | every REQ has EARS ACs containing SHALL, and the IDs are unique |
| Architect | architect | every AC/NFR appears in the design's `## Traceability` table |
| Developer | implementer | every AC/NFR traces to a task `T-n` (`## 9. Task Breakdown & Traceability`) |
| Tester | builder | tests pass and reference spec IDs (`test_ac_1_1_…` or `# AC-1.1`) |

- **UI:** a *Spec & Traceability* panel above every stage shows the coverage (design, tasks,
  tests, verified), the gate result, and the full matrix. When a gate blocks, **Auto-fix**
  regenerates the stage using the gate report. **Override & approve** is explicit and is written
  to the audit log.
- **Strictness:** `SPEC_STRICT=1` (default) makes the server return `409` on approve until the
  gate passes. Set `SPEC_STRICT=0` to turn blocks into warnings.
- **Export:** *↓ Export spec (.zip)* (or `GET /api/projects/{id}/spec/export`) produces
  `docs/sdlc/<slug>/01-requirements.md`, `02-design.md` (design, plan and traceability),
  `03-test-report.md`, `trace.json`, `docs/sdlc/current.json` and the generated code under `src/`.
  The same files are also mirrored to `workspaces/<id>/` after each build.
- **Same pipeline, three interfaces:**
  - Web UI: `python app.py`
  - Claude Code skill: `/architect` (`.claude/skills/architect/SKILL.md`)
  - CLI: `python sdlc/scripts/architect_client.py login|new|answer|approve|fix|spec|export`

  All three talk to the same API, so a project started in the UI can be finished from Claude
  Code. After `export --into .`, continue in the repo with `/sdlc` (review, security and release
  agents, with the kit's hooks enforcing the same spec).
- **Dynamic requirements (change requests):** after the spec is approved, use **± Change
  requirement** in the Spec panel (or `architect_client.py change <id> "<text>" [--apply]`). The
  Product & Scrum agent updates the spec while keeping IDs stable. Changed criteria keep their ID,
  new scope gets the next ID, and withdrawn IDs are listed. Before anything runs you see an
  **impact preview**: added, changed and withdrawn IDs, and which design rows, tasks and tests go
  stale. **Apply** creates spec v(n+1), records who changed what in the audit log, and re-runs the
  pipeline from the Architect. Each stage *revises* its previous version for the changed IDs
  instead of starting over, and the gates re-check the traceability. The matrix tags IDs as
  **NEW vN** or **CHANGED vN**, and the panel lists the change history.
  API: `POST /api/projects/{id}/change/preview` then `POST /api/projects/{id}/change/apply`.
- **Suite manifest:** `suites/poc/suite.json` lists the role agents, their instructions, gates and
  interfaces.

### Models: NVIDIA open-source (default)

`LLM_PROVIDER=nvidia` uses NVIDIA NIM (`https://integrate.api.nvidia.com/v1`, OpenAI-compatible)
with open Nemotron models. Groq and then Ollama are the fallback chain.

| Variable | Default |
|---|---|
| `NVIDIA_API_KEY` | your `nvapi-…` key (get one at build.nvidia.com) |
| `NVIDIA_MODEL` / `NVIDIA_MODEL_ARCHITECT/IMPLEMENTER/BUILDER` | `nvidia/nemotron-3-ultra-550b-a55b` |
| `NVIDIA_MODEL_DISCOVERY` / `NVIDIA_MODEL_SUMMARY` | `nvidia/nemotron-3.5-lightning-30b-a3b` |
| `NVIDIA_THINKING` | `0`: hidden reasoning is turned off, which otherwise uses up `max_tokens` and leaves the answer empty |
| `<PROVIDER>_MODEL_<STAGE>` | per-provider stage model. The global `MODEL_<STAGE>` now applies only to the first provider in the chain, so a fallback provider is never sent another provider's model name |

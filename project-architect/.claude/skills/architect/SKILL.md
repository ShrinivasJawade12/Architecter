---
name: architect
description: Run the Project Architect spec-driven pipeline (Product/Scrum → Architect → Developer → Tester agents with human gates) from Claude Code, using the same server and the same spec the web UI uses, then pull the approved spec, design, traceability and tested code into this repo as docs/sdlc/<slug>/ so /sdlc can continue. Use when the user says /architect, wants to turn an idea into a spec from the terminal, or wants to import a project they built in the Project Architect UI.
---

# /architect — the Project Architect tool, as a skill

The web app (`python app.py`, http://127.0.0.1:8000) and this skill are **one
system**: both drive the same LangGraph pipeline over the same REST API and
produce the same spec format (REQ-n / AC-n.m in EARS / NFR-n, kit layout
`docs/sdlc/<slug>/`). Work started in the UI can be finished here and vice versa.

| Role agent (POC suite) | Pipeline stage | Gate | Kit phase |
|---|---|---|---|
| Product + Scrum | discovery | Gate 1 — spec lint passes (every REQ has EARS ACs with SHALL) | requirements |
| Architect | architect | Gate 2 — every AC/NFR mapped in `## Traceability` | design |
| Developer | implementer | Gate 2b — every AC/NFR traced to a task `T-n` | implement |
| Tester | builder | Gate 3 — tests pass and reference spec IDs | test |

## Steps

Client: `python sdlc/scripts/architect_client.py <command>` (stdlib only;
server from `$ARCHITECT_URL`, default `http://127.0.0.1:8000`).

1. **Server up?** Run `... list`. If unreachable, tell the user to start it with
   `python app.py` in the project-architect folder (do not start long-running
   servers yourself unless asked). If it says unauthorized, ask the user for
   their app username and run `... login <user> <password>` — never invent or
   store credentials anywhere else.
2. **Start or resume.** `new "<idea>"` (optionally `--provider nvidia|groq|ollama`),
   or `show <id>` for an existing UI project (`list` shows ids).
3. **Discovery (Product/Scrum agent).** Show the questions to the user and relay
   *their* answers with `answer <id> "<text>"`. Do not answer on the user's
   behalf unless they say "you decide". When the brief is ready, show the
   Requirements and NFR sections.
4. **Gates are human.** Before every `approve <id>`, show the user the artifact
   summary and the `Spec:` / `Gate:` lines and get an explicit go-ahead.
   - Gate BLOCKED → offer `fix <id>` (regenerates with the gate report) or
     `refine <id> "<feedback>"`. Use `approve <id> --override` **only** if the
     user explicitly asks; it is written to the audit log.
5. **Traceability.** `spec <id>` prints the matrix (ID → design → task → test).
   Point out any ✗ before the user approves.
6. **Dynamic requirements.** When the user changes scope at any point after
   the spec is approved: `change <id> "<what changed>"` shows the impact
   (added / changed / withdrawn IDs and which design rows, tasks and tests go
   stale). Show it to the user; only after they agree run the same command
   with `--apply`. That creates spec v(n+1), records it in the audit log and
   re-runs from the Architect, which revises (not restarts) its previous design;
   the later gates re-check the trace. Never edit the spec text by hand.
7. **Hand over to the codebase.** When the user wants to continue in this repo:
   `export <id> --into .` writes `docs/sdlc/<slug>/01-requirements.md`,
   `02-design.md` (design + plan + traceability), `03-test-report.md`,
   `trace.json`, `docs/sdlc/current.json`, and the generated code under `src/`
   (existing files are never overwritten). Then:
   - `bash sdlc/scripts/sdlc.sh status` to confirm the phase,
   - `bash sdlc/scripts/sdlc.sh trace` to re-check the traceability contract,
   - continue with `/sdlc` (implement → test → review → release) — the kit's
     hooks now enforce the same spec.

## Rules
- The spec is the source of truth: never add behaviour that has no REQ/AC ID;
  if the user wants new scope, add it in Discovery (`answer`/`refine`) so it gets an ID.
- Keep IDs stable on refine — never renumber.
- Report gate results faithfully; never describe a blocked gate as passed.

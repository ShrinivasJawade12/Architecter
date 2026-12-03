# Tool walkthrough: AI Agent for Spec-Driven Software Delivery

A live demo of Project Architect, about 8–10 minutes. It includes a requirement change in the
middle of the pipeline.

## Before you go on stage (the day before)

1. Start the app: `cd project-architect` → `.venv\Scripts\python.exe app.py` → open
   http://127.0.0.1:8000 and sign in.
2. Check the model picker shows **NVIDIA Nemotron · open-source (default)**.
3. **Prepare backup projects.** On the live model, each stage takes about 1–3 minutes (the
   Developer stage is the longest). Prepare these ahead of time using the same idea, so you can
   jump to any point from the History list:
   - **A:** stopped at the Architect gate (spec approved)
   - **B:** stopped at the Tester gate
   - **C:** fully done
4. Run one change request on a prepared project, so you know how long it takes on the day.

## The walkthrough

| # | Do this | Say this |
|---|---|---|
| 1 | Type the idea: *“Quiz web app: teachers create quizzes, students take them, auto-grading”* and press ↑ | “One sentence in. The **Product & Scrum agent** takes it from here.” |
| 2 | The agent asks questions; pick options, or type *“you decide”* | “It interviews like a product owner would. It never asks the same thing twice.” |
| 3 | The brief appears. Scroll to **Requirements** and the **Spec & Traceability** panel | “This is the **spec**: REQ user stories, acceptance criteria in EARS form (*WHEN … the system SHALL …*), and measurable NFRs. Every ID is stable.” Point at **Gate 1 — passes**. |
| 4 | Click **Approve → start design** (or switch to backup **A**) | “Nothing moves without a human sign-off.” |
| 5 | Architect stage: open the **Traceability matrix** | “Every AC and NFR must be mapped in the design. The Design bar shows every ID covered (e.g. **19/19**). If one were missing, Approve would be blocked.” |
| 6 | Approve. At the Developer stage, if a gate blocks, show the red box, then **Auto-fix** | “That isn't a button that just says yes. The server checks the spec. Auto-fix regenerates using the gate report. An override is possible, but it's written to the audit log under my name.” |
| 7 | **The key moment: click ± Change requirement.** Type: *“Students may retake a quiz up to 3 times and only the best score counts. Teachers need a CSV export of results.”* → **Preview impact** | “The client changed their mind mid-sprint. Watch what happens.” |
| 8 | Show the impact preview: **Added / Changed / Withdrawn**, and the **Downstream impact** box | “The agent doesn't rewrite the spec. It names the edits, and the code assigns the IDs, so nothing gets renumbered or silently lost. And I can see exactly which design rows, tasks and tests are now stale.” |
| 9 | Click **Apply → re-run from Architect** | “Spec v2 is recorded with who changed it and when. The Architect **revises** its design only for those IDs, and the gates re-check everything.” |
| 10 | After it finishes: matrix shows **NEW v2 / CHANGED v2** tags, and **Requirement changes** lists v2 | “Full traceability, even across a change. Nobody re-explained anything.” |
| 11 | Jump to backup **C** (done). Click **↓ Export spec (.zip)** | “The output is a standard `docs/sdlc` folder: spec, design, traceability, test report and code.” |
| 12 | In VS Code / Claude Code: `/architect` or `python sdlc/scripts/architect_client.py spec <id>`, then `/sdlc status` | “The same project, from the developer's IDE. The web tool and the Claude Code skill share one spec, and the kit's hooks enforce it in the repo.” |

## If something goes wrong

- **A stage is taking long:** keep talking through the matrix, or switch to the matching backup
  project in History.
- **Generation error card:** click **⟳ Retry generation**. Your state is checkpointed.
- **No network:** set `LLM_PROVIDER=offline` in `.env` and restart. The app runs with placeholder
  content, so the gates, the change flow and the traceability can still be shown. The final
  build gate will block, because offline mode has no generated tests.

## Questions you may get

- **“What if the model ignores the format?”** A second, focused pass writes the missing spec or
  trace section. If that also fails, the gate blocks. It never passes silently.
- **“Can people bypass the gates?”** Only with an explicit override, which is attributed to them
  in the audit log. In the repo, Claude Code hooks lock source edits during the spec and design
  phases.
- **“Which model?”** Open-source NVIDIA Nemotron, through NVIDIA's hosted API. It's swappable per
  stage, with Groq or a local Ollama model as fallback.

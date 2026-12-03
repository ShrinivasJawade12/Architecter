# Showcase walkthrough: Project Architect, AI Agent for Spec-Driven Development

**File:** `project-architect/showcase.html`. Double-click it. It opens in any browser, with no
server, internet or API key needed.
**Length:** about 7 minutes.
**What it is:** a scripted replay of one full run, so the demo can't fail on stage. Say this
openly at the start. Then, if time allows, show the live tool.

## Before you start

- Open the file in Chrome, full screen (F11), zoom at 100–110%.
- Click **+ New** once, so the screen is fresh and the idea is pre-filled.
- Each stage shows a "generating" screen for about 12 seconds. Use that time to talk.

---

## 1. Opening (30 s), on the start screen

> "Every software team loses time in the same place: between *what the client asked for* and
> *what actually got built*. Requirements live in a document, design in a diagram, code in a
> repo, and nobody can prove they still match.
>
> Project Architect is an **AI agent for spec-driven delivery**. Role agents (Product & Scrum,
> Architect, Developer and Tester) turn one sentence into a **traceable spec, a design, a task
> plan and tested code**. Nothing moves forward unless every requirement is traced and a human
> approves it.
>
> This is a recorded replay of one full run, so it won't depend on the Wi-Fi."

Point at the **model picker**: "It runs on **NVIDIA Nemotron**, an open-source model. Groq and
a local Ollama model are fallbacks."

## 2. The idea (15 s)

The idea is pre-filled: *"A service that transcribes new podcast episodes and emails me a
summary"*. Press **↑**.

> "One sentence in. That's all the input the agent gets."

## 3. Product & Scrum agent: the interview (45 s)

Point at the question cards.

> "The first agent works like a product owner. It asks the questions that change the
> architecture: users, stack, hosting, database. Each one has concrete options, or you type
> your own."

Click **Send answers →**.

## 4. The spec: Gate 1 (60 s). This is the key concept.

Scroll to **Requirements** in the document.

> "This is the **spec**. Each requirement is a user story with an ID: REQ-1, REQ-2, REQ-3.
> Under each one are **acceptance criteria in EARS form**: *WHEN this happens, the system
> SHALL do that*. They are testable sentences, not vague wishes. Below them are measurable
> **NFRs**: security returns a 401, performance is under 30 minutes at p95."

Point at the **Spec & Traceability** panel.

> "Every ID is stable for the life of the project. These four bars (Design, Plan, Tests,
> Verified) are empty now. Our job is to fill all four to 100%.
> **Gate 1 checks the spec itself.** Every criterion must use SHALL, be testable and have a
> unique ID. It passes."

Click **Approve → start design**.

## 5. Architect agent + deep agent (75 s)

While it generates, read the live lines as they appear:

> "This isn't one prompt. Watch the **deep agent**:
> - a **Planner** writes a plan and search queries,
> - a **Researcher** searches the web and reads the actual docs,
> - the Architect drafts the design,
> - then a **review panel** of four critics (Spec, Correctness, Security and Completeness)
>   scores it: 6.4 out of 10. Not good enough.
> - A **Fixer** revises it, and the panel re-scores it at 8.3. The better version is kept, never
>   a worse one."

When the design appears:
- **Components table:** "Every component lists the spec IDs it serves. Nothing is designed
  without a requirement behind it."
- **Traceability table** (bottom): "One row per AC and NFR, explaining how the design meets it."
- **Deep agent quality card:** open the issues list. "These are real kinds of problems it caught:
  an internal endpoint with no auth, and an enqueue step that could double-process an episode.
  Each one has been fixed and linked to its spec ID."
- **Design bar = 8/8.** "**Gate 2**: if even one ID were missing from the design, Approve would
  be blocked. The server enforces it, not the button."

Click **Approve →**.

## 6. Developer agent (45 s)

> "The Developer agent turns the design into a build plan with 9 sections: setup, files, logic,
> schema, API, the n8n workflow, run commands, the test plan, and **section 9, the task
> breakdown**."

Scroll to section 9:

> "Every task, T-1 to T-7, names the spec IDs it satisfies, and every test is **named after its
> criterion**: `test_ac_2_1_episode_enqueued_once`. **Gate 3**: Plan is 8/8."

## 7. The client changes their mind: dynamic requirements (75 s). The wow moment.

Click **± Change requirement** on the spec panel.

> "Now the real world happens. Mid-sprint, the client says: *also post every summary to Slack,
> and the email must include the episode title.*"

Click **Preview impact**.

> "The agent doesn't rewrite the spec. It proposes **edits**, and the code assigns the IDs:
> - **Added:** REQ-4 and AC-4.1, new IDs.
> - **Changed:** AC-3.2, which keeps its ID.
> - **Withdrawn:** nothing. IDs are never renumbered or silently lost.
>
> And here's the downstream impact: exactly which design row, which task and which test are now
> **stale**. A project manager normally spends a meeting finding this out."

Click **Apply → re-run from Architect**.

> "Spec v2 is recorded, with who changed it and when. The pipeline re-runs from the Architect,
> and every gate re-checks the new IDs."

When it's back, open the **Traceability matrix**:

> "**NEW v2** and **CHANGED v2** tags, and the change history underneath. Full traceability,
> even across a change."

Approve through Developer, then on to Tester.

## 8. Tester agent: code and verification (45 s)

> "The Tester agent writes **runnable code and tests**, then actually runs them. The first build
> had a failing test, `test_ac_3_1`, because the summary was one sentence too long. The review
> panel caught it, the fixer rebuilt it, and now all tests pass."

Point at the code block and the test file: "The test names carry the spec IDs."
Point at the bars: "**Gate 4**: Tests and Verified are full. Every requirement now has a passing
test that proves it."

Scroll to the **n8n automation**: "It also ships as an n8n workflow. Each box is a real n8n node."

Click **Approve →**.

## 9. Done: the proof (30 s)

> "All four gates passed. Every AC and NFR is traced from **spec to design to task to test to
> verified**, including the change request."

Click **↓ Export spec (.zip)**:

> "The output is a standard `docs/sdlc` folder: requirements, design, test report, trace.json
> and the code. A developer opens it in VS Code, runs `/architect` or `/sdlc` in Claude Code, and
> continues from **the same spec**. The web tool and the Claude Code skill are one system."

## 10. Close (20 s)

> "So: one sentence in. Out comes a spec with stable IDs, a reviewed design, a traced plan, and
> tested code. A deep agent checks the quality at every step, and humans approve every gate.
> And when requirements change, you see the impact before anything breaks.
> That's Project Architect, an AI agent for spec-driven delivery."

---

## Likely questions

| Question | Answer |
|---|---|
| "Is this live?" | "This page is a replay of one run, for reliability. The live tool does the same thing on NVIDIA Nemotron; each stage takes 1–3 minutes, and I can show it now." |
| "Are those scores real?" | "The replay shows the ideal flow. In our live runs the panel typically scores the first draft 5–7, and the fix loop lifts it. When it can't, the gate blocks and a human decides. That's the point: it never passes silently." |
| "What if the model ignores the format?" | "A focused second pass writes the missing spec or trace section. If that fails too, the gate blocks." |
| "Can someone bypass a gate?" | "Only with an explicit override, which is written to the audit log under their name." |
| "Why web research?" | "So the design uses current libraries and real APIs, cited as [S1], [S2], not the model's memory." |
| "How is this different from asking ChatGPT?" | "Chat gives you text once. This gives you stable IDs, enforced traceability, review loops, human gates and change-impact analysis across the whole lifecycle." |

## If something goes wrong

- **The page looks stuck:** each "generating" screen is deliberately about 12 seconds. Keep talking.
- **You clicked ahead:** press **+ New** and jump through the stages with Approve. Each takes
  about 12 seconds.
- **The change request is already applied:** it runs once per project. Press **+ New** to reset.

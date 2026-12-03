# Project Architect — Presentation Speech Script

**Presenter:** Shrinivas Jawade · **Event:** AI Fest 2026 · **Target length:** 10–12 minutes
**Deck:** `Project_Architect_AI_Fest_2026_With_Architecture_Diagrams.pptx` (18 slides)

> How to use this: each section below maps to one slide. The **Say** block is what you speak — written
> the way you'd actually say it, not read robotically. The **Cue** line is your click/transition.
> Times are a guide; if you're running long, the ⏩ lines are the safest to trim.

---

## Slide 1 — Title  ·  ~40s

**Say:**
Good morning, everyone. I'm Shrinivas Jawade, and I'm excited to show you **Project Architect**.

Every software project starts the same way — with an idea. But turning that idea into a working
application means moving through a whole chain of stages: requirements, architecture, planning,
automation, coding, testing, deployment. Today, each of those lives in a different tool.

So we asked one question: *Can AI own the complete software development lifecycle — while keeping
humans fully in control?* That's what Project Architect does.

**Cue:** Click to the agenda.

---

## Slide 2 — What we'll cover  ·  ~25s

**Say:**
Quick roadmap. I'll start with the problem we set out to solve, then the solution at a high level.
We'll walk the six stages of the pipeline, look at how it works under the hood, why it's genuinely
different from a chatbot, and finish with the business value and a short live demo.

**Cue:** "Let's start with the problem." → click.

---

## Slide 3 — The Problem  ·  ~45s

**Say:**
Today, building software is fragmented. A team jumps between separate tools for planning,
architecture, coding, automation, and testing — and at every handoff, context leaks. The intent
behind a decision gets lost, so people re-explain the same thing downstream.

And it gets expensive the moment something changes: one new requirement, and large parts of the
work get repeated. Current AI assistants help — but they only *advise*. They generate suggestions
while the developer still does all the real work by hand.

The key point on this slide: **AI assists developers, but it doesn't own the lifecycle.**

**Cue:** "Let me show you what that looks like." → click.

---

## Slide 4 — Today's Workflow  ·  ~40s

**Say:**
Here's the journey today. An idea moves left to right — requirements in one tool, architecture in
another, documentation somewhere else, then code, then automation, then testing at the very end.

Look at the red markers between each step. That's where context is lost. Every handoff adds delay
and re-work, and the original idea slowly erodes as it travels.

So the takeaway is simple: **context is repeatedly lost across the lifecycle.** That's the
inefficiency we attack.

**Cue:** "So how do we fix it?" → click.

---

## Slide 5 — Our Solution  ·  ~45s

**Say:**
Project Architect collapses that entire chain into **one continuous conversation**. You describe the
idea in plain language. From there, the system drives the full lifecycle — it gathers requirements,
designs the architecture, writes the implementation blueprint, generates automation, builds the
code, and runs the tests.

And notice the bottom row: every stage produces a **real, reviewable artifact** — not just chat.
Requirements, architecture, a blueprint, n8n workflows, code, and a test report.

The principle that makes it safe: **the AI does the work, but the human makes every decision.**

**Cue:** "Here's how that flow is structured." → click.

---

## Slide 6 — The Pipeline (the core idea)  ·  ~60s

**Say:**
This is the heart of the product — six stages, and between every one of them, a **human approval gate.**

Discovery gathers requirements. Architecture designs the system. Implementation produces the
engineering blueprint. Automation generates the n8n workflows. Build writes the code. And Validation
runs the tests.

See the checkmarks between the cards? Nothing advances until you approve. If you reject a stage, it
regenerates — but it keeps all the earlier context, so you never start over. And because the state
is saved at every step, you can pause a project and come back to it later without losing anything.

This is what "AI owns the lifecycle, humans stay in control" actually means in practice.

**Cue:** "Let's walk each stage, starting with Discovery." → click.

---

## Slide 7 — Stage 1: Discovery  ·  ~45s

**Say:**
The first stage is Discovery. Instead of jumping straight to architecture, the system behaves like
an experienced solution architect — it **interviews you first**.

It asks about business goals and success criteria, target users and core features, your preferred
tech stack, and any constraints — budget, compliance, performance. Once it has enough, it produces a
structured **Requirements Brief** — and nothing moves forward until you approve it.

The message here: **good software begins with good requirements.**

**Cue:** Click to Architecture.

---

## Slide 8 — Stage 2: Architecture  ·  ~50s

**Say:**
Once requirements are approved, we don't rely on a single prompt. **Multiple specialist agents
collaborate.** One designs the data model — the ER diagram, indexes, caching. Another handles
security and observability — auth, zero-trust, tracing. Then a **lead architect** synthesises their
work into one coherent design.

The output is a full design package: component diagram, data flow, ER diagram, security design, and
the technology decisions. If you want changes, it regenerates while keeping all prior context.

The point: **multiple specialists produce better designs than one general-purpose AI.**

**Cue:** Click to Implementation.

---

## Slide 9 — Stage 3: Implementation  ·  ~40s

**Say:**
Next, the Implementer turns that approved architecture into a precise **engineering blueprint** —
before any code is written.

It lays out the folder structure and what each file owns, the API specifications, the database
schema, a deployment guide, and a testing strategy. So developers get a clear roadmap instead of
vague suggestions — which makes actually writing the code almost mechanical.

The message: **developers get a blueprint, not guesswork.**

**Cue:** Click to Automation.

---

## Slide 10 — Stage 4: Automation  ·  ~40s

**Say:**
This is one of our biggest differentiators. Most AI stops at code. Project Architect also generates
complete **n8n automation workflows** as part of the project.

API integrations, scheduled jobs, notification and approval pipelines, AI processing flows — all
generated and ready to import. So automation is built in from day one, not bolted on later.

The message: **software and automation are generated together.**

> ⏩ If short on time: say only the first two sentences, then click.

**Cue:** Click to Build.

---

## Slide 11 — Stage 5: Build & Validation  ·  ~45s

**Say:**
Finally, the Builder turns the approved blueprint into a **real, working project** — actual files in
the chosen stack, configuration, and test cases.

And then it does something most tools don't: it **runs the tests itself** and produces a validation
report. So instead of saying "this code should work," it *proves* it works.

That's the whole philosophy in one line: **action instead of advice.**

**Cue:** "So that's the pipeline. Let me show you how it works underneath." → click.

---

## Slide 12 — System Architecture (technical)  ·  ~50s

**Say:**
Under the hood: you talk to a web UI backed by **FastAPI**. The orchestrator is **LangGraph** — it
runs the stage graph, enforces the approval gates, and checkpoints state so a project can pause and
resume.

Each stage runs as a node. The architecture and implementation stages use **CrewAI** to coordinate
the specialist agents. **Groq** gives us fast LLM inference. **SQLite** persists state and audit
logs. And **n8n** plus **Mermaid** handle the automation workflows and the auto-generated diagrams.

So every box has exactly one job — that's what keeps it modular.

> ⏩ Technical-light audience: just name FastAPI, LangGraph, CrewAI, Groq and move on.

**Cue:** Click to the tech stack.

---

## Slide 13 — Technology Stack  ·  ~30s

**Say:**
Same technologies, summarised — each with a single, clear responsibility. FastAPI for the APIs,
LangGraph for orchestration and the approval gates, CrewAI for the specialist agents, Groq for fast
inference, SQLite for state and audit logs, Mermaid for diagrams, n8n for automation, and SSE
streaming for live progress in the UI.

A modular, scalable platform — nothing doing two jobs at once.

**Cue:** "So why does this matter?" → click.

---

## Slide 14 — Why Project Architect  ·  ~50s

**Say:**
Here's the contrast, side by side. Traditional AI gives you text and advice; Project Architect
produces real artifacts — requirements, design, code, and tests. Traditional AI loses context
between prompts; we persist it across every stage. Traditional AI leaves the work to you; ours
performs it. One general model versus multiple specialists. No automation versus n8n workflows
generated for you. "It should work" versus tests that actually run.

And the last row is the one that matters most: **human approval at every gate.**

So this isn't a chatbot — it's an **engineering partner.**

**Cue:** Click to business value.

---

## Slide 15 — Business Value  ·  ~40s

**Say:**
The value lands differently for each audience. For **developers**, weeks of planning compress into
hours. For **engineering teams**, architecture and implementation get standardised. For **business
users**, a plain-English idea becomes a professional engineering plan. And for the **organisation**,
it's rapid AI-assisted delivery — but with governance and human oversight built in.

The headline: **faster delivery, with better consistency.**

**Cue:** "Let me show you it actually running." → click.

---

## Slide 16 — Live Demonstration  ·  ~30s intro, then demo

**Say:**
Now the demo. I'll start with a simple idea — *"a service that transcribes new podcast episodes and
emails me a summary."* Watch how it runs Discovery, generates the requirements brief, designs the
architecture, writes the blueprint, generates the n8n workflow, builds the code, runs the tests, and
delivers a validated result — all inside one conversation, with me approving each step.

**Cue:** Switch to the live app / showcase. Run the flow. Narrate each approval as you click it.

> **Demo tips:**
> - Pre-load the idea so you're not typing live.
> - At the Build stage, point out the **passing tests** and the **Download n8n workflow (JSON)** button.
> - If anything stalls, say "this normally takes a few seconds per stage" and keep talking.
> - Have a screenshot/backup recording ready in case of network issues.

---

## Slide 17 — Closing  ·  ~30s

**Say:**
To wrap up: Project Architect turns AI from an assistant that *answers questions* into an engineering
partner that *designs, automates, validates, and accelerates* software. Instead of jumping between
disconnected tools, you get one continuous workflow.

**One conversation. One workflow. One complete software solution.**

Thank you — I'm happy to take any questions.

**Cue:** Stay on this slide for Q&A, or click to the appendix if a listed question comes up.

---

## Slide 18 — Appendix (Q&A backup)  ·  as needed

Use these if the questions come up. Short, confident answers.

**Q. How is this different from ChatGPT?**
ChatGPT generates answers. Project Architect manages the entire lifecycle — requirements,
architecture, planning, automation, code, and tests — and preserves context the whole way.

**Q. Why LangGraph?**
It gives us stateful workflows: pause after each stage, wait for human approval, and resume later
without losing context.

**Q. Why CrewAI?**
So specialist agents can collaborate — each owns a concern like architecture, implementation, or
validation — instead of one generic model doing everything.

**Q. Why generate n8n workflows?**
Real software is application logic *plus* automation. Generating both delivers a complete solution
instead of leaving automation as manual work afterwards.

**Q. Does it support different tech stacks?**
Yes. You choose the stack during Discovery, and every later stage produces artifacts that match it.

**Q. What's the biggest benefit?**
Going from an idea to a validated, buildable solution in far less time — with humans in control the
entire way.

---

## Quick delivery checklist

- **Open strong, end strong.** Slides 1, 6, 14, and 17 are your anchor moments — slow down there.
- **One message per slide.** Each slide has a bolded key line — if you remember nothing else, say that.
- **Pace:** ~40 seconds per content slide keeps you near 11 minutes with the demo.
- **Trim plan if long:** drop the ⏩ lines on slides 10 and 12 first; never rush slide 6 or the demo.
- **Breathe at transitions.** The **Cue** lines are natural pause points — use them.

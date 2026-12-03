# Speaker script — AI Agent for Spec-Driven Software Delivery

Deck: Project_Architect_AI_Agent_Spec_Driven_Hackathon_2026.pptx (14 slides, about 15 minutes plus the demo). The same notes are in each slide's speaker notes.

## Slide 1 — 

Good morning. We're Shrinivas Jawade and Aniket Wagh from Solutions and Delivery. Our idea is an AI agent for spec-driven software delivery. In one sentence: every role in the delivery lifecycle gets a governed AI agent, and all of those agents work from one shared specification. That spec carries context from the first requirement through design, tasks and tests, so nothing gets lost and quality doesn't depend on who is prompting. And it isn't just a slide: we have a working prototype that we'll demo.

## Slide 2 — 

Here's the problem. Every time work moves between roles, from product owner to scrum master, architect, developer, tester and DevOps, some of the original intent gets lost. On top of that, everyone uses AI differently, so quality depends on the individual. AI tools give advice, but nothing governs them: nothing checks that the process was followed. When a requirement changes, it has to be re-explained to every role. Our working estimate is that 30 to 50 percent of sprint time goes on tool-switching and re-explaining context. We'll validate that number in the pilot.

## Slide 3 — 

This is how it works today. The idea passes from role to role, and each handoff drops context. The real cost is the question at the bottom: nobody can quickly answer whether a given requirement has actually been designed, built and tested, because nothing links a test back to the requirement it proves. Fixing exactly that is what spec-driven development does.

## Slide 4 — 

Our solution is an AI agent for spec-driven delivery, packaged as delivery suites. It rests on three pillars. First, one shared spec: every requirement gets a stable ID, and every acceptance criterion is written in EARS form, as in 'WHEN this happens, the system SHALL do that'. Second, an agent per role, with fixed instructions, so the output doesn't depend on who is using it. Third, governance by default: approval gates that actually check the spec, authenticated users with an audit trail, and Claude Code hooks that control what each phase may change. A team picks a suite and gets the whole way of working. Our first suite is POC Development.

## Slide 5 — 

This is what spec-driven means in practice. On the left is a real fragment of a spec our Product agent writes. Each requirement is a user story with acceptance criteria in EARS form, and each criterion is one testable SHALL statement with a stable ID. On the right, every one of those IDs is traced through the design, an implementation task and a test named after it. The app computes this coverage live for every project, so 'is AC-2.2 tested?' is a glance, not a meeting. These are the same conventions as the open spec-SDLC kit we integrated, so the files are portable.

## Slide 6 — 

Here is the POC Development suite we built. The Product and Scrum agent interviews the product owner and writes the PRD as a spec with IDs. The Architect agent designs the system and has to map every ID. The Developer agent breaks the work into tasks, each tied to IDs. The Tester agent writes runnable code with tests named after the acceptance criteria and runs them in an isolated sandbox. Between each pair there's a human approval gate. When you're ready to go into the real codebase, you export, and Claude Code takes over with the review, security and release agents from the kit. All of this runs on open-source NVIDIA Nemotron models, with Groq and a local Ollama model as fallback.

## Slide 7 — 

A gate isn't just an approve button. The server checks the spec before it lets you pass: at gate one, every requirement must have testable EARS criteria; at gate two, every ID must be mapped in the design; at the task gate, every ID must have a task; and at gate three, tests must pass and reference the IDs they prove. If a gate blocks, one click regenerates the stage using the gate report as feedback. You can override, but that's explicit and lands in the audit log under your name. In the codebase, the Claude Code hooks add hard locks, for example no source edits while you're still in spec or design.

## Slide 8 — 

This is how the tool and the skill combine. There are three ways in: the web UI for a guided, visual experience; a Claude Code skill called /architect that drives the very same pipeline from the developer's IDE; and a small CLI. All three talk to the same API, so they share the same projects, the same spec IDs and the same gates. The output is the standard docs/sdlc folder: requirements, design with traceability, the test report and the generated code. From there, /sdlc in Claude Code continues the work inside the real repository, with hooks enforcing the same spec.

## Slide 9 — 

Under the hood it's deliberately modular. FastAPI and LangGraph run one graph per stage, and each gate is a LangGraph interrupt with checkpoints in SQLite, so a project can be resumed later. The spec layer is a small, separate module that parses requirements, lints them, builds the traceability matrix and enforces the gates. Models are swappable: we run on NVIDIA's open Nemotron models, the big Ultra model for design and code and the fast Lightning model for the interview, with automatic fallback to Groq or a local Ollama model. Generated code runs in an isolated workspace with allow-listed commands and timeouts.

## Slide 10 — 

This is the rework problem from the start of the talk, solved. Say the product owner changes their mind mid-sprint. They type the change in plain language. The Product and Scrum agent doesn't rewrite the spec; it names the operations, such as modify this ID, add that, withdraw this one, and the code applies them and assigns the numbers. So existing IDs never move, and nothing is lost silently. Before anything runs, you get an impact preview: what was added, changed and withdrawn, and exactly which design rows, tasks and tests are now stale. Apply creates spec version two, records who changed what, and re-runs from the Architect. Every stage revises its previous work for just those IDs instead of starting over, and the gates check the trace again. Nobody re-explains anything.

## Slide 11 — 

Now the live demo. I'll type a one-line idea. The Product agent asks a few questions, and I'll say 'you decide'. Watch the spec appear with requirement IDs and EARS criteria; the gate passes and I approve. The Architect produces the design, and the coverage bars fill in. At the Developer and Tester stages you'll see tasks and tests named after the acceptance criteria, and if a gate blocks I'll show the reason and use Auto-fix. Then the key moment: I'll change a requirement mid-way, for example 'students may retake a quiz three times', show the impact preview, apply it, and watch the Architect revise only what changed. Finally I'll export the spec, open it in Claude Code and run /sdlc status, so the same project continues in the codebase. Backup plan: each stage takes a minute or two on the live model, so I'll have a project prepared at each stage, and the app can also run offline.

## Slide 12 — 

The value. Our targets, which we'll baseline and validate in a pilot: about 70 percent faster from idea to a reviewed PRD and architecture, going from two or three days to under four hours; 15 to 20 developer-hours saved per project; full traceability, with every requirement linked to its design, task and test and every decision tied to a user; and one internal Academian project through the POC suite within 30 days of the hackathon. Because quality lives in the agents, improving an agent once improves every team that uses the suite.

## Slide 13 — 

To be clear about what's real: everything on the left works in the prototype today. That's the spec-driven pipeline with gates, the traceability matrix, strict gates with auto-fix and an audited override, the three interfaces on one API, the export into Claude Code, and the open NVIDIA models. On the right is the roadmap: fine-grained per-role file permissions in the UI, the DevOps agent, more suites for other project types, a marketplace to share them across teams, and central versioning so agent improvements reach everyone.

## Slide 14 — 

To close: every role, one spec, governed agents. It's an AI agent that runs the lifecycle spec-first, keeps context intact, enforces quality through real gates, and gets better every time we improve an agent. Our ask is one pilot project in the next 30 days, with a team from Solutions, Delivery and Design. Thank you, and we're happy to take questions.

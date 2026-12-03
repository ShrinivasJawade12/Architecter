# Project Architect — Live Showcase Narration (`showcase.html`)

**Use this while you drive the interactive demo.** It follows the demo screen-by-screen.
Each step has **Say** (what you narrate) and **Do** (what you click). The demo idea is hardcoded:

> *"A service that transcribes new podcast episodes and emails me a summary."*

Stack the demo commits to (consistent across every stage): **Python · FastAPI · SQLite · Whisper · SMTP · n8n.**

> ⏱ Whole walkthrough runs ~4–6 minutes. Each stage shows a ~10s "generating" animation — talk over it,
> don't wait in silence.

---

## 0 — Start screen (the idea)  ·  ~20s

**Say:**
This is the actual product. Everything starts with one plain-English idea — here, *"transcribe new
podcast episodes and email me a summary."* No forms, no config. I just describe what I want and hit
send.

**Do:** Show the pre-filled idea in the composer → click **Send / Start**.

---

## 1 — Discovery: the interview  ·  ~40s

**Say:**
First stage — **Discovery**. Instead of guessing, it interviews me like a solution architect. Notice
it's not open-ended typing — it asks focused questions with sensible options, and the most likely
answer is **pre-selected** so I can move fast: solo creators, Python/FastAPI, a single cloud VM, and
**SQLite** for the database.

That last one matters — SQLite, because this is a lean POC on one VM with no database server to run.
Whatever I pick here flows into every later stage.

**Do:** Glance over the four questions (users · backend · hosting · database). Adjust one if you want
to show it's interactive → click **Send/Submit answers**.

> 💡 Point at the database question: "I'm choosing SQLite here — watch it stay consistent all the way
> to the generated code."

---

## 2 — Discovery: the Requirements Brief  ·  ~40s

**Say:**
With enough answers, Discovery stops asking and produces a structured **Requirements Brief** — goal,
users, core features, a high-level flow diagram, the data model, the tech stack, constraints, and
explicit assumptions. This is a real artifact I can read and download, not a chat reply.

And here's the control point: there's an **approval gate**. Nothing proceeds until I approve. If
something's wrong, I type what to change and it regenerates.

**Do:** Scroll the brief; point at the **High-Level Flow** mermaid diagram and the **Tech Stack**
line (SQLite). Then click **Approve →**.

---

## 3 — System Design (Architecture)  ·  ~50s

**Say:**
Now **Architecture**. Watch the live log — this isn't one prompt. A **Data Modeler**, a **Security
Expert**, and a **Lead Architect** work in sequence, then the lead synthesises one design.

*(when the artifact appears)*

Here's the result: the components, a **system diagram**, the data storage and queue strategy — note
it uses a **SQLite job table** as a simple queue, no broker to operate — a full **ER diagram**, the
security design, and a tech-choices table with the trade-offs spelled out. Every choice is justified.

Same pattern: review, then approve. I can also refine with feedback and it keeps all the context.

**Do:** Let the agent log play; when the doc renders, scroll to the **System Diagram** and **ER
Diagram**. Click **Approve →**.

> ⏩ Short on time: skip reading the tables, just show the two diagrams and approve.

---

## 4 — Implementer (the blueprint)  ·  ~45s

**Say:**
Next, the **Implementer** turns that design into a precise build blueprint — before any code. It
lists the exact project structure, file-by-file responsibilities, the **database schema**, the API
endpoint reference, the n8n automation guide, and how to run and test it.

Notice it's grounded in the approved design: stdlib **`sqlite3`**, a `db.py` for the connection and
schema — exactly the stack we chose in Discovery. A developer could hand this to anyone and they'd
know precisely what to build.

**Do:** Scroll to the **File & Folder Structure** and the **API Endpoint Reference** table. Click
**Approve →**.

---

## 5 — Build & Test (the proof)  ·  ~60s

**Say:**
Final stage — **Build**. Most AI stops at advice. This actually writes the project and **proves it
runs**.

*(point at the banner)*

Right at the top: **5 tests passed.** It generated `app/db.py`, `app/summarise.py`, and the test
file — then executed the tests itself. So it's not "this should work," it's "this *does* work."

You can see the real generated code — the SQLite `db.py` with `init_db` and `save_summary`, the
summariser, and the unit tests that exercise both.

And this is the part people love: it also generates the **n8n automation workflow** — every box here
is a real n8n node, on a schedule, no custom cron. And I can **download it as JSON right here** and
import it straight into n8n.

**Do:**
1. Point at the green **"5 tests passed"** banner.
2. Scroll through `db.py` → `summarise.py` → `test_core.py`.
3. Scroll to **Automation Flow (n8n)**; show the node table + mermaid diagram.
4. Click **⬇ Download n8n workflow (JSON)** — show the file downloads.
5. Click **Approve →**.

> 💡 If you have n8n open: import the downloaded JSON live to show the 7 nodes appear wired up.

---

## 6 — Done: the full blueprint  ·  ~25s

**Say:**
And that's the whole lifecycle — from one sentence to requirements, architecture, an implementation
plan, automation, and **tested, working code** — in a single conversation, with me approving every
step.

Everything is consolidated into one final blueprint, and I can **download all stages** as a single
document to hand to the team.

**Do:** Show the consolidated **Final Blueprint** card → click **⬇ Download all stages (.md)**.
Optionally open the **history** sidebar to show the saved project.

---

## Closing line (back to the deck or to wrap)

**Say:**
One conversation. One workflow. One complete, validated software solution — and the human stayed in
control the entire time.

---

## Demo safety checklist

- **Pre-load the idea** (it's hardcoded) so you never type live.
- **Talk over the ~10s "generating" animations** — that's your moment to explain the stage.
- **Anchor moments:** the SQLite choice in Discovery (consistency), the **5 tests passed** banner, and
  the **n8n JSON download**. Land those three and the demo succeeds.
- **If a stage looks slow:** "each stage normally takes a few seconds — in the real run it's calling
  the models." Keep narrating.
- **Fallback:** keep a screen-recording of a full successful run in case of a display/network hiccup.
- **Consistency call-back:** when you hit `db.py` in the Build stage, say *"this is the SQLite we
  picked in the very first question"* — it shows the pipeline never loses context.

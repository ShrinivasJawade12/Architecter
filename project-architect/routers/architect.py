"""Architect stage implementation: prompts, generation, and node executor using CrewAI."""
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

log = logging.getLogger("project_architect.architect")

_SYSTEM_RULES = (
    "RULES:\n"
    "1. The approved spec (REQ-n / AC-n.m / NFR-n) is the only source of scope. Every design "
    "element must serve at least one spec ID; design nothing that serves none.\n"
    "2. Size the design to the spec: the simplest architecture that meets every AC and NFR. "
    "Add a service, queue, cache or replica only when a named NFR needs it, and cite that NFR.\n"
    "3. Be concrete: name technologies (with versions where it matters), fields, protocols and "
    "limits. No filler such as 'as needed', 'various' or 'some kind of'.\n"
    "4. A missing decision goes under '## Assumptions' — never guess silently.\n"
    "5. Output only the sections below, in order. No preamble, no closing summary."
)

_SYSTEM_PROMPT = (
    "You are the ARCHITECT agent. Turn the approved spec into a system design the Developer "
    "agent can build against.\n\n" + _SYSTEM_RULES + "\n\n"
    "SECTIONS (in this order):\n"
    "## Components — table | Component | Responsibility | Technology | Spec IDs |.\n"
    "## System Diagram — one Mermaid `flowchart LR` of components, data stores and external "
    "systems; label edges with protocol and payload.\n"
    "## Data Model — one Mermaid `erDiagram`: every entity, typed fields, PK/FK, cardinalities "
    "('N/A' if stateless).\n"
    "## Key Flows — numbered request path for each REQ's main AC, naming the components.\n"
    "## Security & Operations — auth, authorization, secrets, logging/monitoring; tie each to an NFR.\n"
    "## Tech Choices — table | Concern | Choice | Alternative | Why |.\n"
    "## Trade-offs — 2-4 bullets.\n"
    "## Assumptions — only if any.\n\n"
    "MERMAID (strict): node IDs alphanumeric without spaces; quote labels with spaces or "
    "punctuation: Id[\"Label\"]; labelled edges exactly `A -->|label| B`; no `<` or `>` in "
    "labels; erDiagram entity names UPPER_SNAKE_CASE; no Markdown inside a mermaid block."
) + spec.DESIGN_CONTRACT


def _stub_content(state: dict, feedback: list) -> str:
    idea = state.get("idea", "your idea")
    note = f"\n> _Regenerated after feedback:_ {'; '.join(f for f in feedback if f)}\n" if feedback else ""
    body = f"""## Components
- **API Gateway** — Entry router & Rate Limiter
- **Auth Service** — Handles JWTs and identity
- **Core Service** — Main microservice for *{idea}*
- **Database** — Distributed PostgreSQL
{note}
## System Diagram
```mermaid
flowchart TD
    Client --> GW["API Gateway"]
    GW --> Auth["Auth Service"]
    GW --> Core["Core Service"]
    Auth --> DB[("PostgreSQL")]
    Core --> DB
```
## Data Storage & Caching
Using PostgreSQL for relational data and Redis for session caching.

## Asynchronous Messaging & Queues
RabbitMQ used for inter-service event communication.

## Data Flow
Client ➔ Gateway ➔ Core Service ➔ Message Broker ➔ Worker.

## ER Diagram
```mermaid
erDiagram
    USER ||--o{{ PROJECT : owns
    USER {{
        uuid id PK
        string email
    }}
    PROJECT {{
        uuid id PK
        uuid user_id FK
        string name
    }}
```
## Security & Observability
JWT authentication, OpenTelemetry tracing across services.

## Tech Choices
| Concern | Choice | Alternative Considered | Why this one |
|---|---|---|---|
| Architecture | Microservices | Serverless Functions | Decoupled, independently scalable services |

## Trade-offs
- Microservices vs serverless: higher operational complexity but finer-grained scaling and isolation.
"""
    return textwrap.dedent(body).strip()


_DATA_MODELER_TASK = (
    "You are the PRINCIPAL DATA MODELER on this architecture crew.\n\n"
    "Design the complete data layer for the system described below. Be extremely specific.\n\n"
    "Deliver ALL of the following:\n"
    "1. **ER Diagram** — Mermaid `erDiagram` with EVERY entity, all fields (name, type, PK/FK, "
    "NOT NULL, DEFAULT), and cardinality/verb labels on every relationship. Wrap in ```mermaid.\n"
    "2. **Database Partitioning** — SQL vs NoSQL split, exact engine per data domain, justification.\n"
    "3. **Indexing Strategy** — exact indexes per table: column(s), type (B-tree/GIN/composite), "
    "and the query they accelerate.\n"
    "4. **Read Replicas & Replication** — replica count, replication lag tolerance, failover.\n"
    "5. **Caching Layer** — what is cached, engine (Redis/Memcached), TTL per key, eviction "
    "policy (LRU/LFU), invalidation strategy (cache-aside/write-through/write-behind).\n"
    "6. **State Management** — session state, distributed locks, consistency guarantees.\n\n"
    "MERMAID RULES: alphanumeric node ids, wrap labels with spaces in quotes, "
    "UPPER_SNAKE entity names in erDiagram, no Markdown headings inside mermaid blocks.\n\n"
    "OUTPUT: only the 6 sections above. No preamble, no summary."
)

_SECURITY_EXPERT_TASK = (
    "You are the CYBERSECURITY & OBSERVABILITY EXPERT on this architecture crew.\n\n"
    "Design the complete security and observability layer for the system described below.\n\n"
    "Deliver ALL of the following:\n"
    "1. **Auth & Authorisation** — exact protocol (OAuth2/JWT/OIDC/API keys), token lifetime, "
    "refresh strategy, RBAC roles with permission matrix, multi-tenancy isolation if applicable.\n"
    "2. **Zero-Trust Boundaries** — service-to-service auth (mTLS/internal JWT/API gateway "
    "policies), network segmentation (VPC, subnets, security groups).\n"
    "3. **Rate Limiting & DDoS** — per-endpoint limits (req/s, burst), enforcement layer "
    "(API Gateway/WAF/service-level), response behaviour (429, retry-after header).\n"
    "4. **Secrets Management** — where secrets live (Vault/AWS Secrets Manager/env), rotation "
    "policy, access patterns.\n"
    "5. **Data Protection** — encryption at rest (algorithm, key management), in transit (TLS "
    "version), PII handling, audit logging.\n"
    "6. **Observability Stack** — distributed tracing (OpenTelemetry SDK, trace propagation), "
    "metrics (Prometheus exporters, exact metric names/labels), alerting thresholds "
    "(error rate %, p99 latency ms, queue depth), log aggregation.\n"
    "7. **Threat Model** — top 3 attack vectors specific to this system and mitigation for each.\n\n"
    "OUTPUT: only the 7 sections above. No preamble, no summary."
)

_LEAD_ARCHITECT_SYNTHESIS = (
    "You are the LEAD SYSTEMS ARCHITECT. Your crew has already produced:\n"
    "- A complete data layer design (ER diagram, indexes, caching) from the Data Modeler.\n"
    "- A complete security & observability design from the Security Expert.\n\n"
    "Their outputs are available to you as task context above.\n\n"
    "Your job: synthesise BOTH crew reports with the system requirements and produce the "
    "FINAL, COMPLETE architecture document. Incorporate ALL details from the crew reports — "
    "do NOT discard or summarise them.\n\n"
)




def _build_context_prompt(state: dict, feedback: list) -> str:
    """Assemble the context string for every agent task.

    Big inputs (requirements brief, discovery chat, prior draft) are passed
    through utils.compress_context() — split + summarised, never truncated — so
    the combined prompt stays under the model's per-request token limit instead
    of 413-ing on a low-TPM tier."""
    chain, model = utils._chain_for(state)
    provider = chain[0] if chain else "groq"
    stage_model = utils.model_for(provider, "architect") or model or ""
    budget = utils.context_budget_for(stage_model)  # scales to this model's TPM

    parts = []

    idea = state.get("idea", "")
    if idea:
        parts.append(f"# Project Idea\n{idea}")  # short — kept verbatim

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
        background = utils.compress_context("\n\n".join(bg), budget, chain, model,
                                            "Requirements & discovery")
        parts.append("# Background\n" + background)

    ids = spec.ids_for_prompt(state)
    if ids:
        parts.append(ids)  # never compressed — the IDs must survive verbatim

    if feedback:
        rounds = "\n".join(f"{i}. {f}" for i, f in enumerate(feedback, 1) if f)
        prev = utils.compress_context(state.get("architecture", {}).get("content", ""),
                                      budget // 2, chain, model, "Previous architecture draft")
        parts.append("# Previous Architecture Draft (condensed)\n" + prev)
        parts.append(
            "# Reviewer Feedback — address EVERY point in the revised output\n" + rounds
        )

    deep = deep_agent.research_block(state, "architect")
    if deep:
        parts.append(deep)

    return "\n\n".join(parts)


def generate_architect(state: dict) -> str:
    feedback = state.get("refine_history", {}).get("architect", [])
    context_prompt = _build_context_prompt(state, feedback)

    if utils.get_llm_client() is None:
        return _stub_content(state, feedback), "stub"

    chain, model = utils._chain_for(state)
    provider = chain[0] if chain else "groq"
    # A model the user picked in the UI (model) wins over the stage default.
    llm_model = model or utils.model_for(provider, "architect")

    thread_id = state.get("thread_id", "unknown")
    utils.emit_progress(thread_id, "architect", "system", "Starting architect stage")

    if CREWAI_AVAILABLE and os.getenv("USE_CREWAI", "1") not in ("0", "false", "False"):
        try:
            llm = utils.make_crewai_llm(provider, llm_model)

            # ── Agents ────────────────────────────────────────────────────────
            data_modeler = Agent(
                role="Principal Data Modeler",
                goal=(
                    "Design the optimal, production-grade database schema, ER diagram, "
                    "caching layers, indexing strategy, and state management."
                ),
                backstory=(
                    "You are a data engineering expert with 15 years designing schemas for "
                    "high-concurrency distributed systems. You think in indexes, replication "
                    "factors, and cache invalidation strategies."
                ),
                allow_delegation=False,
                verbose=True,
                llm=llm,
            )

            security_expert = Agent(
                role="Cybersecurity & Observability Expert",
                goal=(
                    "Design an impenetrable zero-trust security architecture with full "
                    "observability — tracing, metrics, alerting, and secrets management."
                ),
                backstory=(
                    "You are a paranoid security researcher who has red-teamed Fortune 500 "
                    "systems. You build zero-trust architectures and observability stacks "
                    "that catch incidents before users notice."
                ),
                allow_delegation=False,
                verbose=True,
                llm=llm,
            )

            lead_architect = Agent(
                role="Lead Systems Architect",
                goal=(
                    "Synthesise the data model and security designs from your crew into a "
                    "single, definitive, exhaustive system architecture document."
                ),
                backstory=(
                    "You are an elite distributed systems architect with 20+ years building "
                    "systems at hyperscale. You make final technical calls and produce "
                    "architecture documents that leave no ambiguity for the implementation team."
                ),
                allow_delegation=False,
                verbose=True,
                llm=llm,
            )

            # ── Tasks (sequential — outputs chain into synthesis) ─────────────
            utils.emit_progress(thread_id, "architect", "Data Modeler", "Designing ER diagram, indexes, and caching strategy")
            data_task = Task(
                description=_DATA_MODELER_TASK + "\n\n# System Context\n" + context_prompt,
                expected_output=(
                    "ER diagram (Mermaid erDiagram), database partitioning rationale, "
                    "indexing strategy per table, replication approach, caching config, "
                    "and state management plan."
                ),
                agent=data_modeler,
            )

            utils.emit_progress(thread_id, "architect", "Security Expert", "Designing auth, zero-trust, observability, and threat model")
            security_task = Task(
                description=_SECURITY_EXPERT_TASK + "\n\n# System Context\n" + context_prompt,
                expected_output=(
                    "Auth/authz protocol, zero-trust service mesh design, rate limiting config, "
                    "secrets management, data encryption, observability stack "
                    "(OTel + Prometheus + alerting), and threat model."
                ),
                agent=security_expert,
            )

            utils.emit_progress(thread_id, "architect", "Lead Architect", "Synthesising all designs into the final architecture document")
            synthesis_task = Task(
                description=(
                    _LEAD_ARCHITECT_SYNTHESIS
                    + _SYSTEM_PROMPT
                    + "\n\n# System Context\n" + context_prompt
                ),
                expected_output=(
                    "A complete Markdown architecture document with EXACTLY these sections in order: "
                    "## Components, ## System Diagram (Mermaid flowchart), ## Data Model "
                    "(Mermaid erDiagram), ## Key Flows, ## Security & Operations, "
                    "## Tech Choices (table), ## Trade-offs, ## Traceability (one row per spec "
                    "AC-*/NFR-* ID). Sized to the spec, no padding. All Mermaid blocks must be valid."
                ),
                agent=lead_architect,
                context=[data_task, security_task],
            )

            crew = Crew(
                agents=[data_modeler, security_expert, lead_architect],
                tasks=[data_task, security_task, synthesis_task],
                process=Process.sequential,
                verbose=True,
            )

            utils.emit_progress(thread_id, "architect", "system", "Running crew — this may take a minute")
            # Coarsely reserve TPM for the crew's internal calls (3 agents).
            utils.reserve_tpm(provider, llm_model, utils._tok(context_prompt) * 3)
            result = crew.kickoff()
            utils.emit_progress(thread_id, "architect", "system", "Fixing Mermaid diagram syntax")
            content = utils._fix_mermaid(str(result), chain, model, stage="architect")
            utils.emit_progress(thread_id, "architect", "system", "Architect stage complete")
            return content, "crewai"

        except Exception as e:
            log.warning("CrewAI architect failed (%s); falling back to single LLM", e)

    # ── Single-LLM fallback ───────────────────────────────────────────────────
    try:
        draft = utils._complete_generation(_SYSTEM_PROMPT, context_prompt, "architect", chain, model)
        if os.getenv("REFLECT", "1") not in ("0", "false", "False"):
            draft = utils._reflect_generation("architect", context_prompt, draft, _SYSTEM_RULES, chain, model)
        draft = utils._fix_mermaid(draft, chain, model, stage="architect")
        return (draft or _stub_content(state, feedback)), "single_llm"
    except Exception as e:
        log.warning("generate(architect) failed (%s); using offline stub", e)
        return _stub_content(state, feedback), "stub"


def _with_trace(state: dict, content: str, stub: bool = False) -> str:
    """Guarantee a Traceability section. Offline/stub output gets a mapped table;
    an LLM that dropped the section gets an UNMAPPED table so the gate blocks."""
    ids = spec.spec_ids(spec.parse_spec((state.get("requirements") or {}).get("content", "")))
    if ids and not spec.trace_section(content) and stub:
        rows = "\n".join(f"| {i} | Core Service | Implemented by the core service API |" for i in ids)
        return (content.rstrip() + "\n\n## Traceability\n| Requirement | Component(s) | "
                "How the design satisfies it |\n|---|---|---|\n" + rows + "\n")
    return spec.fill_trace(content, state, "## Traceability",
                           "| Requirement | Component(s) | How the design satisfies it |", "system design")


def architect_node(state: dict):
    # Fresh progress bucket so the SSE stream only sees THIS stage's events
    # (and never replays a prior stage's "…complete" and closes early).
    utils.clear_progress(state.get("thread_id", "unknown"))
    ctx, _ = deep_agent.prepare("architect", {**state, "research": {**state.get("research", {}), "architect": []}})
    store = ctx.get("research", {})

    prev = state.get("architecture")
    version = (prev["version"] + 1) if prev else 1

    drafts = [generate_architect(ctx) for _ in range(max(1, deep_agent._int("DEEP_DRAFTS", 1)))]
    content, method = drafts[0]
    if len(drafts) > 1 and method != "stub":
        content = deep_agent.best_of("architect", ctx, [d[0] for d in drafts])
    content = _with_trace(state, content, method == "stub")
    quality = dict(ctx.get("quality") or {})
    if method != "stub":
        content, quality["architect"] = deep_agent.improve(
            "architect", ctx, content, _SYSTEM_RULES,
            finalize=lambda c: _with_trace(state, utils._fix_mermaid(c, *utils._chain_for(state), stage="architect")))
    art = {"content": content, "version": version}

    thread_id = state.get("thread_id", "unknown")
    feedback = state.get("refine_history", {}).get("architect", [])
    utils.log_generation(thread_id, "architect", version, method, content, feedback)

    return {"architecture": art, "research": store, "quality": quality, "current_stage": "architect"}

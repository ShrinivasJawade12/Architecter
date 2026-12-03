"""Deep agent — the quality loop wrapped around every generation stage.

Agentic patterns used (each one cheap enough for a live demo):

1. Plan-and-Execute   — a planner writes a todo list + web-search queries first.
2. Grounded research  — web search (Playwright) + fetch/read the top pages; the
                        draft must cite them as [S1], [S2] …
3. Best-of-N          — optional (DEEP_DRAFTS=2): N drafts, the judge keeps the best.
4. Reviewer panel     — Spec, Correctness, Security and Completeness critics score
                        the draft against a rubric and list concrete issues.
5. Deterministic gate — the spec traceability gate is merged into the review, so
                        an LLM can never "pass" what the gate blocks.
6. Reflexion loop     — a fixer revises using every issue; the panel re-scores;
                        the best-scoring version is kept (never a regression).
                        Stops at DEEP_MIN_SCORE or after DEEP_MAX_LOOPS rounds.

The report (plan, sources, per-round scores and issues) is stored in
state["quality"][stage] and shown in the UI.

Env: DEEP_AGENT=1, DEEP_MIN_SCORE=8, DEEP_MAX_LOOPS=2, DEEP_DRAFTS=1,
     DEEP_FETCH_PAGES=2, WEB_RESEARCH=1.
"""
from __future__ import annotations

import html
import json
import logging
import os
import re
import urllib.request

from . import spec, utils

log = logging.getLogger("project_architect.deep_agent")

_FOCUS = {
    "architect": "system design / architecture",
    "implementer": "implementation plan",
    "builder": "runnable source code and tests",
}

_PANEL = {
    "Spec": "Every AC-*/NFR-* ID in the spec is satisfied and traced; nothing out of scope is added.",
    "Correctness": "Technically correct and buildable: real libraries/APIs/versions, consistent names, "
                   "valid Mermaid/JSON, logic that would actually work.",
    "Security": "Auth, secrets, input validation, webhook signature checks, least privilege, "
                "error handling and logging are handled where the spec needs them.",
    "Completeness": "Every required section is present and concrete — no placeholders, TODOs, "
                    "'as needed' or hand-waving; edge cases and failures covered.",
}


def enabled() -> bool:
    return os.getenv("DEEP_AGENT", "1") not in ("0", "false", "False", "no")


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _json(raw: str) -> dict:
    m = re.search(r"\{.*\}", raw or "", re.S)
    if not m:
        return {}
    try:
        v = json.loads(m.group(0))
        return v if isinstance(v, dict) else {}
    except Exception:
        return {}


def _llm(state: dict, system: str, user: str, stage: str, json_mode: bool = False) -> str:
    chain, model = utils._chain_for(state)
    return utils.complete_llm([{"role": "system", "content": system},
                               {"role": "user", "content": user}],
                              stage=stage, model=model, json_mode=json_mode, chain=chain) or ""


def _say(state: dict, stage: str, agent: str, msg: str) -> None:
    utils.emit_progress(state.get("thread_id", "unknown"), stage, agent, msg)


# ── 1. Plan ──────────────────────────────────────────────────────────────────
def plan(stage: str, state: dict) -> dict:
    idea = state.get("idea", "")
    ids = spec.ids_for_prompt(state)
    fallback = {"todos": [], "queries": [utils.search_query(idea, f"{_FOCUS[stage]} best practices")]}
    try:
        raw = _llm(state,
                   "You are the PLANNER of a deep agent. Before the " + _FOCUS[stage] + " is written, "
                   "make a short plan. Reply ONLY with JSON: {\"todos\": [5-7 concrete steps], "
                   "\"queries\": [2-3 precise web-search queries for official docs, APIs, libraries or "
                   "known pitfalls this work depends on]}. Queries are keywords, not sentences.",
                   f"Idea: {idea}\n\n{ids}", stage, json_mode=True)
        p = _json(raw)
        todos = [str(t) for t in (p.get("todos") or [])][:7]
        queries = [str(q) for q in (p.get("queries") or []) if str(q).strip()][:3]
        return {"todos": todos, "queries": queries or fallback["queries"]}
    except Exception as e:
        log.info("deep plan failed (%s): %s", stage, e)
        return fallback


# ── 2. Research ──────────────────────────────────────────────────────────────
def fetch_page(url: str, max_chars: int = 1800) -> str:
    """Read a public page's main text (http/https only, short timeout)."""
    if not re.match(r"^https?://", url or ""):
        return ""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": utils._UA})
        with urllib.request.urlopen(req, timeout=10) as r:  # noqa: S310 — scheme checked above
            if "html" not in (r.headers.get("Content-Type") or "") and "text" not in (r.headers.get("Content-Type") or ""):
                return ""
            body = r.read(400_000).decode("utf-8", "ignore")
    except Exception as e:
        log.info("fetch %s failed: %s", url, e)
        return ""
    body = re.sub(r"(?is)<(script|style|nav|header|footer|svg|noscript)[^>]*>.*?</\1>", " ", body)
    text = html.unescape(re.sub(r"(?s)<[^>]+>", " ", body))
    return " ".join(text.split())[:max_chars]


def research(stage: str, state: dict, queries: list[str]) -> list[dict]:
    if not utils.research_enabled():
        return []
    sources, seen = [], set()
    for q in queries[:3]:
        _say(state, stage, "Researcher", f"Searching: {q}")
        for r in utils.search_web(q, 4):
            if r.get("url") and r["url"] not in seen:
                seen.add(r["url"])
                sources.append({**r, "query": q})
    for s in sources[:_int("DEEP_FETCH_PAGES", 2)]:
        _say(state, stage, "Researcher", f"Reading {s['url'][:80]}")
        s["excerpt"] = fetch_page(s["url"])
    return sources[:8]


def research_block(state: dict, stage: str) -> str:
    """Prompt block with the plan + cited sources for this stage ('' if none)."""
    q = (state.get("quality") or {}).get(stage) or {}
    srcs = (state.get("research") or {}).get(stage) or []
    parts = []
    if q.get("plan", {}).get("todos"):
        parts.append("# Plan (from the planner agent)\n" + "\n".join(f"- {t}" for t in q["plan"]["todos"]))
    if srcs:
        lines = []
        for i, s in enumerate(srcs, 1):
            ex = (s.get("excerpt") or s.get("snippet") or "")[:700]
            lines.append(f"[S{i}] {s.get('title','')} — {s.get('url','')}\n{ex}")
        parts.append("# Web Research — use where relevant and cite as [S1], [S2] …; "
                     "never invent sources\n" + "\n\n".join(lines))
    return "\n\n".join(parts)


def prepare(stage: str, state: dict) -> tuple[dict, dict]:
    """Plan + research before drafting. Returns (state_for_generation, report)."""
    if not enabled() or utils.get_llm_client() is None:
        return state, {}
    _say(state, stage, "Planner", "Planning the work and research queries")
    p = plan(stage, state)
    srcs = research(stage, state, p["queries"])
    store = {**(state.get("research") or {}), stage: srcs}
    report = {"plan": p, "sources": [{k: s.get(k) for k in ("title", "url", "query")} for s in srcs],
              "rounds": [], "patterns": ["plan-and-execute", "web research", "reviewer panel",
                                          "spec gate", "reflexion"]}
    quality = {**(state.get("quality") or {}), stage: report}
    return {**state, "research": store, "quality": quality}, report


# ── 4/5. Review ──────────────────────────────────────────────────────────────
def _gate(stage: str, state: dict, artifact) -> list[str]:
    key = {"architect": "architecture", "implementer": "implementation", "builder": "build"}[stage]
    try:
        g = spec.gate_check(stage, state, {key: artifact})
        return g.get("blocking") or []
    except Exception as e:
        log.info("gate in review failed: %s", e)
        return []


def _as_text(artifact) -> str:
    if isinstance(artifact, dict):  # builder: content + files
        files = "\n\n".join(f"### {f.get('path')}\n```\n{(f.get('content') or '')[:3500]}\n```"
                            for f in (artifact.get("files") or [])[:14])
        t = artifact.get("test") or {}
        return (artifact.get("content") or "")[:3000] + "\n\n# Files\n" + files + \
            (f"\n\n# Test run\npassed={t.get('passed')} failed={t.get('failed')}" if t else "")
    return artifact or ""


def review(stage: str, state: dict, artifact) -> dict:
    """Reviewer panel + deterministic gate → {score, summary, issues[]}."""
    rubric = "\n".join(f"- {k}: {v}" for k, v in _PANEL.items())
    text = _as_text(artifact)
    try:
        raw = _llm(state,
                   "You are a REVIEW PANEL of four strict senior reviewers (Spec, Correctness, Security, "
                   "Completeness) for a " + _FOCUS[stage] + ". Score each 0-10 against the rubric, then "
                   "list concrete issues. Reply ONLY with JSON: {\"scores\": {\"Spec\": n, \"Correctness\": n, "
                   "\"Security\": n, \"Completeness\": n}, \"summary\": \"one sentence\", \"issues\": "
                   "[{\"reviewer\": \"...\", \"severity\": \"high|medium|low\", \"where\": \"section or file\", "
                   "\"problem\": \"...\", \"fix\": \"exact change to make\"}]}. Max 10 issues, most severe "
                   "first. Do not report style nits.\n\nRUBRIC:\n" + rubric,
                   spec.ids_for_prompt(state) + "\n\n# Artifact under review\n" + text[:24000],
                   stage, json_mode=True)
        r = _json(raw)
    except Exception as e:
        log.warning("deep review failed (%s): %s", stage, e)
        r = {}
    scores = {k: max(0, min(10, int(v))) for k, v in (r.get("scores") or {}).items()
              if isinstance(v, (int, float)) and k in _PANEL}
    issues = [i for i in (r.get("issues") or []) if isinstance(i, dict)][:10]
    for b in _gate(stage, state, artifact):
        issues.insert(0, {"reviewer": "Spec gate", "severity": "high", "where": "Traceability",
                          "problem": b, "fix": "Map every listed ID exactly as the gate requires."})
    score = round(sum(scores.values()) / len(scores), 1) if scores else 0.0
    if any(i.get("reviewer") == "Spec gate" for i in issues):
        score = min(score, 5.0)
    return {"score": score, "scores": scores, "summary": r.get("summary", ""), "issues": issues,
            "reviewed": bool(scores)}


def _feedback(rv: dict) -> str:
    return "Deep-agent review (score %.1f/10). Fix EVERY issue:\n" % rv["score"] + "\n".join(
        f"- [{i.get('severity')}] {i.get('where')}: {i.get('problem')} → {i.get('fix')}"
        for i in rv["issues"])


# ── 6. Fix (Reflexion) ──────────────────────────────────────────────────────
def _fix_text(stage: str, state: dict, content: str, rv: dict, rules: str) -> str:
    out = _llm(state,
               "You are the FIXER of a deep agent. Revise the " + _FOCUS[stage] + " so every review issue "
               "is resolved. Keep everything that is already correct: all sections and their order, "
               "spec IDs, the Traceability table, valid Mermaid. Output ONLY the complete revised "
               "artifact — no preamble.\n\n" + (rules or ""),
               _feedback(rv) + "\n\n# Current artifact\n" + content, stage)
    return out if len((out or "").strip()) > len(content) * 0.5 else content  # refuse truncation


def improve(stage: str, state: dict, artifact, rules: str = "", regenerate=None,
            finalize=None) -> tuple[object, dict]:
    """Review → fix → re-review loop. Keeps the best version.

    Text stages are fixed by the fixer LLM; the builder passes `regenerate(feedback)`
    so code is rebuilt (and its tests re-run). `finalize(artifact)` re-applies
    deterministic post-processing (trace table, Mermaid fix) after each fix."""
    report = dict((state.get("quality") or {}).get(stage) or {})
    report.setdefault("rounds", [])
    if not enabled() or utils.get_llm_client() is None:
        return artifact, report
    min_score, loops = _int("DEEP_MIN_SCORE", 8), _int("DEEP_MAX_LOOPS", 2)

    _say(state, stage, "Review panel", "Spec · Correctness · Security · Completeness reviewing")
    rv = review(stage, state, artifact)
    best, best_rv = artifact, rv
    report["rounds"].append({"round": 0, "score": rv["score"], "scores": rv["scores"],
                             "summary": rv["summary"], "issues": rv["issues"]})
    for n in range(1, loops + 1):
        if best_rv["score"] >= min_score or not best_rv["issues"] or not best_rv["reviewed"]:
            break
        _say(state, stage, "Fixer", f"Round {n}: fixing {len(best_rv['issues'])} issue(s) "
                                    f"(score {best_rv['score']}/10)")
        try:
            if regenerate is not None:
                cand = regenerate(_feedback(best_rv))
            else:
                cand = _fix_text(stage, state, best, best_rv, rules)
            if finalize is not None:
                cand = finalize(cand)
        except Exception as e:
            log.warning("deep fix round %d failed (%s): %s", n, stage, e)
            break
        _say(state, stage, "Review panel", f"Round {n}: re-scoring")
        rv = review(stage, state, cand)
        kept = rv["score"] >= best_rv["score"]
        report["rounds"].append({"round": n, "score": rv["score"], "scores": rv["scores"],
                                 "summary": rv["summary"], "issues": rv["issues"], "kept": kept})
        if kept:
            best, best_rv = cand, rv
    report["final_score"] = best_rv["score"]
    report["passed"] = best_rv["score"] >= min_score
    report["open_issues"] = best_rv["issues"]
    _say(state, stage, "Review panel", f"Final quality score {best_rv['score']}/10")
    return best, report


def best_of(stage: str, state: dict, drafts: list) -> object:
    """Best-of-N: score each draft with the panel, return the best."""
    if len(drafts) < 2:
        return drafts[0] if drafts else ""
    scored = [(review(stage, state, d)["score"], i) for i, d in enumerate(drafts)]
    return drafts[max(scored)[1]]

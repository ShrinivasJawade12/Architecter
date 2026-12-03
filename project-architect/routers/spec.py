"""Spec-driven development layer (aligned with spec-sdlc-kit / the sdlc/ folder).

The approved Discovery brief is the SPEC — the single source of truth. Every
requirement has a stable ID, and every later stage must trace back to it:

    REQ-n      a functional requirement (user story)
    AC-n.m     an acceptance criterion of REQ-n, written in EARS form
               ("WHEN <trigger>, the system SHALL <response>")
    NFR-n      a measurable non-functional requirement
    T-n        an implementation task (Implementer stage)

This module:
  - holds the prompt CONTRACTS that each stage appends to its system prompt,
  - parses the spec and finds ID references in design / plan / code,
  - builds the traceability matrix + coverage the UI shows,
  - runs the GATE CHECK that blocks "approve" while the spec or the trace is
    incomplete (strict by default; SPEC_STRICT=0 turns blocks into warnings),
  - exports a project as the kit's docs/sdlc/<slug>/ artifacts so the
    /sdlc Claude Code workflow (and the kit's scripts) can continue from it.
"""
from __future__ import annotations

import io
import json
import os
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path

STRICT = os.getenv("SPEC_STRICT", "1") not in ("0", "false", "False")
WORKSPACES = Path(__file__).parent.parent / "workspaces"

# ---------------------------------------------------------------------------
# Prompt contracts
# ---------------------------------------------------------------------------
EARS_HELP = (
    "EARS patterns (each criterion is ONE testable SHALL statement):\n"
    "  Ubiquitous: The system SHALL <response>.\n"
    "  Event:      WHEN <trigger>, the system SHALL <response>.\n"
    "  State:      WHILE <state>, the system SHALL <response>.\n"
    "  Unwanted:   IF <condition>, THEN the system SHALL <response>.\n"
    "  Optional:   WHERE <feature is included>, the system SHALL <response>."
)

DISCOVERY_CONTRACT = (
    "\n\nSPEC CONTRACT (spec-driven development — MANDATORY in the ready brief):\n"
    "The brief is the SPEC, the single source of truth. After '## Core Features' include:\n"
    "## Requirements\n"
    "One block per functional requirement, numbered from 1:\n"
    "### REQ-1: <short title>\n"
    "As a **<user>**, I want **<action>**, so that **<benefit>**.\n"
    "- **AC-1.1** WHEN <trigger>, the system SHALL <observable result>.\n"
    "- **AC-1.2** IF <bad input>, THEN the system SHALL <handled result>.\n"
    "Every REQ has 2-4 acceptance criteria; AC numbers restart under each REQ "
    "(AC-2.1, AC-2.2 …). Cover the happy path AND at least one failure path.\n"
    "## Non-Functional Requirements\n"
    "| ID | Area | Requirement (measurable) |\n|---|---|---|\n"
    "| NFR-1 | Performance | The system SHALL respond in under 300 ms (p95). |\n"
    "Give 2-5 NFRs, each measurable and phrased with SHALL.\n"
    + EARS_HELP
    + "\nIDs are stable: when refining, keep existing IDs and append new ones; never renumber."
)

DESIGN_CONTRACT = (
    "\n\nSPEC TRACEABILITY CONTRACT (MANDATORY): the approved spec defines requirement "
    "IDs (REQ-n, AC-n.m, NFR-n). Design ONLY what those IDs require. End the design with:\n"
    "## Traceability\n"
    "| Requirement | Component(s) | How the design satisfies it |\n|---|---|---|\n"
    "with ONE row for EVERY AC-* and NFR-* ID in the spec (use the exact IDs). "
    "A missing ID is a gap in the design and blocks approval."
)

PLAN_CONTRACT = (
    "\n\nSPEC TRACEABILITY CONTRACT (MANDATORY): every task must trace to the spec. End with:\n"
    "## 9. Task Breakdown & Traceability\n"
    "A numbered task list `T-1 … T-n` — each task names the file(s) it touches and the "
    "spec IDs it satisfies, e.g. `T-1 (AC-1.1, AC-1.2) — routers/auth.py: …`.\n"
    "Then a table with ONE row for EVERY AC-* and NFR-* ID in the spec:\n"
    "| Requirement | Task(s) | Test(s) |\n|---|---|---|\n"
    "| AC-1.1 | T-1 | `test_ac_1_1_<behaviour>` |\n"
    "Tests are named after the criterion they prove (test_ac_1_1_…, test_nfr_2_…)."
)

BUILD_CONTRACT = (
    "\n\nSPEC TRACEABILITY CONTRACT (MANDATORY): every test proves a spec criterion. "
    "Name each test after the ID it proves (e.g. `test_ac_1_1_rejects_expired_link`, "
    "`test_nfr_1_...`) AND put the ID in a comment/docstring (`# AC-1.1`). "
    "Cover as many AC-* IDs from the spec as the slice allows — the ones the "
    "core slice implements MUST each have at least one test. Do not write code "
    "for behaviour that has no spec ID."
)

# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------
_REQ_HEAD = re.compile(r"^#{2,4}\s*(REQ-\d+)\s*[:\-—–]\s*(.+?)\s*$", re.M)
_AC_LINE = re.compile(r"^\s*[-*]?\s*\**\s*(AC-\d+\.\d+)\s*\**\s*[:\-—–]?\s*(.+?)\s*$", re.M)
_NFR_ROW = re.compile(r"^\|\s*\**(NFR-\d+)\**\s*\|\s*([^|]*)\|\s*([^|]+)\|", re.M)
_NFR_LINE = re.compile(r"^\s*[-*]\s*\**(NFR-\d+)\**\s*[:\-—–]?\s*(.+?)\s*$", re.M)
_ANY_ID = re.compile(r"\b(AC-\d+\.\d+|NFR-\d+|REQ-\d+)\b")
# test-name forms: test_ac_1_1_xxx / ac_1_1 / nfr_2
_CODE_AC = re.compile(r"\bac[_\-]?(\d+)[_\.](\d+)\b", re.I)
_CODE_NFR = re.compile(r"\bnfr[_\-]?(\d+)\b", re.I)
_EARS = re.compile(r"\bSHALL\b")
_EARS_KEYS = re.compile(r"^\s*(WHEN|WHILE|IF|WHERE|THE SYSTEM|THE \w+)\b", re.I)


def parse_spec(md: str) -> dict:
    """Parse a requirements brief into {reqs:[{id,title,criteria:[{id,text}]}], nfrs:[...]}."""
    md = md or ""
    reqs: list[dict] = []
    heads = list(_REQ_HEAD.finditer(md))
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(md)
        block = md[h.end():end]
        nxt = re.search(r"^##\s", block, re.M)          # stop at the next H2 section
        if nxt:
            block = block[:nxt.start()]
        crit = [{"id": m.group(1), "text": m.group(2).strip().strip("*").strip()}
                for m in _AC_LINE.finditer(block)]
        reqs.append({"id": h.group(1), "title": h.group(2).strip(), "criteria": crit})
    nfrs: dict[str, dict] = {}
    for m in _NFR_ROW.finditer(md):
        nfrs.setdefault(m.group(1), {"id": m.group(1), "area": m.group(2).strip(),
                                     "text": m.group(3).strip()})
    for m in _NFR_LINE.finditer(md):
        nfrs.setdefault(m.group(1), {"id": m.group(1), "area": "", "text": m.group(2).strip()})
    return {"reqs": reqs, "nfrs": sorted(nfrs.values(), key=lambda n: int(n["id"][4:]))}


def spec_ids(spec: dict) -> list[str]:
    """Traceable IDs: every AC-* and NFR-* (same rule as the kit's `sdlc.sh trace`)."""
    return [c["id"] for r in spec["reqs"] for c in r["criteria"]] + [n["id"] for n in spec["nfrs"]]


def refs_in_text(text: str) -> set[str]:
    return set(_ANY_ID.findall(text or ""))


def trace_section(text: str) -> str:
    """The body of the '## … Traceability' section (empty if absent)."""
    m = re.search(r"^##\s[^\n]*Traceability[^\n]*\n(.*?)(?=^##\s|\Z)", text or "", re.M | re.S | re.I)
    return m.group(1) if m else ""


def refs_in_code(files: list[dict]) -> dict[str, list[str]]:
    """Map spec ID -> test files that reference it (by literal ID or test_ac_1_1 naming)."""
    out: dict[str, set] = {}
    for f in files or []:
        body = f.get("content", "")
        name = f.get("path", "")
        is_test = bool(re.search(r"(^|/)(test_[^/]*|[^/]*_test\.\w+|[^/]*\.test\.\w+|[^/]*\.spec\.\w+)$", name)) \
            or "/tests/" in "/" + name
        if not is_test:
            continue
        ids = set(_ANY_ID.findall(body))
        ids |= {f"AC-{a}.{b}" for a, b in _CODE_AC.findall(body + " " + name)}
        ids |= {f"NFR-{a}" for a in _CODE_NFR.findall(body + " " + name)}
        for i in ids:
            out.setdefault(i, set()).add(name)
    return {k: sorted(v) for k, v in out.items()}


# ---------------------------------------------------------------------------
# Lint + trace
# ---------------------------------------------------------------------------
def lint_spec(spec: dict) -> list[dict]:
    issues = []
    if not spec["reqs"]:
        issues.append({"level": "block", "id": "-", "msg": "No requirements found — the brief needs a '## Requirements' section with '### REQ-n: title' blocks."})
    for r in spec["reqs"]:
        if not r["criteria"]:
            issues.append({"level": "block", "id": r["id"], "msg": "Requirement has no acceptance criteria (AC-n.m)."})
        n = r["id"][4:]
        for c in r["criteria"]:
            if not c["id"].startswith(f"AC-{n}."):
                issues.append({"level": "warn", "id": c["id"], "msg": f"Criterion numbered outside {r['id']}."})
            if not _EARS.search(c["text"]):
                issues.append({"level": "block", "id": c["id"], "msg": "Not testable — EARS criteria must contain 'SHALL'."})
            elif not _EARS_KEYS.search(c["text"]):
                issues.append({"level": "warn", "id": c["id"], "msg": "Does not start with an EARS keyword (WHEN / WHILE / IF / WHERE / The system)."})
    if not spec["nfrs"]:
        issues.append({"level": "warn", "id": "-", "msg": "No non-functional requirements (NFR-n)."})
    for nf in spec["nfrs"]:
        if not _EARS.search(nf["text"]):
            issues.append({"level": "warn", "id": nf["id"], "msg": "NFR is not phrased as a measurable SHALL statement."})
    ids = spec_ids(spec)
    dups = sorted({i for i in ids if ids.count(i) > 1})
    for d in dups:
        issues.append({"level": "block", "id": d, "msg": "Duplicate ID."})
    return issues


def _content(art) -> str:
    return (art or {}).get("content", "") if isinstance(art, dict) else ""


def trace(state: dict, pending: dict | None = None) -> dict:
    """Build the spec + traceability view for a project.

    `pending` is the not-yet-approved artifact at the current gate (so the UI and
    the gate check see the draft, not only what was approved before)."""
    pending = pending or {}
    req_md = _content(state.get("requirements")) or pending.get("requirements", "")
    spec = parse_spec(req_md)
    ids = spec_ids(spec)
    design = pending.get("architecture") or _content(state.get("architecture"))
    plan = pending.get("implementation") or _content(state.get("implementation"))
    build = pending.get("build") if pending.get("build") is not None else state.get("build")
    files = (build or {}).get("files") or []

    d_tab, p_tab = trace_section(design), trace_section(plan)
    d_refs, p_refs = refs_in_text(d_tab), refs_in_text(p_tab)
    p_all = refs_in_text(plan)
    code = refs_in_code(files)
    test = (build or {}).get("test") or {}

    rows = []
    for r in spec["reqs"]:
        for c in r["criteria"]:
            rows.append({"id": c["id"], "req": r["id"], "title": r["title"], "text": c["text"]})
    for nf in spec["nfrs"]:
        rows.append({"id": nf["id"], "req": "NFR", "title": nf["area"], "text": nf["text"]})
    for row in rows:
        i = row["id"]
        row["design"] = i in d_refs
        row["plan"] = i in p_refs or (not p_tab and i in p_all)
        row["tests"] = code.get(i, [])
        row["verified"] = bool(row["tests"]) and test.get("passed") is True

    def cov(key):
        n = sum(1 for r in rows if (r[key] if key != "tests" else r["tests"]))
        return {"covered": n, "total": len(rows), "pct": round(100 * n / len(rows)) if rows else 0}

    orphans = sorted((d_refs | p_refs | set(code)) - set(ids) - {r["id"] for r in spec["reqs"]})
    return {
        "spec": spec,
        "ids": ids,
        "rows": rows,
        "coverage": {"design": cov("design"), "plan": cov("plan"),
                     "tests": cov("tests"), "verified": cov("verified")},
        "has_design_table": bool(d_tab), "has_plan_table": bool(p_tab),
        "orphans": orphans,
        "lint": lint_spec(spec) if req_md else [],
        "tests_passed": test.get("passed"),
        "strict": STRICT,
    }


def gate_check(stage: str, state: dict, pending: dict) -> dict:
    """Decide whether 'approve' may pass the gate for `stage`.

    Returns {ok, blocking:[...], warnings:[...], fix:"refine feedback"}."""
    key = {"discovery": "requirements", "architect": "architecture",
           "implementer": "implementation", "builder": "build"}.get(stage)
    if key and not pending.get(key):
        return {"ok": False, "blocking": ["This stage has not produced its output yet "
                                          "(still generating, or generation failed — use Retry)."],
                "warnings": [], "fix": "", "coverage": trace(state)["coverage"]}
    t = trace(state, pending)
    blocking, warnings = [], []
    missing = lambda key: [r["id"] for r in t["rows"] if not r[key]]

    if stage == "discovery":
        for i in t["lint"]:
            (blocking if i["level"] == "block" else warnings).append(f"{i['id']}: {i['msg']}")
    elif stage == "architect":
        if not t["has_design_table"]:
            blocking.append("The design has no '## Traceability' table.")
        m = missing("design")
        if m:
            blocking.append("Not mapped in the design's Traceability table: " + ", ".join(m))
    elif stage == "implementer":
        if not t["has_plan_table"]:
            blocking.append("The plan has no '## 9. Task Breakdown & Traceability' table.")
        m = missing("plan")
        if m:
            blocking.append("No task traces to: " + ", ".join(m))
    elif stage == "builder":
        if t["tests_passed"] is False:
            blocking.append("Tests are failing — the build does not satisfy the spec.")
        if t["ids"] and not any(r["tests"] for r in t["rows"]):
            blocking.append("No test references a spec ID (name tests test_ac_1_1_… or add '# AC-1.1').")
        m = [r["id"] for r in t["rows"] if r["id"].startswith("AC-") and not r["tests"]]
        if m:
            warnings.append("Acceptance criteria without a test in this slice: " + ", ".join(m))
    if t["orphans"]:
        warnings.append("IDs referenced but not in the spec (scope creep?): " + ", ".join(t["orphans"]))

    fix = ""
    if blocking:
        fix = ("Fix the spec-driven gate failures: " + " ".join(blocking)
               + " Keep all existing requirement IDs unchanged.")
    if not STRICT:
        warnings, blocking = blocking + warnings, []
    return {"ok": not blocking, "blocking": blocking, "warnings": warnings, "fix": fix,
            "coverage": t["coverage"]}


def ensure_trace_table(content: str, ids: list[str], heading: str, cols: str) -> str:
    """If a model dropped the mandatory trace section, append one that marks every
    ID as UNMAPPED — so the gap is visible and the gate blocks it (never silently passes)."""
    if not ids or trace_section(content):
        return content
    n = cols.count("|") - 1
    rows = "\n".join(f"| {i} |" + " ⚠ UNMAPPED |" * (n - 1) for i in ids)
    return (content.rstrip() + f"\n\n{heading}\n> ⚠ The generator omitted this section — "
            "every requirement below is unmapped. Refine to fill it in.\n\n"
            + cols + "\n" + "|---" * n + "|\n" + rows + "\n")


def fill_trace(content: str, state: dict, heading: str, cols: str, what: str) -> str:
    """If a generator dropped the mandatory trace section or left IDs unmapped,
    run one focused LLM call that writes ONLY that section from the document +
    the spec IDs, and append/replace it. Falls back to the UNMAPPED table."""
    from . import utils  # local import: utils is heavy and spec stays importable alone
    ids = spec_ids(parse_spec(_content(state.get("requirements"))))
    if not ids:
        return content
    have = refs_in_text(trace_section(content))
    if trace_section(content) and all(i in have for i in ids):
        return content
    if utils.get_llm_client() is not None:
        try:
            chain, model = utils._chain_for(state)
            sec = utils.complete_llm([
                {"role": "system", "content":
                    f"You write the traceability section of a {what}. Output ONLY:\n{heading}\n"
                    f"{cols}\n" + "|---" * (cols.count('|') - 1) + "|\n"
                    "with exactly ONE row for EVERY ID listed (use the IDs verbatim), filled from "
                    "the document. No prose before or after."},
                {"role": "user", "content": ids_for_prompt(state) + "\n\n# Document\n" + content[-12000:]},
            ], stage="discovery", model=None, chain=chain).strip()
            if all(i in refs_in_text(sec) for i in ids):
                m = re.search(r"^##\s[^\n]*Traceability[^\n]*\n.*?(?=^##\s|\Z)", content, re.M | re.S | re.I)
                body = content[:m.start()] + content[m.end():] if m else content
                return body.rstrip() + "\n\n" + sec + "\n"
        except Exception:
            pass
    return ensure_trace_table(content, ids, heading, cols)


# ---------------------------------------------------------------------------
# Dynamic requirements: change requests + impact analysis
# ---------------------------------------------------------------------------
CHANGE_SYSTEM = (
    "You are the PRODUCT & SCRUM agent maintaining an approved SPEC. Apply the user's "
    "CHANGE REQUEST to the spec and output the COMPLETE updated spec in Markdown.\n"
    "STRICT RULES:\n"
    "1. Copy every part of the spec the change does not touch VERBATIM — same text, same IDs.\n"
    "2. A modified requirement or criterion KEEPS its ID (REQ-n / AC-n.m / NFR-n); only its text changes.\n"
    "3. New functional scope gets the NEXT free REQ number (never reuse a number); new criteria "
    "under an existing REQ get the next AC-n.m; new NFRs get the next NFR-n.\n"
    "4. Withdrawn scope: delete that REQ/AC/NFR and list it under '## Withdrawn' as "
    "'- <ID>: <reason>'. Never renumber the remaining IDs.\n"
    "5. Every acceptance criterion stays one testable EARS statement containing SHALL.\n"
    "6. Output ONLY the spec Markdown — no preamble, no commentary."
)


CHANGE_OPS_SYSTEM = (
    "You are the PRODUCT & SCRUM agent. Translate the user's CHANGE REQUEST into edit "
    "OPERATIONS on the approved spec. You do NOT rewrite the spec and you NEVER invent IDs "
    "for new items — the system numbers them. Respond ONLY with JSON:\n"
    '{"modify":[{"id":"AC-2.1|NFR-1|REQ-3","text":"<full new text>"}],'
    '"add_criteria":[{"req":"REQ-2","text":"WHEN ..., the system SHALL ..."}],'
    '"add_reqs":[{"title":"<short>","story":"As a **<user>**, I want **<x>**, so that **<y>**.",'
    '"criteria":["WHEN ..., the system SHALL ...","IF ..., THEN the system SHALL ..."]}],'
    '"add_nfrs":[{"area":"Performance","text":"The system SHALL ..."}],'
    '"withdraw":[{"id":"NFR-2","reason":"<why>"}]}\n'
    "Rules: use the EXISTING ID when the change alters an existing item (modify), withdraw "
    "items the user drops, add only genuinely new scope. A new limit or value for an existing "
    "NFR or criterion is a MODIFY of that ID — never add a new item that contradicts an existing "
    "one. Titles never contain IDs. Every criterion/NFR text is ONE "
    "testable EARS statement containing SHALL. Leave a list empty when not needed."
)


def apply_ops(md: str, ops: dict) -> str:
    """Apply change operations to the spec Markdown deterministically.

    IDs of existing items never move; new items get the next free number; withdrawn
    items are removed and listed under '## Withdrawn'."""
    md = md or ""
    withdrawn = []
    spec = parse_spec(md)

    def esc(i):
        return re.escape(i)

    for m in ops.get("modify") or []:
        i, text = str(m.get("id", "")).strip(), str(m.get("text", "")).strip()
        if not i or not text:
            continue
        if i.startswith("AC-"):
            md = re.sub(rf"(?m)^(\s*[-*]?\s*\**\s*{esc(i)}\s*\**\s*[:\-—–]?\s*).*$",
                        lambda mm: mm.group(1) + text, md, count=1)
        elif i.startswith("NFR-"):
            md = re.sub(rf"(?m)^(\|\s*\**{esc(i)}\**\s*\|\s*[^|]*\|\s*)[^|]+(\|.*)$",
                        lambda mm: mm.group(1) + text + " " + mm.group(2), md, count=1)
        elif i.startswith("REQ-"):
            md = re.sub(rf"(?m)^(#{{2,4}}\s*{esc(i)}\s*[:\-—–]\s*).*$",
                        lambda mm: mm.group(1) + text, md, count=1)

    for w in ops.get("withdraw") or []:
        i, why = str(w.get("id", "")).strip(), str(w.get("reason", "")).strip() or "withdrawn"
        before = md
        if i.startswith("AC-"):
            md = re.sub(rf"(?m)^\s*[-*]?\s*\**\s*{esc(i)}\b.*\n?", "", md, count=1)
        elif i.startswith("NFR-"):
            md = re.sub(rf"(?m)^\|\s*\**{esc(i)}\**\s*\|.*\n?", "", md, count=1)
        elif i.startswith("REQ-"):
            md = re.sub(rf"(?ms)^#{{2,4}}\s*{esc(i)}\s*[:\-—–].*?(?=^#{{2,4}}\s|\Z)", "", md, count=1)
        if md != before:
            withdrawn.append(f"- ~~{i}~~ — {why}")  # struck through: never re-parsed as live

    for a in ops.get("add_criteria") or []:
        r, text = str(a.get("req", "")).strip(), str(a.get("text", "")).strip()
        cur = parse_spec(md)
        req = next((x for x in cur["reqs"] if x["id"] == r), None)
        if not req or not text:
            continue
        n = r[4:]
        # include withdrawn IDs (this change + earlier ## Withdrawn): an ID is never reused
        used = [int(c["id"].split(".")[1]) for c in req["criteria"]] + \
               [int(x.split(".")[1]) for x in re.findall(rf"AC-{n}\.\d+", md + "\n" + "\n".join(withdrawn))]
        new_id = f"AC-{n}.{max(used or [0]) + 1}"
        line = f"- **{new_id}** {text}"
        last = None
        head = re.search(rf"(?m)^#{{2,4}}\s*{esc(r)}\s*[:\-—–].*$", md)
        for mm in re.finditer(rf"(?m)^\s*[-*]?\s*\**\s*AC-{n}\.\d+\b.*$", md):
            last = mm
        pos = last.end() if last else (head.end() if head else len(md))
        md = md[:pos] + "\n" + line + md[pos:]

    all_req = [int(x) for x in re.findall(r"REQ-(\d+)", md + "\n" + "\n".join(withdrawn))]
    for a in ops.get("add_reqs") or []:
        n = max(all_req or [0]) + 1
        all_req.append(n)
        crit = [str(c).strip() for c in (a.get("criteria") or []) if str(c).strip()]
        title = re.sub(r"^\s*REQ-\d+\s*[:\-—–]\s*", "", str(a.get("title") or "New requirement")).strip()
        block = (f"### REQ-{n}: {title}\n"
                 f"{str(a.get('story') or '').strip()}\n"
                 + "".join(f"- **AC-{n}.{k}** {c}\n" for k, c in enumerate(crit, 1)) + "\n")
        m = re.search(r"(?m)^##\s+Non-Functional", md)
        md = md[:m.start()] + block + md[m.start():] if m else md.rstrip() + "\n\n" + block

    all_nfr = [int(x) for x in re.findall(r"NFR-(\d+)", md + "\n" + "\n".join(withdrawn))]
    for a in ops.get("add_nfrs") or []:
        n = max(all_nfr or [0]) + 1
        all_nfr.append(n)
        row = f"| NFR-{n} | {str(a.get('area') or '').strip()} | {str(a.get('text') or '').strip()} |"
        rows = list(re.finditer(r"(?m)^\|\s*\**NFR-\d+.*$", md))
        if rows:
            md = md[:rows[-1].end()] + "\n" + row + md[rows[-1].end():]
        else:
            md = (md.rstrip() + "\n\n## Non-Functional Requirements\n| ID | Area | Requirement (measurable) |\n"
                  "|---|---|---|\n" + row + "\n")

    if withdrawn:
        if re.search(r"(?m)^##\s+Withdrawn", md):
            md = re.sub(r"(?m)^(##\s+Withdrawn[^\n]*\n)", lambda mm: mm.group(1) + "\n".join(withdrawn) + "\n", md, count=1)
        else:
            md = md.rstrip() + "\n\n## Withdrawn\n" + "\n".join(withdrawn) + "\n"
    return md


def _id_texts(spec: dict) -> dict[str, str]:
    out = {}
    for r in spec["reqs"]:
        out[r["id"]] = r["title"]
        for c in r["criteria"]:
            out[c["id"]] = c["text"]
    for n in spec["nfrs"]:
        out[n["id"]] = n["text"]
    return out


def _norm(t: str) -> str:
    return re.sub(r"[\s*`_]+", " ", t or "").strip().lower()


def impact(old_md: str, new_md: str, state: dict) -> dict:
    """Diff two spec versions by ID and find which downstream artifacts go stale."""
    old, new = _id_texts(parse_spec(old_md)), _id_texts(parse_spec(new_md))
    added = sorted(set(new) - set(old), key=_idkey)
    removed = sorted(set(old) - set(new), key=_idkey)
    changed = sorted((i for i in set(old) & set(new) if _norm(old[i]) != _norm(new[i])), key=_idkey)
    t = trace(state)
    row = {r["id"]: r for r in t["rows"]}
    touched = changed + removed
    # a changed REQ title touches all its ACs' downstream artifacts too
    for i in list(touched):
        if i.startswith("REQ-"):
            touched += [r for r in row if r.startswith(f"AC-{i[4:]}.")]
    touched = sorted(set(touched), key=_idkey)
    stale = {
        "design": [i for i in touched if row.get(i, {}).get("design")],
        "plan": [i for i in touched if row.get(i, {}).get("plan")],
        "tests": [i for i in touched if row.get(i, {}).get("tests")],
    }
    return {
        "added": [{"id": i, "new": new[i]} for i in added],
        "changed": [{"id": i, "old": old[i], "new": new[i]} for i in changed],
        "removed": [{"id": i, "old": old[i]} for i in removed],
        "stale": stale,
        "lint": lint_spec(parse_spec(new_md)),
        "no_op": not (added or changed or removed),
    }


def _idkey(i: str):
    nums = [int(x) for x in re.findall(r"\d+", i)]
    return ({"REQ": 0, "AC": 1, "NFR": 2}.get(i.split("-")[0], 3), nums)


def change_feedback(change: str, imp: dict, version: int) -> str:
    """Refine note handed to each downstream stage so it REVISES, not restarts."""
    def ids(k):
        return ", ".join(x["id"] for x in imp[k]) or "none"
    return (f"[SPEC CHANGE v{version}] {change.strip()} — Added: {ids('added')}. "
            f"Changed: {ids('changed')}. Withdrawn: {ids('removed')}. Revise the previous "
            "version: update ONLY what these IDs affect, keep everything else, remove anything "
            "that only served withdrawn IDs, and keep the Traceability section complete for the "
            "current spec IDs.")


def stub_change(old_md: str, change: str) -> str:
    """Offline (no LLM) change: add the request as a new REQ with one EARS criterion."""
    spec = parse_spec(old_md)
    n = max([int(r["id"][4:]) for r in spec["reqs"]] or [0]) + 1
    block = (f"### REQ-{n}: {change.strip()[:60]}\n"
             f"As a **user**, I want **{change.strip()}**, so that **the product meets the new need**.\n"
             f"- **AC-{n}.1** WHEN the user performs this action, the system SHALL {change.strip().rstrip('.')}.\n\n")
    m = re.search(r"^##\s+Non-Functional", old_md, re.M)
    return old_md[:m.start()] + block + old_md[m.start():] if m else old_md.rstrip() + "\n\n" + block


def ids_for_prompt(state: dict) -> str:
    """A compact list of spec IDs to inject into downstream prompts."""
    spec = parse_spec(_content(state.get("requirements")))
    lines = []
    for r in spec["reqs"]:
        lines.append(f"{r['id']}: {r['title']}")
        lines += [f"  {c['id']}: {c['text']}" for c in r["criteria"]]
    lines += [f"{n['id']}: {n['text']}" for n in spec["nfrs"]]
    if not lines:
        return ""
    return ("## Spec IDs (source of truth — every one must be traced)\n" + "\n".join(lines))


# ---------------------------------------------------------------------------
# Export as kit artifacts (docs/sdlc/<slug>/)
# ---------------------------------------------------------------------------
_PHASE = {"discovery": "requirements", "architect": "design",
          "implementer": "implement", "builder": "test"}


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "feature").lower()).strip("-")
    return "-".join(s.split("-")[:6]) or "feature"


def _matrix_md(t: dict) -> str:
    out = ["| Requirement | Design | Task(s) | Test(s) | Verified |", "|---|---|---|---|---|"]
    for r in t["rows"]:
        out.append(f"| {r['id']} | {'✓' if r['design'] else '✗'} | {'✓' if r['plan'] else '✗'} | "
                   f"{', '.join('`'+x+'`' for x in r['tests']) or '✗'} | {'✓' if r['verified'] else '—'} |")
    return "\n".join(out)


def export_files(state: dict, stage: str, done: bool) -> tuple[str, dict[str, str]]:
    """Return (slug, {relative path: text}) for the kit layout."""
    t = trace(state)
    slug = slugify(state.get("idea", ""))
    base = f"docs/sdlc/{slug}"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    files: dict[str, str] = {}
    req = _content(state.get("requirements"))
    if req:
        files[f"{base}/01-requirements.md"] = (
            f"# Specification: {state.get('idea', '')[:80]}\n\n**Slug:** `{slug}`  "
            f"**Status:** Approved  **Date:** {now}  **Source:** Project Architect "
            f"(project `{state.get('thread_id', '')}`)\n\n" + req)
    arch, impl = _content(state.get("architecture")), _content(state.get("implementation"))
    if arch or impl:
        files[f"{base}/02-design.md"] = (
            f"# Design: {slug}\n\n" + (arch + "\n\n" if arch else "")
            + ("# Implementation Plan\n\n" + impl + "\n\n" if impl else "")
            + "## 8. Traceability (spec → design → tasks → tests)\n" + _matrix_md(t) + "\n")
    b = state.get("build") or {}
    if b.get("content"):
        tr = b.get("test") or {}
        files[f"{base}/03-test-report.md"] = (
            f"# Test report: {slug}\n\n- Command: `{tr.get('command', '')}`\n"
            f"- Result: {'PASS' if tr.get('passed') else ('FAIL' if tr.get('passed') is False else 'not run')}\n"
            f"- Verified criteria: {t['coverage']['verified']['covered']}/{t['coverage']['verified']['total']}\n\n"
            "## Coverage by criterion\n" + _matrix_md(t) + "\n\n## Output\n```\n"
            + (tr.get("output") or "")[-4000:] + "\n```\n")
        for f in b.get("files") or []:
            files[f"src/{f['path']}"] = f.get("content", "")
    phase = "review" if done else _PHASE.get(stage, "requirements")
    files[f"{base}/.phase"] = phase
    files[f"{base}/trace.json"] = json.dumps({k: t[k] for k in ("ids", "rows", "coverage", "orphans")}, indent=2)
    files["docs/sdlc/current.json"] = json.dumps(
        {"feature": slug, "phase": phase,
         "updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}, indent=2)
    return slug, files


def export_zip(state: dict, stage: str, done: bool) -> tuple[str, bytes]:
    slug, files = export_files(state, stage, done)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path, text in files.items():
            z.writestr(path, text)
    return slug, buf.getvalue()


def write_to_workspace(thread_id: str, state: dict, stage: str, done: bool) -> str:
    """Mirror the kit artifacts into workspaces/<thread>/ (next to the built code)."""
    slug, files = export_files(state, stage, done)
    root = WORKSPACES / thread_id
    for path, text in files.items():
        if path.startswith("src/"):
            continue  # the builder already wrote the code at the workspace root
        p = root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return str(root / "docs" / "sdlc" / slug)

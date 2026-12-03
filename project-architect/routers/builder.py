"""Builder stage: turns the approved implementation blueprint into ACTUAL,
runnable code in the project's OWN chosen tech stack and PROVES it works by
running the tests — fully dynamic, not locked to any one language.

The agent decides the language/framework from the chosen tech stack, emits the
files plus the exact test command, and we run that command in an isolated
per-project workspace with a hard timeout. This is the step that makes Project
Architect "do it and prove it works" instead of only advising.

Safety: isolated workspace, path-traversal guards, an allow-list of test/install
executables, dependency installs OFF by default (BUILDER_ALLOW_INSTALL), and a
subprocess timeout. `BUILDER_RUN_TESTS=0` disables execution entirely.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from . import utils
from . import spec as specmod
from . import deep_agent

log = logging.getLogger("project_architect.builder")

WORKSPACES = Path(__file__).parent.parent / "workspaces"
RUN_TESTS = os.getenv("BUILDER_RUN_TESTS", "1") not in ("0", "false", "False")
ALLOW_INSTALL = os.getenv("BUILDER_ALLOW_INSTALL", "0") not in ("0", "false", "False")
TEST_TIMEOUT = int(os.getenv("BUILDER_TEST_TIMEOUT", "90"))
INSTALL_TIMEOUT = int(os.getenv("BUILDER_INSTALL_TIMEOUT", "180"))
MAX_FILES = int(os.getenv("BUILDER_MAX_FILES", "14"))

# First token of a test/install command must be one of these (mapped if needed).
_SAFE_EXECUTABLES = {
    "python", "python3", "py", "pytest", "unittest",
    "node", "npm", "npx", "pnpm", "yarn", "bun", "deno",
    "go", "cargo", "dotnet", "ruby", "rake", "php", "mvn", "gradle",
}

# ---------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------
_SYSTEM_PROMPT = (
    "You are the BUILDER stage of Project Architect. Take the approved system "
    "design and implementation blueprint and produce a SMALL but FULLY RUNNABLE "
    "slice of the system in the PROJECT'S OWN CHOSEN TECH STACK (see the Tech "
    "Stack in the context — e.g. Python/FastAPI, Node/Express, Go, etc.). Write "
    "REAL working code that executes and is proven by automated tests.\n\n"
    "RULES:\n"
    "1. Use the chosen stack's language and its STANDARD/BUILT-IN test tooling, and "
    "PREFER ZERO external dependencies so the tests run with no network/install "
    "(e.g. Python -> `unittest`; Node 18+ -> built-in `node --test`; Go -> "
    "`go test`). Only add dependencies if truly essential.\n"
    "2. Implement the 1-3 most important core features/algorithms from the "
    "blueprint as clean, real, working code — not pseudocode.\n"
    "3. Include thorough tests that PROVE the core logic works (happy path + edge "
    "cases). The tests MUST pass.\n"
    f"4. Keep it small: at most {MAX_FILES} files.\n\n"
    "OUTPUT FORMAT — output ONLY a META block, then file blocks, then ONE N8N "
    "block, no prose, no extra Markdown fences:\n"
    "=== META ===\n"
    '{"language": "<python|node|go|...>", "test_command": "<exact command to run '
    'the tests from the project root>", "install_command": "<deps install command '
    'or empty string>"}\n'
    "=== END ===\n"
    "=== FILE: relative/path.ext ===\n"
    "<full file content>\n"
    "=== END ===\n"
    "(repeat FILE blocks for every file)\n"
    "=== N8N ===\n"
    "```mermaid\n"
    "flowchart TD\n"
    '    Trigger["Webhook / Schedule Trigger"] --> Step1["..."]\n'
    "```\n"
    "=== END ===\n\n"
    "The N8N block is an n8n-style automation workflow for this system as a VALID "
    "Mermaid flowchart: real n8n-style nodes (triggers, HTTP requests, function/code "
    "nodes, IF/switch, database, notifications), edges labelled with the data or "
    "condition. MERMAID RULES: alphanumeric node IDs, wrap labels in double quotes, "
    "use `A -->|label| B` for labelled edges, no `<`/`>` inside labels."
) + specmod.BUILD_CONTRACT

_META_RE = re.compile(r"===\s*META\s*===\s*(?P<json>\{.*?\})\s*===\s*END\s*===", re.DOTALL)
_N8N_RE = re.compile(r"===\s*N8N\s*===\s*(?P<body>.*?)\s*===\s*END\s*===", re.DOTALL)
_FILE_RE = re.compile(r"===\s*FILE:\s*(?P<path>.+?)\s*===\n(?P<body>.*?)\n===\s*END\s*===",
                      re.DOTALL)


# ---------------------------------------------------------------------------
# Context
# ---------------------------------------------------------------------------
def _build_context_prompt(state: dict, feedback: list) -> str:
    chain, model = utils._chain_for(state)
    provider = chain[0] if chain else "groq"
    stage_model = utils.model_for(provider, "builder") or model or ""
    budget = utils.context_budget_for(stage_model)

    parts = []
    idea = state.get("idea", "")
    if idea:
        parts.append(f"# Project Idea\n{idea}")

    impl = state.get("implementation")
    if impl and impl.get("content"):
        spec = utils.compress_context(impl["content"], budget, chain, model,
                                      "Implementation blueprint")
        parts.append("# Implementation Blueprint (condensed)\n" + spec)

    arch = state.get("architecture")
    if arch and arch.get("content"):
        design = utils.compress_context(arch["content"], budget // 2, chain, model,
                                        "System design")
        parts.append("# System Design (condensed)\n" + design)

    req = state.get("requirements")
    if req and req.get("content"):
        bg = utils.compress_context(req["content"], budget // 2, chain, model,
                                    "Requirements & tech stack")
        parts.append("# Requirements & Tech Stack (condensed)\n" + bg)

    ids = specmod.ids_for_prompt(state)
    if ids:
        parts.append(ids)  # verbatim — tests are named after these IDs

    if feedback:
        rounds = "\n".join(f"{i}. {f}" for i, f in enumerate(feedback, 1) if f)
        prev = utils.compress_context(state.get("build", {}).get("content", ""),
                                      budget // 2, chain, model, "Previous build")
        parts.append("# Previous Build Attempt (condensed)\n" + prev)
        parts.append("# Reviewer Feedback — fix EVERY point in the new build\n" + rounds)

    deep = deep_agent.research_block(state, "builder")
    if deep:
        parts.append(deep)

    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------
def _parse_meta(raw: str) -> dict:
    m = _META_RE.search(raw or "")
    if not m:
        return {}
    try:
        meta = json.loads(m.group("json"))
        return meta if isinstance(meta, dict) else {}
    except Exception:
        return {}


def _parse_files(raw: str) -> list[dict]:
    files = []
    for m in _FILE_RE.finditer(raw or ""):
        path = m.group("path").strip().replace("\\", "/").lstrip("/")
        body = m.group("body")
        if "\n" in path:  # malformed marker: path line swallowed the body
            path, _, extra = path.partition("\n")
            body = extra + "\n" + body
        path = path.strip().strip("`*\"' ")
        if len(path) > 200 or re.search(r'[<>:"|?*\s]', path):
            continue
        body = re.sub(r"^```[a-zA-Z0-9]*\n", "", body)
        body = re.sub(r"\n```$", "", body)
        if not path or ".." in path:
            continue
        files.append({"path": path, "content": body})
    return files[:MAX_FILES]


def _parse_n8n(raw: str) -> str:
    """Extract the n8n-style Mermaid workflow block (display-only). Returns the
    mermaid fenced block, or '' if none was produced."""
    m = _N8N_RE.search(raw or "")
    if not m:
        return ""
    body = m.group("body").strip()
    if not body:
        return ""
    if "```mermaid" not in body:
        body = "```mermaid\n" + body.strip("`").strip() + "\n```"
    return body


def _auto_test_command(files: list[dict]) -> str:
    names = [f["path"] for f in files]
    has = lambda pred: any(pred(n) for n in names)
    if has(lambda n: n.rsplit("/", 1)[-1].startswith("test_") and n.endswith(".py")):
        return "python -m unittest discover -v"
    if has(lambda n: n.endswith((".test.js", ".test.mjs", ".test.ts"))):
        return "node --test"
    if has(lambda n: n.endswith("_test.go")):
        return "go test ./..."
    if has(lambda n: n.endswith(".py")):
        return "python -m unittest discover -v"
    return ""


# ---------------------------------------------------------------------------
# Workspace + dynamic test run
# ---------------------------------------------------------------------------
def _normalize_cmd(cmd: str) -> list[str] | None:
    """Split a command and validate its executable against the allow-list.
    Maps 'python'/'py' to the current interpreter. Returns None if not allowed."""
    try:
        parts = shlex.split(cmd, posix=(os.name != "nt"))
    except Exception:
        return None
    if not parts:
        return None
    exe = parts[0].lower()
    if exe not in _SAFE_EXECUTABLES:
        return None
    if exe in ("python", "python3", "py"):
        parts[0] = sys.executable
    return parts


def _run(ws: Path, cmd: str, timeout: int) -> tuple[int | None, str]:
    norm = _normalize_cmd(cmd)
    if norm is None:
        return None, f"command not allowed: {cmd!r}"
    try:
        proc = subprocess.run(norm, cwd=str(ws), capture_output=True, text=True,
                              timeout=timeout)
        return proc.returncode, ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    except subprocess.TimeoutExpired:
        return None, f"timed out after {timeout}s"
    except FileNotFoundError:
        return None, f"runtime not installed for: {cmd!r}"
    except Exception as e:  # pragma: no cover
        return None, f"could not run {cmd!r}: {e}"


def _write_and_test(thread_id: str, files: list[dict], meta: dict) -> dict:
    ws = WORKSPACES / thread_id
    if ws.exists():
        shutil.rmtree(ws, ignore_errors=True)
    ws.mkdir(parents=True, exist_ok=True)
    for f in files:
        p = (ws / f["path"]).resolve()
        if ws.resolve() not in p.parents and p != ws.resolve():
            continue  # path-traversal guard
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f["content"], encoding="utf-8")

    result = {"ran": False, "passed": None, "output": "", "command": "",
              "language": meta.get("language", ""), "install": ""}
    if not RUN_TESTS:
        return result

    test_cmd = (meta.get("test_command") or "").strip() or _auto_test_command(files)
    result["command"] = test_cmd
    if not test_cmd:
        result["output"] = "No test command could be determined for this stack."
        return result

    # Optional dependency install (off by default for safety/speed).
    install_cmd = (meta.get("install_command") or "").strip()
    if ALLOW_INSTALL and install_cmd:
        result["install"] = install_cmd
        code, out = _run(ws, install_cmd, INSTALL_TIMEOUT)
        if code not in (0, None):
            result.update(ran=True, passed=False,
                          output=f"$ {install_cmd}\n{out}")
            return result

    code, out = _run(ws, test_cmd, TEST_TIMEOUT)
    if code is None and out.startswith(("command not allowed", "runtime not installed",
                                        "could not run")):
        result.update(ran=False, output=out)
    else:
        result.update(ran=True, passed=(code == 0), output=out[-6000:])
    return result


# ---------------------------------------------------------------------------
# Render
# ---------------------------------------------------------------------------
def _render_markdown(files: list[dict], test: dict, n8n_flow: str = "") -> str:
    lang = test.get("language") or "code"
    lines = ["# Build & Proof\n",
             f"A runnable slice of the system in the chosen stack (**{lang}**), "
             "generated from the approved blueprint."]
    if test.get("ran"):
        badge = "✅ **All tests passed**" if test.get("passed") else "❌ **Tests failed**"
        lines.append(f"\n## Test Result — {badge}\n")
        if test.get("install"):
            lines.append(f"_Install: `{test['install']}`_  ")
        lines.append("```\n" + (test.get("output") or "").strip()[:4000] + "\n```")
        lines.append(f"\n_Command: `{test.get('command')}` · timeout {TEST_TIMEOUT}s · "
                     "run in an isolated workspace._")
    elif RUN_TESTS:
        lines.append("\n## Test Result — ⚠ not run\n```\n"
                     + (test.get("output") or "no test command found").strip()[:2000] + "\n```")
        if test.get("command"):
            lines.append(f"_Would run: `{test['command']}`. Enable installs with "
                         "`BUILDER_ALLOW_INSTALL=1` if it needs dependencies._")
    else:
        lines.append("\n## Test Result — skipped (BUILDER_RUN_TESTS=0)")

    if n8n_flow:
        lines.append("\n## Automation Flow (n8n)\n")
        lines.append("How this system would be wired as an n8n workflow (diagram only):\n")
        lines.append(n8n_flow)

    lines.append("\n## Generated Files\n")
    _lang = {"py": "python", "js": "javascript", "ts": "typescript", "go": "go",
             "rb": "ruby", "rs": "rust", "java": "java", "php": "php"}
    for f in files:
        ext = f["path"].rsplit(".", 1)[-1] if "." in f["path"] else ""
        lines.append(f"### `{f['path']}`\n")
        lines.append(f"```{_lang.get(ext, '')}\n{f['content'].strip()}\n```\n")
    return "\n".join(lines)


def _stub_content() -> str:
    return ("# Build & Proof\n\n_(offline stub — set GROQ_API_KEY to generate and run real "
            "code.)_\n\n## Test Result — ⚠ not run")


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------
def generate_builder(state: dict):
    feedback = state.get("refine_history", {}).get("builder", [])
    context_prompt = _build_context_prompt(state, feedback)
    thread_id = state.get("thread_id", "unknown")

    if utils.get_llm_client() is None:
        return {"content": _stub_content(), "files": [], "test": {}}, "stub"

    chain, model = utils._chain_for(state)
    utils.emit_progress(thread_id, "builder", "Engineer", "Writing runnable code + tests")
    try:
        raw = utils._complete_generation(_SYSTEM_PROMPT, context_prompt, "builder", chain, model)
    except Exception as e:
        log.warning("builder generation failed (%s); using stub", e)
        return {"content": _stub_content(), "files": [], "test": {}}, "stub"

    meta = _parse_meta(raw)
    files = _parse_files(raw)
    if not files:
        log.warning("builder produced no parseable files")
        return {"content": "# Build & Proof\n\nThe builder did not return any files. "
                "Try refining.", "files": [], "test": {}}, "single_llm"

    lang = meta.get("language") or "code"
    utils.emit_progress(thread_id, "builder", "system",
                        f"Writing {len(files)} {lang} files to workspace")
    test = _write_and_test(thread_id, files, meta)

    if test.get("ran"):
        utils.emit_progress(thread_id, "builder", "system",
                            "Tests passed ✅" if test.get("passed") else "Tests failed ❌")

    # n8n automation flow — display-only diagram in the build markdown.
    n8n_flow = _parse_n8n(raw)
    if n8n_flow:
        try:
            n8n_flow = utils._fix_mermaid(n8n_flow, chain, model, stage="builder")
        except Exception as e:
            log.warning("n8n mermaid fix failed (%s); using raw block", e)

    content = _render_markdown(files, test, n8n_flow)
    return {"content": content, "files": files, "test": test, "n8n": n8n_flow}, "single_llm"


# ---------------------------------------------------------------------------
# LangGraph node
# ---------------------------------------------------------------------------
def builder_node(state: dict):
    utils.clear_progress(state.get("thread_id", "unknown"))
    thread_id = state.get("thread_id", "unknown")
    utils.emit_progress(thread_id, "builder", "system", "Starting build stage")

    prev = state.get("build")
    version = (prev["version"] + 1) if prev else 1

    ctx, _ = deep_agent.prepare("builder", state)
    artifact, method = generate_builder(ctx)
    quality = dict(ctx.get("quality") or {})
    if method != "stub" and artifact.get("files"):
        def _regen(fb):  # code review → rebuild with the issues (tests re-run)
            rh = {**(ctx.get("refine_history") or {})}
            rh["builder"] = list(rh.get("builder", [])) + [fb]
            return generate_builder({**ctx, "refine_history": rh, "build": artifact})[0]
        artifact, quality["builder"] = deep_agent.improve("builder", ctx, artifact, regenerate=_regen)
    artifact["version"] = version

    feedback = state.get("refine_history", {}).get("builder", [])
    utils.log_generation(thread_id, "builder", version, method,
                         artifact.get("content", ""), feedback)
    try:
        specmod.write_to_workspace(thread_id, {**state, "build": artifact}, "builder", False)
    except Exception as e:  # export is best-effort; never fail the build on it
        log.warning("spec export failed for %s: %s", thread_id, e)
    utils.emit_progress(thread_id, "builder", "system", "Build stage complete")
    return {"build": artifact, "research": ctx.get("research", {}), "quality": quality, "current_stage": "builder"}

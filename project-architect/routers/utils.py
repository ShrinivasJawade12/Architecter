"""Shared utilities used by every stage and router. The engine room of the app.

Grouped by concern (in file order):
  • Database & auth   — SQLite tables (users, tokens, projects, generation_log),
                        password hashing, bearer tokens, project ownership.
  • Progress store    — in-memory per-project event buffer for the live SSE feed.
  • Web research      — Playwright-driven web search used during Discovery.
  • LLM routing       — provider/model selection, per-model TPM throttling, daily-
                        limit cooldown, and cross-model/key FAILOVER in complete_llm.
  • Context tools     — compress_context() (map-reduce summariser) and the small
                        generation helpers (_complete/_reflect/_think/_fix_mermaid).
  • Logging helpers   — log_generation()/get_generation_logs() for auditability.

Naming convention: a leading underscore (e.g. `_throttle`) marks an internal
helper; names without it are meant to be called from the routers.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
import urllib.parse
from datetime import datetime, timezone
from typing import Optional

import httpx
from dotenv import load_dotenv

load_dotenv()
log = logging.getLogger("project_architect.utils")

# --- Database & Authentication -----------------------------------------------
# All SQLite databases live under data/ (override the path with AUTH_DB).
_AUTH_DB = os.getenv("AUTH_DB", os.path.join("data", "auth.sqlite"))
os.makedirs(os.path.dirname(_AUTH_DB) or ".", exist_ok=True)
_auth_lock = threading.Lock()
_auth_db = sqlite3.connect(_AUTH_DB, check_same_thread=False)
_auth_db.executescript(
    """
    CREATE TABLE IF NOT EXISTS users(
        id INTEGER PRIMARY KEY, username TEXT UNIQUE, pwhash TEXT, created_at TEXT);
    CREATE TABLE IF NOT EXISTS tokens(
        token TEXT PRIMARY KEY, user_id INTEGER, created_at TEXT);
    CREATE TABLE IF NOT EXISTS projects(
        thread_id TEXT PRIMARY KEY, user_id INTEGER, idea TEXT,
        status TEXT, created_at TEXT, updated_at TEXT);
    CREATE TABLE IF NOT EXISTS generation_log(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        thread_id TEXT NOT NULL,
        stage TEXT NOT NULL,
        version INTEGER,
        method TEXT,
        feedback TEXT,
        output TEXT,
        char_count INTEGER,
        ts TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS idx_genlog_thread ON generation_log(thread_id);
    """
)
_auth_db.commit()


def _now() -> str:
    """Current UTC timestamp as an ISO-8601 string (used everywhere for `ts`)."""
    return datetime.now(timezone.utc).isoformat()


def _hash(pw: str, salt: bytes) -> str:
    """PBKDF2-SHA256 password hash (100k iterations) as a hex string."""
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 100_000).hex()


def _issue_token(uid: int) -> str:
    """Mint and store a new random bearer token for a user id."""
    t = secrets.token_hex(24)
    with _auth_lock:
        _auth_db.execute("INSERT INTO tokens(token, user_id, created_at) VALUES(?,?,?)",
                         (t, uid, _now()))
        _auth_db.commit()
    return t


def register_user(username: str, password: str):
    """Create a user (salted PBKDF2 hash) and return (token, username).
    Raises ValueError if input is invalid or the username is taken."""
    username = (username or "").strip().lower()
    if not username or not password:
        raise ValueError("username and password are required")
    if len(password) < 4:
        raise ValueError("password too short (min 4 chars)")
    salt = secrets.token_bytes(16)
    pwhash = salt.hex() + ":" + _hash(password, salt)
    with _auth_lock:
        try:
            cur = _auth_db.execute(
                "INSERT INTO users(username, pwhash, created_at) VALUES(?,?,?)",
                (username, pwhash, _now()))
            _auth_db.commit()
        except sqlite3.IntegrityError:
            raise ValueError("username already taken")
        uid = cur.lastrowid
    return _issue_token(uid), username


def login_user(username: str, password: str):
    """Verify credentials and return (token, username). Raises ValueError if the
    username is unknown or the password doesn't match (same message for both, to
    avoid leaking which usernames exist)."""
    username = (username or "").strip().lower()
    row = _auth_db.execute("SELECT id, pwhash FROM users WHERE username=?", (username,)).fetchone()
    if not row:
        raise ValueError("invalid username or password")
    uid, pwhash = row
    salt_hex, h = pwhash.split(":", 1)
    if not hmac.compare_digest(h, _hash(password, bytes.fromhex(salt_hex))):
        raise ValueError("invalid username or password")
    return _issue_token(uid), username


def user_for_token(token: str | None):
    """Resolve a bearer token to {id, username}, or None if invalid/expired."""
    if not token:
        return None
    row = _auth_db.execute(
        "SELECT u.id, u.username FROM tokens t JOIN users u ON u.id=t.user_id WHERE t.token=?",
        (token,)).fetchone()
    return {"id": row[0], "username": row[1]} if row else None


def logout_user(token: str | None):
    """Delete a token so it can no longer authenticate."""
    if token:
        with _auth_lock:
            _auth_db.execute("DELETE FROM tokens WHERE token=?", (token,))
            _auth_db.commit()


def add_project(uid: int, thread_id: str, idea: str, status: str = "awaiting_approval"):
    """Record a new project row owned by `uid` (idea truncated to 200 chars)."""
    with _auth_lock:
        _auth_db.execute(
            "INSERT OR REPLACE INTO projects(thread_id, user_id, idea, status, created_at, updated_at) "
            "VALUES(?,?,?,?,?,?)",
            (thread_id, uid, (idea or "")[:200], status, _now(), _now()))
        _auth_db.commit()


def touch_project(thread_id: str, status: str):
    """Update a project's status and bump its updated_at timestamp."""
    with _auth_lock:
        _auth_db.execute("UPDATE projects SET status=?, updated_at=? WHERE thread_id=?",
                         (status, _now(), thread_id))
        _auth_db.commit()


def list_projects(uid: int):
    """Return a user's projects (newest first) as dicts for the history sidebar."""
    rows = _auth_db.execute(
        "SELECT thread_id, idea, status, updated_at FROM projects WHERE user_id=? "
        "ORDER BY updated_at DESC", (uid,)).fetchall()
    return [{"thread_id": r[0], "idea": r[1], "status": r[2], "updated_at": r[3]} for r in rows]


def owns_project(uid: int, thread_id: str) -> bool:
    """True if `uid` owns `thread_id` — the access check on every project route."""
    return bool(_auth_db.execute(
        "SELECT 1 FROM projects WHERE thread_id=? AND user_id=?", (thread_id, uid)).fetchone())


def delete_project(uid: int, thread_id: str):
    """Delete a project the user owns (no-op if they don't own it)."""
    with _auth_lock:
        _auth_db.execute("DELETE FROM projects WHERE thread_id=? AND user_id=?", (thread_id, uid))
        _auth_db.commit()


def log_generation(thread_id: str, stage: str, version: int,
                   method: str, output: str, feedback: list | None = None) -> None:
    """Persist every LLM/CrewAI output so sessions can be reviewed later."""
    fb_text = "; ".join(f for f in (feedback or []) if f) or None
    with _auth_lock:
        try:
            _auth_db.execute(
                "INSERT INTO generation_log(thread_id, stage, version, method, feedback, output, char_count, ts) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (thread_id, stage, version, method, fb_text, output, len(output or ""), _now()))
            _auth_db.commit()
        except Exception as e:
            log.warning("log_generation failed: %s", e)


def get_generation_logs(thread_id: str) -> list[dict]:
    """Return every saved AI output for a project, oldest first (for the /logs API)."""
    rows = _auth_db.execute(
        "SELECT id, stage, version, method, feedback, char_count, ts, output "
        "FROM generation_log WHERE thread_id=? ORDER BY id ASC",
        (thread_id,)).fetchall()
    return [
        {
            "id": r[0], "stage": r[1], "version": r[2], "method": r[3],
            "feedback": r[4], "char_count": r[5], "ts": r[6], "output": r[7],
        }
        for r in rows
    ]


# --- SSE Progress Store -------------------------------------------------------
# Each event carries a monotonic per-thread "seq". Readers (the SSE endpoint)
# track a cursor and ask for events with seq >= cursor, so trimming the bucket
# with pop(0) can never shift the meaning of a cursor (fixes index drift).
_progress_store: dict[str, list[dict]] = {}
_progress_seq: dict[str, int] = {}  # next seq to assign, per thread — never reset
_progress_lock = threading.Lock()
_PROGRESS_MAX_EVENTS = 200  # cap per thread to avoid unbounded memory


def emit_progress(thread_id: str, stage: str, agent: str, message: str) -> None:
    """Push a progress event that the SSE endpoint can stream to the client."""
    with _progress_lock:
        seq = _progress_seq.get(thread_id, 0)
        event = {"seq": seq, "stage": stage, "agent": agent,
                 "message": message, "ts": _now()}
        _progress_seq[thread_id] = seq + 1
        bucket = _progress_store.setdefault(thread_id, [])
        bucket.append(event)
        if len(bucket) > _PROGRESS_MAX_EVENTS:
            bucket.pop(0)


def get_progress(thread_id: str, since: int = 0) -> list[dict]:
    """Return events whose seq >= `since`, oldest first."""
    with _progress_lock:
        return [e for e in (_progress_store.get(thread_id) or []) if e["seq"] >= since]


def progress_head(thread_id: str) -> int:
    """Current next-seq for a thread. A reader that starts here ('tail mode')
    sees only events emitted AFTER it connected, so a freshly-opened stream never
    replays a prior run's buffered events (e.g. on refine)."""
    with _progress_lock:
        return _progress_seq.get(thread_id, 0)


def clear_progress(thread_id: str) -> None:
    """Drop buffered events for a thread but KEEP the running seq counter, so a
    new stage's events get fresh seq numbers that an already-connected reader
    won't mistake for ones it has already seen."""
    with _progress_lock:
        _progress_store[thread_id] = []


# --- Playwright Web Research -------------------------------------------------
_RESEARCH_CACHE: dict[str, list[dict]] = {}
_CACHE_LOCK = threading.Lock()
_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
_BLOCK = {"image", "media", "font", "stylesheet"}

_ENGINES = [
    {"name": "bing",
     "url": "https://www.bing.com/search?q={q}",
     "item": "li.b_algo", "title": "h2", "link": "h2 a", "snip": ".b_caption p"},
    {"name": "mojeek",
     "url": "https://www.mojeek.com/search?q={q}",
     "item": "ul.results-standard li", "title": "a.title", "link": "a.title", "snip": "p.s"},
]


def research_enabled() -> bool:
    """Whether live web research (Playwright) is turned on via WEB_RESEARCH."""
    return os.getenv("WEB_RESEARCH", "1") not in ("0", "false", "False", "no")


def _text(el) -> str:
    try:
        return " ".join((el.text_content() or "").split()) if el else ""
    except Exception:
        return ""


def _resolve_link(href: str) -> str:
    try:
        if href and "bing.com/ck/a" in href:
            u = urllib.parse.parse_qs(urllib.parse.urlparse(href).query).get("u", [""])[0]
            if u.startswith("a1"):
                b = u[2:]
                return base64.urlsafe_b64decode(b + "=" * (-len(b) % 4)).decode("utf-8", "ignore")
    except Exception:
        pass
    return href or ""


def _scrape(page, eng: dict, query: str, max_results: int) -> list[dict]:
    page.goto(eng["url"].format(q=urllib.parse.quote(query)),
              timeout=int(os.getenv("WEB_RESEARCH_TIMEOUT_MS", "20000")),
              wait_until="domcontentloaded")
    items: list[dict] = []
    for it in page.query_selector_all(eng["item"])[:max_results]:
        title = _text(it.query_selector(eng["title"]))
        if not title:
            continue
        link_el = it.query_selector(eng["link"])
        href = _resolve_link((link_el.get_attribute("href") if link_el else "") or "")
        snip = _text(it.query_selector(eng["snip"]))[:280]
        items.append({"title": title, "url": href, "snippet": snip})
    return items


def search_web(query: str, max_results: int = 4) -> list[dict]:
    """Run a live web search (via headless Playwright) and return result dicts
    {title, url, snippet, engine}. Cached per query; returns [] if disabled."""
    query = (query or "").strip()
    if not research_enabled() or not query:
        return []
    with _CACHE_LOCK:
        if query in _RESEARCH_CACHE:
            return _RESEARCH_CACHE[query]

    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        log.warning("playwright not installed; web research disabled")
        with _CACHE_LOCK:
            _RESEARCH_CACHE[query] = []
        return []

    results: list[dict] = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            try:
                page = browser.new_page(user_agent=_UA)
                page.set_default_timeout(int(os.getenv("WEB_RESEARCH_TIMEOUT_MS", "20000")))
                try:
                    page.route("**/*", lambda r: (
                        r.abort() if r.request.resource_type in _BLOCK else r.continue_()))
                except Exception:
                    pass
                for eng in _ENGINES:
                    try:
                        found = _scrape(page, eng, query, max_results)
                        if found:
                            for r in found:
                                r["engine"] = eng["name"]
                            results = found
                            break
                    except Exception as e:
                        log.info("research engine %s failed: %s", eng["name"], e)
                        continue
            finally:
                browser.close()
    except Exception as e:
        log.warning("web research unavailable: %s", e)
        results = []

    with _CACHE_LOCK:
        _RESEARCH_CACHE[query] = results
    return results


def digest_research(items: list[dict]) -> str:
    """Format web-search results into a compact Markdown bullet list for prompts."""
    if not items:
        return ""
    lines = [f"- **{r['title']}** — {r.get('snippet','')} ({r.get('url','')})"
             for r in items]
    return "Top web results:\n" + "\n".join(lines)


def verify_n8n_nodes(nodes: list[str], max_nodes: int = 8) -> list[dict]:
    clean = list(dict.fromkeys(n.strip() for n in (nodes or []) if n and n.strip()))[:max_nodes]
    return [{"node": n, "valid": None, "source": ""} for n in clean]


# --- LLM Client, Provider Chain & Strict Completion Capping ------------------
PROVIDERS: dict[str, dict] = {
    "ollama": {
        "sdk": "openai",
        "api_key_env": "OLLAMA_API_KEY",
        "base_url_env": "OLLAMA_BASE_URL", "base_url_default": "http://localhost:11434/v1",
        "model_env": "OLLAMA_MODEL", "model_default": "llama3.1",
        "local": True,
    },
    "groq": {
        "sdk": "groq",
        "api_key_env": "GROQ_API_KEY",
        "base_url_env": "GROQ_BASE_URL", "base_url_default": "https://api.groq.com",
        "model_env": "GROQ_MODEL", "model_default": "llama-3.3-70b-versatile",
    },
    "groq2": {
        "sdk": "groq",
        "api_key_env": "GROQ_API_KEY_2",
        "base_url_env": "GROQ_BASE_URL", "base_url_default": "https://api.groq.com",
        "model_env": "GROQ_MODEL", "model_default": "llama-3.3-70b-versatile",
    },
    # NVIDIA NIM (build.nvidia.com) — OpenAI-compatible endpoint serving open
    # models (Nemotron, Mistral, Gemma …). Reasoning goes to a separate field, so
    # `content` stays clean.
    "nvidia": {
        "sdk": "openai",
        "api_key_env": "NVIDIA_API_KEY",
        "base_url_env": "NVIDIA_BASE_URL", "base_url_default": "https://integrate.api.nvidia.com/v1",
        "model_env": "NVIDIA_MODEL", "model_default": "nvidia/nemotron-3-ultra-550b-a55b",
    },
    "openai": {
        "sdk": "openai",
        "api_key_env": "OPENAI_API_KEY",
        "base_url_env": "OPENAI_BASE_URL", "base_url_default": "https://api.openai.com/v1",
        "model_env": "OPENAI_MODEL", "model_default": "gpt-4o-mini",
    },
    "openai_compatible": {
        "sdk": "openai",
        "api_key_env": "LLM_API_KEY",
        "base_url_env": "LLM_BASE_URL", "base_url_default": "",
        "model_env": "LLM_MODEL", "model_default": "",
    },
}


def _build_chain() -> list[str]:
    explicit = os.getenv("LLM_PROVIDER", "").strip().lower()
    if explicit and explicit not in PROVIDERS:
        return []
    chain = [p.strip().lower() for p in os.getenv("LLM_CHAIN", "groq,groq2").split(",")
             if p.strip().lower() in PROVIDERS]
    if explicit:
        chain = [explicit] + [p for p in chain if p != explicit]
    return list(dict.fromkeys(chain))


LLM_CHAIN = _build_chain()
MAX_TOKENS = int(os.getenv("MAX_TOKENS", "1800"))
STAGE_MAX_TOKENS: dict[str, int] = {
    "discovery": int(os.getenv("DISCOVERY_MAX_TOKENS", "1800")),
    "architect": int(os.getenv("ARCHITECT_MAX_TOKENS", "8000")),
    "implementer": int(os.getenv("IMPLEMENTER_MAX_TOKENS", "16000")),
    "builder": int(os.getenv("BUILDER_MAX_TOKENS", "8000")),
}
TEMPERATURE = float(os.getenv("TEMPERATURE", "0.2"))
TIMEOUT = float(os.getenv("LLM_TIMEOUT", "60"))
RETRIES = max(1, int(os.getenv("LLM_RETRIES", "5")))
LLM_TPM = int(os.getenv("LLM_TPM", "6000"))  # fallback TPM for unknown models

# Per-model tokens-per-minute limits (Groq free tier, verified June 2026).
# A single request counts input + reserved output against this minute window.
# Override any value with env  MODEL_TPM_<UPPER_SNAKE_MODEL>  (slashes/dots/dashes -> _).
_MODEL_TPM_DEFAULTS: dict[str, int] = {
    "llama-3.3-70b-versatile": 12000,
    "openai/gpt-oss-120b": 8000,
    "qwen/qwen3-32b": 6000,
    "llama-3.1-8b-instant": 6000,
}
# How much of a model's TPM to leave as headroom so we never hit the hard 413.
REQUEST_SAFETY_MARGIN = int(os.getenv("REQUEST_SAFETY_MARGIN", "1000"))

# Summarisation/compression always runs on the highest-TPM model (llama, 12K) —
# it's bulk work, so we use the model with the most headroom. The per-stage models
# (gpt-oss for architect, qwen for implementer) are reserved for the actual
# response generation + tuning shown on screen. Override with MODEL_SUMMARY.
SUMMARY_MODEL = (os.getenv("MODEL_SUMMARY") or os.getenv("MODEL_DISCOVERY")
                 or "llama-3.3-70b-versatile")

_tpm_lock = threading.Lock()
_tpm_windows: dict[str, list] = {}


def model_tpm(model: str) -> int:
    """TPM limit for a model: env override → built-in table → LLM_TPM fallback."""
    if not model:
        return LLM_TPM
    env_key = "MODEL_TPM_" + re.sub(r"[^A-Za-z0-9]+", "_", model).upper()
    env_val = os.getenv(env_key)
    if env_val and env_val.isdigit():
        return int(env_val)
    return _MODEL_TPM_DEFAULTS.get(model, LLM_TPM)


def request_budget(model: str) -> int:
    """Max tokens (input + reserved output) allowed in ONE request to `model`."""
    return max(1500, model_tpm(model) - REQUEST_SAFETY_MARGIN)


def context_budget_for(model: str) -> int:
    """Token budget for the compressed context of a request, leaving the other
    half of the per-request budget for the system prompt + generated output."""
    return max(800, request_budget(model) // 2)


def _model_of(key: str) -> str:
    """Extract the model id from a throttle key 'provider/model' (model may itself
    contain slashes, e.g. 'groq/openai/gpt-oss-120b')."""
    return key.split("/", 1)[1] if "/" in key else key


def _key_is_local(key: str) -> bool:
    """True if a throttle key 'provider/model' belongs to a LOCAL provider
    (e.g. Ollama). Local models have no rate limits, so we skip all throttling."""
    provider = key.split("/", 1)[0] if "/" in key else key
    return bool(_preset(provider).get("local"))


# Cross-model failover order. When the stage's model is rate-limited (especially
# its DAILY token cap), we fail over to a DIFFERENT model — each model has its own
# separate daily/per-minute pool, so this keeps working when one is exhausted.
# (Two API keys on the SAME Groq org share limits, so model-failover — not just
# key-failover — is what actually rescues us.)
_DEFAULT_FALLBACK_MODELS = [
    "openai/gpt-oss-120b",        # 200K/day — biggest daily pool
    "qwen/qwen3-32b",
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
]


def _fallback_models() -> list[str]:
    env = [m.strip() for m in os.getenv("FALLBACK_MODELS", "").split(",") if m.strip()]
    return env or _DEFAULT_FALLBACK_MODELS


# Per-(provider/model) cooldown: when a model reports its DAILY limit is spent, we
# park it until the reported retry time rather than blocking for ~an hour.
_cooldown_lock = threading.Lock()
_model_cooldown: dict[str, float] = {}


def _retry_after_seconds(err) -> float:
    """Parse 'Please try again in 58m7.968s' / '15m41.76s' / '2.5s' → seconds."""
    m = re.search(r"try again in\s+(?:(\d+)m)?\s*([0-9.]+)s", str(err))
    if not m:
        return 0.0
    return float(m.group(1) or 0) * 60 + float(m.group(2) or 0)


def _is_daily_limit(err) -> bool:
    s = str(err).lower()
    return "per day" in s or "tpd" in s or _retry_after_seconds(err) > 120


def _is_cooling(key: str) -> bool:
    with _cooldown_lock:
        return _model_cooldown.get(key, 0) > time.time()


def _cooldown_remaining(key: str) -> float:
    with _cooldown_lock:
        return max(0.0, _model_cooldown.get(key, 0) - time.time())


def _set_cooldown(key: str, seconds: float) -> None:
    seconds = min(max(seconds, 60), 24 * 3600)
    with _cooldown_lock:
        _model_cooldown[key] = max(_model_cooldown.get(key, 0), time.time() + seconds)
    log.warning("model %s parked for %.0fs (daily/long rate limit)", key, seconds)


def _estimate_tokens(messages: list) -> int:
    chars = sum(len(str(m.get("content", ""))) for m in messages)
    return chars // 4 + 4000


def _tpm_try_reserve(key: str, tokens: int) -> bool:
    """Non-blocking: if this model's TPM window has room right now, reserve the
    tokens and return True; otherwise return False WITHOUT waiting — so the caller
    can switch to another API key whose window still has capacity."""
    if _key_is_local(key):
        return True  # local models (Ollama) have no rate limit
    limit = model_tpm(_model_of(key))
    if limit <= 0:
        return True
    now = time.time()
    with _tpm_lock:
        win = _tpm_windows.setdefault(key, [])
        cutoff = now - 60
        while win and win[0][0] < cutoff:
            win.pop(0)
        used = sum(t for _, t in win)
        if not win or used + tokens <= limit:
            win.append((now, tokens))
            return True
    return False


def _throttle(key: str, tokens: int) -> None:
    """Pace calls to stay under the per-model TPM window. `key` is 'provider/model'
    so each model gets its own window AND its own limit. Blocks (sleeps) until
    there is room — use only as a last resort once every key is saturated."""
    if _key_is_local(key):
        return  # local models (Ollama) have no rate limit — never throttle
    limit = model_tpm(_model_of(key))
    if limit <= 0:
        return
    while True:
        now = time.time()
        with _tpm_lock:
            win = _tpm_windows.setdefault(key, [])
            cutoff = now - 60
            while win and win[0][0] < cutoff:
                win.pop(0)
            used = sum(t for _, t in win)
            if not win or used + tokens <= limit:
                win.append((now, tokens))
                return
            wait = 60 - (now - win[0][0]) + 0.2
        log.info("TPM throttle [%s]: waiting %.1fs (used %d/%d)", key, wait, used, limit)
        time.sleep(min(max(wait, 0.5), 60))


def _retry_delay(err: Exception, attempt: int) -> float:
    """Seconds to wait before retrying: honour the server's 'try again in Ns'
    hint if present, else exponential backoff (capped)."""
    m = re.search(r"try again in ([0-9.]+)\s*s", str(err))
    if m:
        return min(float(m.group(1)) + 0.5, 30)
    return min(2 ** attempt, 8)


CREWAI_MAX_TOKENS = int(os.getenv("CREWAI_MAX_TOKENS", "1500"))
GROQ_OPENAI_BASE = "https://api.groq.com/openai/v1"  # Groq's OpenAI-compatible endpoint


def _crewai_base(provider: str) -> str | None:
    """Base URL for CrewAI's native OpenAI client to talk to this provider."""
    if _preset(provider).get("sdk") == "groq":
        b = base_url(provider)
        # The bare Groq host (default) needs the OpenAI-compatible '/openai/v1'
        # path; honour a genuinely custom Groq endpoint verbatim.
        if not b or b.rstrip("/") == "https://api.groq.com":
            return GROQ_OPENAI_BASE
        return b
    return base_url(provider) or None  # OpenAI default, or custom / Ollama URL


def make_crewai_llm(provider: str, model: str):
    """Build a CrewAI-native LLM that actually works in THIS environment.

    Two gotchas this addresses:
      1. CrewAI's Agent rejects a raw LangChain ChatGroq object — it needs a
         string model or a crewai BaseLLM ('2 validation errors for Agent').
      2. litellm is NOT installed here, so a 'groq/...' model can't route. Groq
         is OpenAI-compatible, so we drive CrewAI's NATIVE OpenAI provider at
         Groq's /openai/v1 endpoint. Passing provider='openai' explicitly keeps
         the model id verbatim (e.g. 'openai/gpt-oss-120b') so Groq receives the
         exact id it expects.
    A low max_tokens keeps each agent call under the account's TPM limit."""
    try:
        from crewai import LLM
        key = api_key(provider) or api_key("groq") or "none"
        # Keep each agent's output under the model's own TPM headroom (a 6K model
        # like qwen has far less room than a 12K one), capped by CREWAI_MAX_TOKENS.
        out_cap = min(CREWAI_MAX_TOKENS, max(512, request_budget(model) // 3))
        return LLM(
            model=model,             # raw provider model id, sent verbatim
            provider="openai",       # native OpenAI client (no litellm needed)
            base_url=_crewai_base(provider),
            api_key=key,
            temperature=TEMPERATURE,
            max_tokens=out_cap,
        )
    except Exception as e:
        log.warning("make_crewai_llm failed (%s)", e)
        return None


_clients: dict[str, object] = {}
_clients_lock = threading.Lock()


def _preset(provider: str) -> dict:
    """The PROVIDERS config dict for a provider (env-var names, SDK, defaults)."""
    return PROVIDERS.get(provider, {})


def api_key(provider: str) -> str:
    """Read the provider's API key from its configured env var ('' if unset)."""
    return os.getenv(_preset(provider).get("api_key_env", ""), "")


def base_url(provider: str) -> str:
    """The provider's base URL (env override → preset default → '').

    A BLANK env var (e.g. `GROQ_BASE_URL=` in .env) is treated as 'unset' and
    falls back to the preset default. This matters because the Groq/OpenAI SDKs
    read these env vars directly, and a blank value yields a hostless URL that
    fails every call with `httpx.UnsupportedProtocol` / `APIConnectionError`."""
    p = _preset(provider)
    return (os.getenv(p.get("base_url_env", ""), "") or "").strip() or p.get("base_url_default", "")


def _stage_override(provider: str, stage: str) -> str:
    """Per-stage model for this provider: <PROVIDER>_MODEL_<STAGE>, else the
    global MODEL_<STAGE> — but only for the chain's primary provider."""
    scoped = os.getenv(f"{(provider or '').upper()}_MODEL_{stage.upper()}", "").strip()
    if scoped:
        return scoped
    primary = LLM_CHAIN[0] if LLM_CHAIN else ""
    if provider == primary:
        return os.getenv("MODEL_" + stage.upper(), "").strip()
    return ""


def summary_model(chain: list | None = None) -> str:
    """Model used for bulk context summarisation on the chain's first provider."""
    p = (chain or LLM_CHAIN or [""])[0]
    return _stage_override(p, "summary") or _stage_override(p, "discovery") or model_for(p) or SUMMARY_MODEL


def model_for(provider: str | None = None, stage: str | None = None) -> str:
    """Resolve the model to use. A per-stage env (MODEL_<STAGE>) wins; otherwise
    the provider's configured/default model. This is how `.env` controls routing."""
    provider = provider or (LLM_CHAIN[0] if LLM_CHAIN else "")
    if stage:
        override = _stage_override(provider, stage)
        if override:
            return override
    p = _preset(provider)
    return os.getenv(p.get("model_env", ""), p.get("model_default", ""))


def get_client(provider: str):
    """Return a cached SDK client (Groq or OpenAI-compatible) for a provider, or
    None if it isn't configured. Clients are created lazily and memoised."""
    if provider not in PROVIDERS:
        return None
    if provider in _clients:
        return _clients[provider]
    preset = _preset(provider)
    key, base = api_key(provider), base_url(provider)
    if not key and not base and not preset.get("local"):
        return None
    client = None
    try:
        if preset["sdk"] == "groq":
            from groq import Groq
            kw = {"api_key": key, "timeout": TIMEOUT, "max_retries": 0}
            if base:
                kw["base_url"] = base
            client = Groq(**kw)
        else:
            from openai import OpenAI
            tmo = float(os.getenv(provider.upper() + "_TIMEOUT", "0") or 0) or TIMEOUT
            client = OpenAI(api_key=key or "none", base_url=base or None,
                            timeout=tmo, max_retries=0)
    except Exception as e:
        log.warning("LLM client init failed for %s (%s)", provider, e)
        client = None
    with _clients_lock:
        _clients[provider] = client
    return client


def get_llm_client():
    """The first usable client in the chain, or None if NO LLM is configured
    (callers use None to fall back to offline stub output)."""
    for provider in LLM_CHAIN:
        c = get_client(provider)
        if c is not None:
            return c
    return None


def _models_for(provider: str, stage: str | None = None,
                override: str | None = None) -> list[str]:
    """The ordered model candidates to try for a provider.

    Precedence: an explicit `override` (e.g. a model the user picked in the UI)
    wins first, then a per-stage env (MODEL_<STAGE>), then a `<PROVIDER>_MODELS`
    env list, then the provider's default model (Groq also appends a fast
    fallback). Override-first is what lets a UI selection — like Ollama/Mistral —
    actually be used instead of the default Groq stage model."""
    if override:
        return [override]
    if stage and _stage_override(provider, stage):
        return [_stage_override(provider, stage)]
    env_list = [m.strip() for m in os.getenv(provider.upper() + "_MODELS", "").split(",") if m.strip()]
    if env_list:
        return env_list
    primary = model_for(provider)
    if provider in ("groq", "groq2"):
        return list(dict.fromkeys([primary, "llama-3.1-8b-instant"]))
    return [primary]


def _is_rate_limit(e: Exception) -> bool:
    """True if an error looks like a 429 / rate-limit (drives failover)."""
    s = str(e).lower()
    return "429" in s or ("rate" in s and "limit" in s)


def _max_tokens_for(stage: str | None = None) -> int:
    """The configured max OUTPUT tokens for a stage (later capped to fit TPM)."""
    if stage and stage in STAGE_MAX_TOKENS:
        return STAGE_MAX_TOKENS[stage]
    return MAX_TOKENS


def _input_tokens(messages: list) -> int:
    return sum(len(str(m.get("content", ""))) for m in messages) // 4 + 600


def _candidate_models(provider: str, stage: str | None, override: str | None) -> list[str]:
    """Stage/override model first, then OTHER models as fallbacks (each has its own
    daily + per-minute pool). Groq serves all of them; non-groq keeps just primary."""
    primary = _models_for(provider, stage, override)
    if _preset(provider).get("sdk") != "groq":
        return primary
    out = list(primary)
    for m in _fallback_models():
        if m not in out:
            out.append(m)
    return out


_THINK_CLOSE_RE = re.compile(r"</think(?:ing)?>", re.IGNORECASE)


def _strip_think(text: str) -> str:
    """Remove a reasoning model's <think>…</think> scratchpad from the output.

    Models like qwen3 and gpt-oss emit their chain-of-thought inline before the
    real answer. Left in, it leaks into every artifact AND breaks control-word
    checks (e.g. a reply that is really `PASS` starts with `<think>`). The real
    answer follows the final </think>, so keep only that; if the tag is unclosed
    or absent, just drop stray tags rather than risk deleting the answer."""
    if not text or "<think" not in text.lower():
        return text
    closes = list(_THINK_CLOSE_RE.finditer(text))
    if closes:
        text = text[closes[-1].end():]
    return re.sub(r"</?think(?:ing)?>", "", text, flags=re.IGNORECASE).strip()


def _is_permanent(e: Exception) -> bool:
    """Errors that no retry can fix: unknown/retired model, bad auth, bad request."""
    s = str(e)
    return any(k in s for k in ("model_not_found", "does not exist", "Error code: 404",
                                "Error code: 410", "Error code: 401", "Error code: 403"))


def complete_llm(messages: list, stage: str | None = None,
                 model: str | None = None, json_mode: bool = False,
                 chain: list[str] | None = None) -> str:
    providers = chain or LLM_CHAIN
    in_tok = _input_tokens(messages)

    # Ordered candidates: (provider/api-key, model). Includes cross-model fallbacks.
    candidates: list[tuple[str, str]] = []
    for i, provider in enumerate(providers):
        if get_client(provider) is None:
            continue
        for mdl in _candidate_models(provider, stage, model if i == 0 else None):
            candidates.append((provider, mdl))
    if not candidates:
        raise RuntimeError("no LLM client configured")

    last = None

    def _need(mdl: str) -> int:
        return in_tok + min(_max_tokens_for(stage), max(256, request_budget(mdl) - in_tok))

    def _do_call(provider: str, mdl: str):
        client = get_client(provider)
        fit = max(256, request_budget(mdl) - in_tok)
        max_tok = min(_max_tokens_for(stage), fit)
        kwargs = dict(model=mdl, max_tokens=max_tok, temperature=TEMPERATURE, messages=messages)
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        if provider == "nvidia" and os.getenv("NVIDIA_THINKING", "0") in ("0", "false", "False"):
            # Nemotron otherwise spends the whole max_tokens on hidden reasoning
            # and returns empty content.
            kwargs["extra_body"] = {"chat_template_kwargs": {"enable_thinking": False}}
        resp = client.chat.completions.create(**kwargs)
        content = resp.choices[0].message.content or ""
        # Reasoning models (qwen3, gpt-oss) inline a <think>…</think> scratchpad;
        # strip it so it never pollutes artifacts or breaks PASS/JSON checks.
        return _strip_think(content) if not json_mode else content

    def _handle_rate_limit(key: str, e: Exception) -> None:
        # On a DAILY (or very long) limit, park this model so we stop hammering it
        # and immediately try a different model instead of waiting ~an hour.
        if _is_daily_limit(e):
            _set_cooldown(key, _retry_after_seconds(e) or 3600)

    # Phase 1 — no waiting: try each candidate whose model isn't parked and whose
    # per-minute window has room right now. Rate-limited => move to next model/key.
    for provider, mdl in candidates:
        key = provider + "/" + mdl
        if _is_cooling(key):
            continue
        if not _tpm_try_reserve(key, _need(mdl)):
            continue
        try:
            return _do_call(provider, mdl)
        except Exception as e:
            last = e
            log.info("LLM %s[%s] failed (phase 1): %s", provider, mdl, e)
            if _is_rate_limit(e):
                _handle_rate_limit(key, e)
            else:
                try:
                    time.sleep(_retry_delay(e, 0))
                    return _do_call(provider, mdl)
                except Exception as e2:
                    last = e2

    # Phase 2 — everything with room is exhausted; wait, but ONLY on models that
    # aren't parked for a daily limit (never block an hour for those).
    waitable = [(p, m) for (p, m) in candidates if not _is_cooling(p + "/" + m)]
    if waitable:
        log.info("all keys saturated; waiting for per-minute headroom")
    for provider, mdl in waitable:
        key = provider + "/" + mdl
        for attempt in range(RETRIES):
            if _is_cooling(key):
                break
            try:
                _throttle(key, _need(mdl))
                return _do_call(provider, mdl)
            except Exception as e:
                last = e
                log.info("LLM %s[%s] attempt %d/%d failed: %s",
                         provider, mdl, attempt + 1, RETRIES, e)
                if _is_rate_limit(e):
                    _handle_rate_limit(key, e)
                    break  # switch to next model/key
                if _is_permanent(e):
                    break  # model gone / not allowed — retrying cannot help
                if attempt < RETRIES - 1:
                    time.sleep(_retry_delay(e, attempt))
        log.warning("LLM %s[%s] exhausted; failing over to next", provider, mdl)

    if _is_rate_limit(last or Exception()):
        raise RuntimeError(
            "All models are rate-limited right now (daily token budget likely spent). "
            "Try again later or add a different API key / upgrade the tier.") from last
    raise last or RuntimeError("all LLM providers failed")


def _chain_for(state: dict) -> tuple[list[str], str | None]:
    sel = state.get("llm") or {}
    provider = (sel.get("provider") or "").strip().lower()
    model = (sel.get("model") or "").strip() or None
    if provider in PROVIDERS:
        chain = [provider] + [p for p in LLM_CHAIN if p != provider]
        return chain, model
    return LLM_CHAIN, model


def _tok(text: str) -> int:
    """Rough token estimate (~4 chars/token)."""
    return len(text or "") // 4


_SUMMARY_SYSTEM = (
    "You are a precise technical compressor. Rewrite the text below into a DENSE brief "
    "that PRESERVES every concrete technical detail: entities, fields, endpoints, API "
    "routes, decisions, constraints, names, numbers, and assumptions. Drop filler, "
    "pleasantries, and repetition. Use terse bullet points. Do NOT invent anything new "
    "and do NOT add commentary — output only the compressed brief."
)


def compress_context(text: str, budget_tokens: int, chain: list[str] | None = None,
                     model: str | None = None, label: str = "context",
                     _depth: int = 0) -> str:
    """Map-reduce summariser — SUMMARISES ONLY, never truncates.

    If `text` exceeds `budget_tokens`: split it into chunks, summarise each chunk
    with its own (small, TPM-safe) LLM call, combine the summaries, and recurse
    until it fits. Each successful pass shrinks the text, so it converges. At the
    recursion cap it returns the best-effort summary as-is (still no slicing).

    This is what lets a large requirements brief / prior draft / conversation fit
    under the model's per-request token limit instead of 413-ing."""
    text = (text or "").strip()
    if not text or _tok(text) <= budget_tokens:
        return text
    if get_llm_client() is None:
        return text  # no model to summarise with — leave intact (never truncate)

    # POC: COMPRESS_CONTEXT=0 trades quality for zero extra calls — hard-truncate
    # the oversized text to the budget instead of spending LLM calls to summarise.
    if os.getenv("COMPRESS_CONTEXT", "1") in ("0", "false", "False"):
        return text[:budget_tokens * 4] + "\n\n…(truncated for POC token budget)"

    # Summaries ALWAYS run on the high-TPM llama model (SUMMARY_MODEL), regardless
    # of which stage requested the compression — it has the most headroom for bulk
    # work. Size each chunk to llama's own request budget (leave ~2000 tokens for
    # the summary output + overhead): big chunks => FEW calls, still TPM-safe.
    sum_model = summary_model(chain)
    chunk_tokens = max(2000, request_budget(sum_model) - 2000)
    chunk_chars = chunk_tokens * 4
    chunks = [text[i:i + chunk_chars] for i in range(0, len(text), chunk_chars)]
    extra = ("\nKeep the WHOLE summary under roughly %d words." % max(120, budget_tokens // 4 // 2)) \
        if _depth >= 2 else ""
    summaries: list[str] = []
    for idx, ch in enumerate(chunks, 1):
        try:
            s = complete_llm(
                [{"role": "system", "content": _SUMMARY_SYSTEM + extra},
                 {"role": "user", "content": f"# {label} (part {idx}/{len(chunks)})\n{ch}"}],
                stage="discovery", model=sum_model,  # pin summaries to the bulk model
                chain=chain,
            ).strip()
        except Exception as e:
            log.warning("compress_context: chunk %d/%d summarise failed (%s); keeping raw chunk",
                        idx, len(chunks), e)
            s = ch  # never truncate — keep raw text; a later pass will compress it
        if s:
            summaries.append(s)
    combined = "\n".join(summaries).strip()
    # Converged, or can't shrink further (cap reached / summary not smaller) — return as-is.
    if _tok(combined) <= budget_tokens or _depth >= 4 or _tok(combined) >= _tok(text):
        return combined
    return compress_context(combined, budget_tokens, chain, model, label, _depth + 1)


def generate_sectioned(stage: str, system_prompt: str, context: str,
                       sections: list[tuple[str, str]], chain: list[str] | None = None,
                       model: str | None = None, on_section=None) -> str:
    """Generate a long document ONE SECTION PER LLM CALL, then stitch.

    A single request's output is capped by the model's TPM budget, so a long
    blueprint can't come from one call on a low tier. Generating each section
    separately makes the TOTAL length unbounded (it's the sum of N focused calls)
    while every individual request stays within budget.

    `sections` is a list of (heading, guidance). `on_section(heading)` is called
    before each section so the caller can emit live progress. Sections that fail
    are skipped (logged); only an all-empty result raises."""
    written: list[str] = []
    done: list[str] = []
    section_sys = (
        system_prompt
        + "\n\n--- SECTION MODE ---\nYou are writing ONE section of a larger document. "
        "Output ONLY the requested section as Markdown, beginning with its exact heading. "
        "Be exhaustive and specific for THIS section. Do NOT write any other section, "
        "no preamble like 'Sure, here is', and no closing summary."
    )
    for heading, guidance in sections:
        if on_section:
            try:
                on_section(heading)
            except Exception:
                pass
        usr = context + f"\n\n# WRITE THIS SECTION NOW\n{heading}\n{guidance}"
        if done:
            usr += ("\n\n# Sections already written — do NOT repeat them, just continue:\n"
                    + "\n".join(f"- {t}" for t in done))
        try:
            part = complete_llm(
                [{"role": "system", "content": section_sys},
                 {"role": "user", "content": usr}],
                stage=stage, model=model, chain=chain,
            ).strip()
        except Exception as e:
            log.warning("generate_sectioned: section %r failed (%s); skipping", heading, e)
            continue
        if part:
            written.append(part)
            done.append(heading)
    if not written:
        raise RuntimeError("sectioned generation produced no content")
    return "\n\n".join(written)


def reserve_tpm(provider: str, model: str, tokens: int) -> None:
    """Coarsely reserve TPM budget before a CrewAI kickoff (which makes several
    internal LLM calls we can't individually hook), so direct calls afterwards
    back off appropriately."""
    try:
        _throttle(f"{provider}/{model}", max(0, tokens))
    except Exception:
        pass


# --- Context & Token Pacing Helpers ------------------------------------------
_CTX_ARTIFACT_CHARS = int(os.getenv("CONTEXT_ARTIFACT_CHARS", "6000"))


def _cap(text: str, limit: int = _CTX_ARTIFACT_CHARS) -> str:
    text = text or ""
    return text if len(text) <= limit else text[:limit] + "\n\n…(truncated for token budget)"


def _context_block(stage: str, state: dict) -> str:
    parts = [f"# Idea\n{state.get('idea','')}"]
    if state.get("requirements"):
        parts.append("# Approved Requirements Brief (from Discovery)\n"
                     + _cap(state["requirements"]["content"]))
    if stage in ("implementer", "tester", "automation") and state.get("architecture"):
        parts.append("# Approved System Design (Architecture)\n"
                     + _cap(state["architecture"]["content"]))
    if stage in ("tester", "automation") and state.get("implementation"):
        parts.append("# Implementation Plan\n" + _cap(state["implementation"]["content"]))
    return "\n\n".join(parts)


def _complete_generation(system: str, user: str, stage: str | None = None,
                         chain: list[str] | None = None, model: str | None = None) -> str:
    return complete_llm([
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ], stage=stage, model=model, chain=chain)


def _think_generation(stage: str, user: str, draft: str,
                      chain: list[str] | None = None, model: str | None = None) -> str:
    think_system = (
        "You are a principal-level reviewer improving the " + stage.upper() +
        " artifact. Think critically: find weaknesses and improve it. Output ONLY the improved artifact."
    )
    think_user = ("# Context\n" + user + "\n\n# Current draft\n" + draft)
    improved = _complete_generation(think_system, think_user, stage, chain, model).strip()
    return improved or draft


def _reflect_generation(stage: str, user: str, draft: str, system_rules: str,
                        chain: list[str] | None = None, model: str | None = None) -> str:
    critic_system = (
        "You are a strict reviewer for the " + stage.upper() + " stage. Verify global rules. "
        "If compliant, reply with PASS. Otherwise, reply with the COMPLETE corrected artifact."
    )
    critic_user = (
        "# Stage rules\n" + system_rules + "\n\n# Task input\n" + user +
        "\n\n# DRAFT\n" + draft
    )
    revised = _complete_generation(critic_system, critic_user, stage, chain, model).strip()
    if not revised or revised.upper().startswith("PASS"):
        return draft
    return revised


# --- Mermaid Syntax Fix Pass -------------------------------------------------
_MERMAID_BLOCK_FIX_SYSTEM = """You are a Mermaid diagram syntax expert for Mermaid v11.

Fix ALL syntax errors in the single Mermaid diagram block below.
Return ONLY the corrected ```mermaid ... ``` block. Nothing else — no prose, no explanation.

STRICT RULES:
1. Node IDs must be strictly alphanumeric — no spaces, hyphens, or special chars in the ID.
   BAD: `API Gateway[...]`   GOOD: `ApiGateway["API Gateway"]`
2. Node labels with spaces/punctuation MUST be wrapped in double quotes: `id["Label Text"]`
3. Edge labels: `A -->|"label"| B`  — never use `A --> B : label` style.
4. No HTML entities or angle brackets (< >) inside labels — replace with () or plain text.
5. flowchart: valid directions are TD, LR, RL, BT only.
6. erDiagram: entity names UPPER_SNAKE_CASE, attributes as `type name`, relationships as `E1 ||--o{ E2 : "verb"`.
7. No Markdown headings (##, ###) or prose inside the block.
8. Block must start with ```mermaid and end with ``` on its own line.

Output: ONLY the corrected ```mermaid...``` block."""


def _preflight_mermaid(block: str) -> str:
    """Cheap regex fixes applied before the LLM call."""
    import re
    block = re.sub(r'<br\s*/?>', ' ', block)
    block = re.sub(r'<[^>]+>', '', block)
    block = re.sub(r'-->\s*:\s*(\w)', r'-->|"\1', block)
    return block


def _fix_mermaid(content: str,
                 chain: list[str] | None = None,
                 model: str | None = None,
                 stage: str = "architect") -> str:
    """Extract every mermaid block, fix each individually, splice back — no prose sent to LLM."""
    import re
    if not content or "```mermaid" not in content:
        return content

    pattern = re.compile(r'(```mermaid\n.*?```)', re.DOTALL)
    blocks = list(pattern.finditer(content))
    if not blocks:
        return content

    # POC: when FIX_MERMAID is off, do the cheap regex preflight on each block
    # and skip the per-block LLM call entirely (one fewer call per diagram).
    if os.getenv("FIX_MERMAID", "1") in ("0", "false", "False"):
        result = content
        for match in reversed(blocks):
            preflighted = _preflight_mermaid(match.group(1))
            result = result[:match.start()] + preflighted + result[match.end():]
        return result

    result = content
    # Process in reverse so string offsets stay valid
    for match in reversed(blocks):
        original_block = match.group(1)
        preflighted = _preflight_mermaid(original_block)
        try:
            fixed = complete_llm(
                [
                    {"role": "system", "content": _MERMAID_BLOCK_FIX_SYSTEM},
                    {"role": "user", "content": preflighted},
                ],
                stage=stage,
                model=model,
                chain=chain,
            ).strip()
            # Ensure the LLM didn't strip the fences
            if fixed and "```mermaid" in fixed:
                result = result[:match.start()] + fixed + result[match.end():]
            else:
                result = result[:match.start()] + preflighted + result[match.end():]
        except Exception as e:
            log.warning("_fix_mermaid block LLM call failed (%s); using preflighted block", e)
            result = result[:match.start()] + preflighted + result[match.end():]

    return result


# --- Multi-Agent Debate Helper -----------------------------------------------
_AGENTS = {
    "Research": ("current facts, tools, and libraries from the web",
                 "tools libraries facts"),
    "Deep": ("edge cases, scalability, security, cost, and alternatives with trade-offs",
             "edge cases scalability security alternatives"),
    "Thinking": ("synthesis into the most advanced, sound, and complete approach",
                 "best practices recommended approach comparison 2025"),
}


def _agent_search(idea: str, angle: str) -> str:
    try:
        return digest_research(search_web(search_query(idea, angle), 4))
    except Exception as e:
        log.info("agent search failed (%s): %s", angle, e)
        return ""


def _chat_history(state: dict) -> str:
    conv = state.get("conversation", []) or []
    lines = []
    for t in conv:
        who = "User" if t.get("role") == "user" else "Assistant"
        c = (t.get("content") or "").strip()
        if c:
            lines.append(f"{who}: {c}")
    return "\n".join(lines)


# Conversational filler dictionary and methods for cache-based keyword queries
_QUERY_FILLER = {
    "i", "you", "we", "us", "my", "me", "our", "your", "the", "a", "an", "to",
    "of", "for", "from", "on", "in", "at", "by", "is", "are", "be", "am", "it",
    "this", "that", "these", "those", "with", "and", "or", "as", "so", "please",
    "kindly", "want", "wanna", "wish", "need", "needs", "help", "helps", "how",
    "what", "which", "can", "could", "would", "should", "will", "shall", "may",
    "like", "let", "do", "does", "did", "get", "make", "making", "create",
    "creating", "build", "building", "develop", "developing", "just", "really",
    "also", "some", "any", "about", "using", "use", "via", "toc",
}
_QUERY_CACHE: dict[str, str] = {}
_QUERY_CACHE_LOCK = threading.Lock()


def _keywords_filler(idea: str, max_words: int = 12) -> str:
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9+.#-]*", (idea or "").lower())
    kept = [w for w in words if w not in _QUERY_FILLER and len(w) > 1]
    if not kept:
        kept = words or [(idea or "").strip()]
    return " ".join(kept[:max_words])


def idea_keywords(idea: str) -> str:
    idea = (idea or "").strip()
    if not idea:
        return ""
    with _QUERY_CACHE_LOCK:
        if idea in _QUERY_CACHE:
            return _QUERY_CACHE[idea]
    kw = ""
    # Keywords only feed the web-search query; if research is off, don't spend an
    # LLM call on them — the cheap filler strip is enough (POC).
    if research_enabled() and get_llm_client() is not None:
        try:
            raw = complete_llm([
                {"role": "system", "content":
                 "Turn the user's project idea into a concise web-search query: "
                 "ONLY the 3-8 most salient technical keywords. Drop pronouns, "
                 "intent words ('I want to', 'help me', 'make'), articles and "
                 "filler. Fix obvious typos. Reply with ONLY the keywords on one "
                 "line — no quotes, no punctuation, no explanation."},
                {"role": "user", "content": idea[:300]},
            ])
            kw = " ".join((raw or "").split())[:120]
        except Exception as e:
            log.info("LLM keyword extraction failed (%s); using filler strip", e)
    kw = kw or _keywords_filler(idea)
    with _QUERY_CACHE_LOCK:
        _QUERY_CACHE[idea] = kw
    return kw


def search_query(idea: str, suffix: str = "") -> str:
    return (idea_keywords(idea) + " " + suffix).strip()


def _discuss(stage: str, user: str, state: dict, system_prompt: str) -> str:
    chain, model = _chain_for(state)

    def _say(system: str, prompt: str) -> str:
        try:
            return _complete_generation(system, prompt, stage, chain, model).strip()
        except Exception as e:
            log.info("discuss agent (%s) failed: %s", stage, e)
            return ""

    rounds = max(1, int(os.getenv("DISCUSS_ROUNDS", "2")))
    history = _chat_history(state)
    base_text = user + (("\n\n# Chat history (conversation so far)\n" + history) if history else "")
    web = {name: "" for name in _AGENTS}

    systems = {name: (
        f"You are the {name.upper()} AGENT, an independent expert collaborating "
        f"with peers toward ONE shared goal: the single best {stage.upper()} "
        f"direction. Your lens: {focus}. Refine YOUR position using the chat "
        "history, your web search, and your peers' latest arguments. Move toward "
        "agreement where they are right; push back with specifics where they are "
        "wrong. Be concrete and converge — do not just repeat. End with a line "
        "'AGREE: yes' if you accept the emerging consensus, else 'AGREE: no — "
        "<the one thing to change>'.") for name, (focus, _) in _AGENTS.items()}
    mod_system = (
        "You are the MODERATOR. Decide whether the agents have CONVERGED on one "
        "direction. Reply with 'CONSENSUS: yes' or 'CONSENSUS: no' on the first "
        "line. Then a '## Conclusion' section stating the single agreed direction "
        "(if yes) or the key remaining disagreement to resolve (if no).")

    positions: dict[str, str] = {name: "" for name in _AGENTS}
    conclusion = ""

    for _ in range(rounds):
        for name in _AGENTS:
            others = "\n\n".join(f"{o} currently argues:\n{positions[o]}"
                                 for o in _AGENTS if o != name and positions[o])
            prompt = (base_text + "\n\n# Your web search\n" + web[name] +
                      (("\n\n# Your previous position\n" + positions[name]) if positions[name] else "") +
                      (("\n\n# Peers' latest positions\n" + others) if others else ""))
            positions[name] = _say(systems[name], prompt) or positions[name]

        mod_input = (base_text + "\n\n# Agents' latest positions\n" +
                     "\n\n".join(f"### {n}\n{positions[n]}" for n in _AGENTS))
        conclusion = _say(mod_system, mod_input)

        agreed = "consensus: yes" in conclusion.lower() or all(
            "agree: yes" in positions[n].lower() for n in _AGENTS)
        if agreed:
            break

    return ("## Agreed Conclusion (after discussion)\n" + conclusion +
            "\n\n### Final agent positions\n" +
            "\n\n".join(f"#### {n}\n{positions[n]}" for n in _AGENTS))


# --- HTTP Utilities & Guards -------------------------------------------------
def _token(authorization: str | None) -> str | None:
    """Extract the raw token from an 'Authorization: Bearer <token>' header."""
    if not authorization:
        return None
    if authorization.lower().startswith("bearer "):
        return authorization.split(" ", 1)[1].strip()
    return authorization.strip()


def _require_user(authorization: str | None):
    """Resolve the signed-in user from the auth header, or raise 401. Every
    protected route calls this first."""
    from fastapi import HTTPException
    user = user_for_token(_token(authorization))
    if not user:
        raise HTTPException(401, "sign in required")
    return user


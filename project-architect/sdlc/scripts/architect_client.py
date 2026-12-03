#!/usr/bin/env python3
"""Command-line client for the Project Architect web app.

Lets Claude Code (the /architect skill) — or a person in a terminal — drive the
SAME spec-driven pipeline the UI drives, and pull the result into a repo as
spec-sdlc-kit artifacts (docs/sdlc/<slug>/) so /sdlc can continue from it.

  architect_client.py login  <username> <password>        # stores a token in ~/.project-architect
  architect_client.py new    "<idea>" [--provider nvidia]  # create a project, prints the first gate
  architect_client.py list
  architect_client.py show   <id>                          # current gate + spec gate status
  architect_client.py answer <id> "<text>"                 # discovery answer
  architect_client.py approve <id> [--override]            # pass the gate (spec gate enforced)
  architect_client.py refine <id> "<feedback>"
  architect_client.py fix    <id>                          # regenerate using the gate report
  architect_client.py change <id> "<change>" [--apply]   # dynamic requirement: impact preview / apply
  architect_client.py spec   <id>                          # traceability matrix
  architect_client.py export <id> [--into DIR]             # unzip docs/sdlc + src into DIR (default .)

Server: $ARCHITECT_URL (default http://127.0.0.1:8000). Standard library only.
"""
from __future__ import annotations

import io
import json
import os
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

for _s in (sys.stdout, sys.stderr):  # Windows consoles default to cp1252
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

BASE = os.getenv("ARCHITECT_URL", "http://127.0.0.1:8000").rstrip("/")
TOKEN_FILE = Path.home() / ".project-architect"


def _req(method: str, path: str, body: dict | None = None, raw: bool = False):
    headers = {"Content-Type": "application/json"}
    if TOKEN_FILE.exists():
        headers["Authorization"] = "Bearer " + TOKEN_FILE.read_text().strip()
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=900) as resp:
            out = resp.read()
            return out if raw else json.loads(out or b"{}")
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read()).get("detail")
        except Exception:
            detail = str(e)
        if e.code == 409 and isinstance(detail, dict) and detail.get("error") == "spec_gate":
            print(f"SPEC GATE BLOCKED at {detail.get('stage')}:")
            for b in detail.get("blocking", []):
                print("  -", b)
            print("Run `fix <id>` to regenerate against the gate report, or `approve <id> --override`.")
            sys.exit(2)
        sys.exit(f"HTTP {e.code}: {detail}")
    except urllib.error.URLError as e:
        sys.exit(f"Cannot reach Project Architect at {BASE} ({e.reason}). Start it: python app.py")


def _print(s: dict):
    print(f"project {s.get('thread_id')}  stage={s.get('stage')}  status={s.get('status')}")
    if s.get("status") == "error":
        print("ERROR:", s.get("message"))
    if s.get("stage") == "discovery" and s.get("status") == "awaiting_approval":
        if s.get("mode") == "asking":
            for i, q in enumerate(s.get("questions") or [], 1):
                opts = " | ".join(q.get("options") or [])
                print(f"  Q{i}. {q['question']}" + (f"   [{opts}]" if opts else ""))
            if not s.get("questions"):
                print(s.get("message", ""))
        else:
            print("\n" + (s.get("message") or ""))
    elif s.get("artifact"):
        print(f"\n--- {s['stage']} v{s['artifact'].get('version')} ---\n"
              + (s["artifact"].get("content") or "")[:6000])
    sp, g = s.get("spec") or {}, s.get("gate")
    if sp.get("rows"):
        c = sp["coverage"]
        print("\nSpec: " + "  ".join(f"{k} {v['covered']}/{v['total']}" for k, v in c.items()))
    if g:
        print("Gate: " + ("PASS" if g["ok"] else "BLOCKED"))
        for b in g.get("blocking", []):
            print("  ✗", b)
        for w in g.get("warnings", []):
            print("  !", w)


def main(argv: list[str]):
    if not argv:
        sys.exit(__doc__)
    cmd, args = argv[0], argv[1:]
    flag = lambda f: f in args
    pos = [a for a in args if not a.startswith("--")]
    if cmd == "login":
        r = _req("POST", "/api/auth/login", {"username": pos[0], "password": pos[1]})
        TOKEN_FILE.write_text(r["token"])
        print("logged in as", r.get("username"))
    elif cmd == "new":
        body = {"idea": pos[0]}
        if "--provider" in args:
            body["provider"] = args[args.index("--provider") + 1]
        _print(_req("POST", "/api/projects", body))
    elif cmd == "list":
        for p in _req("GET", "/api/projects").get("projects", []):
            print(p.get("thread_id"), p.get("status"), "-", (p.get("idea") or "")[:70])
    elif cmd == "show":
        _print(_req("GET", f"/api/projects/{pos[0]}"))
    elif cmd == "answer":
        _print(_req("POST", f"/api/projects/{pos[0]}/respond", {"action": "answer", "text": pos[1]}))
    elif cmd == "approve":
        _print(_req("POST", f"/api/projects/{pos[0]}/respond",
                    {"action": "approve", "override": flag("--override")}))
    elif cmd == "refine":
        _print(_req("POST", f"/api/projects/{pos[0]}/respond", {"action": "refine", "feedback": pos[1]}))
    elif cmd == "fix":
        s = _req("GET", f"/api/projects/{pos[0]}")
        g = s.get("gate") or {}
        if g.get("ok", True):
            print("Gate already passes — nothing to fix.")
            return
        action = "answer" if s.get("stage") == "discovery" else "refine"
        key = "text" if action == "answer" else "feedback"
        _print(_req("POST", f"/api/projects/{pos[0]}/respond", {"action": action, key: g["fix"]}))
    elif cmd == "change":
        # Dynamic requirements: preview the impact; only --apply re-runs from the Architect.
        d = _req("POST", f"/api/projects/{pos[0]}/change/preview", {"change": pos[1]})
        im = d["impact"]
        print(f"Spec v{d['from_version']} -> v{d['from_version'] + 1}")
        for k, sign in (("added", "+"), ("changed", "~"), ("removed", "-")):
            for x in im[k]:
                print(f"  {sign} {x['id']}: {x.get('new') or x.get('old')}")
        print("Stale — design:", ", ".join(im["stale"]["design"]) or "none",
              "| tasks:", ", ".join(im["stale"]["plan"]) or "none",
              "| tests:", ", ".join(im["stale"]["tests"]) or "none")
        for i in im["lint"]:
            print(f"  lint {i['level']}: {i['id']} {i['msg']}")
        if im["no_op"]:
            print("No requirement change detected — rephrase.")
        elif flag("--apply"):
            _print(_req("POST", f"/api/projects/{pos[0]}/change/apply",
                        {"change": pos[1], "proposed": d["proposed"], "override": flag("--override")}))
        else:
            print("Preview only. Re-run with --apply to lock in the new spec and re-run from the Architect.")
    elif cmd == "spec":
        sp = _req("GET", f"/api/projects/{pos[0]}/spec").get("spec") or {}
        print(f"{'ID':<8} {'design':<7} {'task':<5} {'tests':<30} req")
        for r in sp.get("rows", []):
            print(f"{r['id']:<8} {'✓' if r['design'] else '✗':<7} {'✓' if r['plan'] else '✗':<5} "
                  f"{(','.join(r['tests']) or '✗')[:30]:<30} {r['text'][:70]}")
    elif cmd == "export":
        into = Path(args[args.index("--into") + 1]) if "--into" in args else Path(".")
        data = _req("GET", f"/api/projects/{pos[0]}/spec/export", raw=True)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for n in z.namelist():
                dest = (into / n).resolve()
                if into.resolve() not in dest.parents:
                    continue  # zip-slip guard
                if dest.exists() and n.startswith("src/"):
                    print("skip (exists):", n)
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(z.read(n))
                print("wrote", dest.relative_to(into.resolve()))
        print("Next: in Claude Code run /sdlc to continue this feature from its exported phase.")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])

#!/usr/bin/env python3
"""Entry point for the Guild web console.

  python3 scripts/console/serve.py [--port 8378] [--no-open]

Bootstraps a venv from the console dependency lock, mints a
per-start token, and serves the committed React bundle plus the JSON/SSE API on
loopback. Re-execs itself inside the venv so the SDK import succeeds.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd()).resolve()
PACK_ROOT = HERE.parent.parent
CONSOLE_DIR = ROOT / ".claude" / "console"
DEFAULT_PORT = 8378
MIN_PYTHON = (3, 10)


def die(message: str) -> None:
    print(f"guild-console: {message}", file=sys.stderr)
    raise SystemExit(1)


def ensure_venv() -> Path:
    requirements = HERE / "requirements.txt"
    try:
        fingerprint = hashlib.sha256(requirements.read_bytes()).hexdigest()[:16]
        venv = CONSOLE_DIR / f"venv-{fingerprint}"
        python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        ready = venv / ".ready"
        if ready.is_file() and python.is_file():
            return python

        # Serialize first launches. The OS releases the lock if setup exits early.
        CONSOLE_DIR.mkdir(parents=True, exist_ok=True)
        with (CONSOLE_DIR / "bootstrap.lock").open("a+b") as lock:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX)
            if ready.is_file() and python.is_file():
                return python
            if venv.is_symlink():
                raise OSError("console venv path is a symlink")

            # A partial install never receives the marker. Rebuild it on retry.
            print("guild-console: creating venv and installing pinned dependencies…")
            subprocess.run([sys.executable, "-I", "-m", "venv", "--clear", str(venv)], check=True)
            subprocess.run(
                [str(python), "-I", "-m", "pip", "--disable-pip-version-check", "install", "--quiet",
                 "--require-hashes", "--only-binary=:all:", "-r", str(requirements)],
                check=True,
            )
            ready.touch()
    except (subprocess.CalledProcessError, OSError) as exc:
        die(f"could not provision the pinned console venv ({exc}). Check Python venv and pip, then retry.")
    return python


def free_port(preferred: int) -> int:
    for port in range(preferred, preferred + 40):
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", port)) != 0:
                return port
    die(f"no free port in {preferred}-{preferred + 39}")
    return 0


def pack_root() -> Path:
    """Where the Guild pack lives, for the SDK's `plugins` option."""
    if (PACK_ROOT / ".claude-plugin" / "plugin.json").is_file():
        return PACK_ROOT
    for candidate in sorted(Path.home().glob(".claude/plugins/**/laravel-team")):
        if (candidate / ".claude-plugin" / "plugin.json").is_file():
            return candidate
    return PACK_ROOT


def sdk_client_factory(options: dict):
    """Wrap ClaudeSDKClient so the engine speaks dicts and never imports the SDK."""
    from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient
    from claude_agent_sdk.types import (
        HookMatcher,
        PermissionResultAllow,
        PermissionResultDeny,
    )

    engine_callback = options.pop("can_use_tool")
    pre_tool_use = options.pop("pre_tool_use")

    async def can_use_tool(tool_name, input_data, context):
        decision = await engine_callback(tool_name, input_data, context)
        if decision.get("behavior") != "allow":
            return PermissionResultDeny(message=decision.get("message") or "Denied by the user.")
        # Allow MUST echo updated_input — an omitted one was rejected outright
        # before Claude Code v2.1.207.
        if decision.get("persist") == "localSettings":
            persist = [
                suggestion
                for suggestion in (getattr(context, "suggestions", None) or [])
                if getattr(suggestion, "destination", None) == "localSettings"
            ]
            if persist:
                return PermissionResultAllow(
                    updated_input=decision["updated_input"], updated_permissions=persist
                )
        return PermissionResultAllow(updated_input=decision["updated_input"])

    sdk_options = ClaudeAgentOptions(
        cwd=options["cwd"],
        permission_mode=options["permission_mode"],
        setting_sources=["user", "project", "local"],
        system_prompt={"type": "preset", "preset": "claude_code", "append": options["system_prompt"]},
        can_use_tool=can_use_tool,
        plugins=[{"type": "local", "path": str(pack_root())}],
        # The console's whole promise is that in `default` mode every call not
        # pre-approved by settings reaches the browser. SandboxSettings'
        # autoAllowBashIfSandboxed defaults to True, which auto-decides
        # sandboxed Bash calls inside the CLI: can_use_tool is never invoked, so
        # no `prompt` event is emitted and nobody is asked. Containment is not
        # the issue (hooks outrank every permission mode and still fire) —
        # visibility is. False makes the documented guarantee true. Pinned by
        # tests/guardrails.test.sh so the SDK default cannot flip it back.
        sandbox={"autoAllowBashIfSandboxed": False},
        # The other half of the same promise, and the half no setting can fix:
        # read-only Bash (`READ_ONLY_AUTO_ALLOW_REASON`) is allowed before
        # can_use_tool runs, so `echo hello` was never shown to the browser. A
        # PreToolUse hook is the only layer that sees every call -- the SDK's own
        # shadowing warning says so. One matcher over all tools, with the policy
        # in engine._make_pre_tool_use, so it stays testable without the SDK.
        # Pinned by tests/guardrails.test.sh so a refactor cannot drop the gate.
        hooks={"PreToolUse": [HookMatcher(hooks=[pre_tool_use])]},
        **({"model": options["model"]} if options.get("model") else {}),
    )
    return ClaudeSDKClient(options=sdk_options)


def main() -> int:
    if sys.version_info < MIN_PYTHON:
        die(f"python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+ required, found {sys.version.split()[0]}")

    parser = argparse.ArgumentParser(prog="guild-console")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument("--in-venv", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if not args.in_venv:
        python = ensure_venv()
        # -u is not inherited: this builds a fresh argv, so a `python3 -u
        # serve.py` invocation would re-exec WITHOUT it and the startup banner
        # (which carries the token) would sit in a fully-buffered pipe whenever
        # stdout is not a tty -- which is exactly how /console starts it.
        os.execv(str(python), [str(python), "-u", str(Path(__file__).resolve()),
                               "--port", str(args.port),
                               *(["--no-open"] if args.no_open else []), "--in-venv"])

    try:
        import claude_agent_sdk  # noqa: F401
    except ImportError:
        die("claude-agent-sdk could not be imported. Remove the .ready marker from "
            f"{Path(sys.prefix)} and rerun to rebuild the console venv.")

    sys.path.insert(0, str(HERE))
    from engine import RunManager
    from server import make_server

    # Subagent text and thinking blocks, at every nesting depth — without this
    # the board can show that a subagent ran but not what it did.
    os.environ.setdefault("CLAUDE_CODE_FORWARD_SUBAGENT_TEXT", "1")

    dist = HERE / "dist"
    if not (dist / "index.html").is_file():
        die(f"console bundle missing at {dist}/index.html — "
            "run: cd console-ui && npm ci && npm run build")

    token = secrets.token_urlsafe(24)
    port = free_port(args.port)
    manager = RunManager(ROOT, sdk_client_factory)
    httpd = make_server("127.0.0.1", port, token, manager, pack_root(), dist, kernel_root=ROOT)
    url = f"http://127.0.0.1:{port}/?token={token}"

    def _watch_loop():
        while True:
            httpd.tick_watches()
            time.sleep(60)

    threading.Thread(target=_watch_loop, daemon=True).start()

    print(f"guild-console: serving {ROOT}")
    print(f"guild-console: {url}")
    print("guild-console: stop with Ctrl-C")
    if not args.no_open:
        threading.Timer(0.4, webbrowser.open, args=(url,)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nguild-console: shutting down")
    finally:
        httpd.shutdown()
        manager.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

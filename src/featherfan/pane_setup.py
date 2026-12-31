"""Local operator provisioning. Never infer a Rex session or tab from focus."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
SESSION = re.compile(r"session:" + UUID)
WINDOW = re.compile(r"window:" + UUID)
BLOCK = re.compile(r"block:" + UUID)
AGENT_RE = re.compile(r"[a-z][a-z0-9_.+\-]{0,31}")
# Same exclusion as Chuanmen. A shell is never a takeover agent.
SHELLS = {
    "sh", "bash", "zsh", "dash", "fish", "ksh", "tcsh", "csh", "nu", "pwsh", "cmd",
    "ssh", "login",
}
# Binaries whose names differ from the agent Chuanmen stores.
BINARY_AGENTS = {
    "codex": "codex",
    "codex-aarch64-apple-darwin": "codex",
    "codex-x86_64-unknown-linux-musl": "codex",
    "codex-aarch64-unknown-linux-musl": "codex",
    "codex-x86_64-apple-darwin": "codex",
    "grok": "grok",
    "grok-build": "grok",
    "grok-cli": "grok",
    "pi": "pi",
    "pi.js": "pi",
    "pi-coding-agent": "pi",
    "pi-agent": "pi",
    "antigravity": "antigravity",
    "agy": "antigravity",
}
LAUNCH_BINARIES = {"antigravity": "agy"}
TERMINAL = "com.superlogical.terminal."


def scope(session, window):
    if not SESSION.fullmatch(session or "") or not WINDOW.fullmatch(window or ""):
        raise ValueError("provide the exact authorized Rex --session and --window IDs")
    return ["--session", session, "--window", window]


def rex(*args, stdin=None):
    binary = shutil.which(os.environ.get("REX_BIN_PATH") or "rex")
    if not binary:
        raise ValueError("Rex CLI is not installed")
    return subprocess.run(
        [binary, "--autostart=false", *args],
        input=stdin,
        stdin=subprocess.DEVNULL if stdin is None else None,
        encoding="utf-8",
        capture_output=True,
        errors="replace",
        timeout=15,
        check=True,
    ).stdout


def listed_ids(pattern, *args):
    try:
        output = rex(*args)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("could not list Rex sessions") from exc
    items = output.splitlines()
    if any(not pattern.fullmatch(item) for item in items) or len(set(items)) != len(items):
        raise ValueError("Rex did not return exact session IDs")
    return items


def list_session_ids():
    return listed_ids(SESSION, "session", "ls", "--quiet", "--short=false")


def list_windows(session):
    if not SESSION.fullmatch(session or ""):
        raise ValueError("provide the exact authorized Rex --session ID")
    try:
        output = rex("window", "ls", "--session", session, "--quiet", "--short=false")
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("could not inspect a Rex session") from exc
    windows = output.splitlines()
    if any(not WINDOW.fullmatch(window) for window in windows) or len(set(windows)) != len(windows):
        raise ValueError("could not inspect a Rex session")
    return windows


def list_panes(session, window):
    scoped = scope(session, window)
    try:
        output = rex("block", "ls", *scoped, "--quiet", "--short=false")
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("could not list panes in the specified Rex session and window") from exc
    panes = output.splitlines()
    if any(not BLOCK.fullmatch(pane) for pane in panes) or len(set(panes)) != len(panes):
        raise ValueError("Rex did not return a list of exact block IDs")
    return panes


def basename(value):
    if not isinstance(value, str):
        return ""
    return os.path.basename(value).removesuffix(".exe").lstrip("-").lower()


def valid_agent(value):
    return isinstance(value, str) and bool(AGENT_RE.fullmatch(value)) and value not in SHELLS


def terminal_call(session, pane, method):
    try:
        raw = rex("api", "call", "-s", session, TERMINAL + method, "-",
                  stdin=json.dumps({"session_id": session, "block_id": pane}))
        value = json.loads(raw)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise ValueError("could not inspect a Rex session") from exc
    if not isinstance(value, dict) or value.get("error"):
        raise ValueError("could not inspect a Rex session")
    return value


def agent_name(session, pane):
    """Return the agent name for a live non-shell pane, or None."""
    process = terminal_call(session, pane, "process")
    foreground = process.get("foreground")
    if not isinstance(foreground, dict) or process.get("last_exit") is not None:
        return None
    if type(foreground.get("pid")) is not int or foreground["pid"] <= 0:
        return None
    names = [basename(foreground.get(key)) for key in ("argv0", "name", "path")]
    if any(name in SHELLS for name in names):
        return None
    status = terminal_call(session, pane, "program_status")
    records = status.get("records")
    if records is None and "records" in status:
        records = []
    if not isinstance(records, list) or any(not isinstance(record, dict) for record in records):
        raise ValueError("could not inspect a Rex session")
    root = next((record for record in records if not record.get("id")), {})
    owner = root.get("owner")
    if isinstance(owner, dict) and owner.get("pid") == foreground.get("pid"):
        app = root.get("effective_app") or root.get("app")
        if valid_agent(app):
            return app
    for name in names:
        canonical = BINARY_AGENTS.get(name)
        if canonical and valid_agent(canonical):
            return canonical
    for name in names:
        if valid_agent(name):
            return name
    return None


def session_agents(session):
    """Live non-shell agents in one session, as (pane, agent) pairs. Pane IDs stay internal."""
    found = []
    for window in list_windows(session):
        for pane in list_panes(session, window):
            name = agent_name(session, pane)
            if name:
                found.append((pane, name))
    return found


def list_takeover_sessions():
    sessions = []
    for session in list_session_ids():
        names = [name for _, name in session_agents(session)]
        if names:
            sessions.append({"session": session, "agents": names})
    return sessions


def bind_session(session, agent):
    found = session_agents(session)
    names = [name for _, name in found]
    selected = found if agent is None and len(found) == 1 else [
        item for item in found if agent is not None and item[1] == agent
    ]
    if len(selected) != 1:
        if not names:
            raise ValueError("Rex session has no live non-shell agent")
        raise ValueError("Rex session agents: " + ", ".join(names))
    return selected[0]


def prompt(panes, source, output):
    if not panes:
        raise ValueError("no selectable panes in the authorized window")
    for i, pane in enumerate(panes, 1):
        print(f"{i}. {pane}", file=output)
    print("Choose a pane number (blank cancels): ", end="", file=output, flush=True)
    reply = source.readline().strip()
    selected = {str(i): pane for i, pane in enumerate(panes, 1)}.get(reply)
    if selected is None:
        raise ValueError("no pane selected; no profile was written")
    return selected


def choose_pane(session, window):
    panes = [pane for pane in list_panes(session, window) if pane != os.environ.get("REX_BLOCK")]
    try:
        with open("/dev/tty", encoding="utf-8") as source, open("/dev/tty", "w", encoding="utf-8") as output:
            pane = prompt(panes, source, output)
    except OSError as exc:
        raise ValueError("pane selection needs a terminal; use featherfan panes and configure --pane instead") from exc
    if pane not in list_panes(session, window):
        raise ValueError("chosen pane is no longer in the authorized window")
    return pane


def launch_binary(agent):
    if not valid_agent(agent):
        if agent in SHELLS:
            raise ValueError("shells cannot be created as Rex agents")
        raise ValueError("invalid Rex agent name")
    binary_name = LAUNCH_BINARIES.get(agent, agent)
    agent_bin = shutil.which(binary_name)
    if not agent_bin:
        raise ValueError(f"{agent} is not installed or not on PATH")
    return os.path.abspath(agent_bin)


def validate_create_pane(session, window, anchor, directory, agent):
    scoped = scope(session, window)
    if not BLOCK.fullmatch(anchor or ""):
        raise ValueError("--create-pane requires an exact --anchor block ID")
    if directory is None or not directory.is_absolute() or not directory.is_dir():
        raise ValueError("--create-pane requires an existing absolute --cwd")
    agent_bin = launch_binary(agent)
    return scoped, agent_bin


def create_pane(session, window, anchor, directory, agent):
    scoped, agent_bin = validate_create_pane(session, window, anchor, directory, agent)
    before = set(list_panes(session, window))
    if anchor not in before:
        raise ValueError("anchor is not in the authorized window")
    try:
        result = json.loads(rex("split", *scoped, "--block", anchor, "--cwd", str(directory),
                                "--focus=false", "--shell=none", "--json", "--", agent_bin))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ValueError("Rex creation is unconfirmed; inspect the authorized window before retrying") from exc
    ids = result.get("block_ids") if isinstance(result, dict) else None
    if (not isinstance(ids, list) or len(ids) != 1 or not isinstance(ids[0], str)
            or not BLOCK.fullmatch(ids[0]) or ids[0] in before):
        raise ValueError("Rex did not confirm one new block; inspect the authorized window before retrying")
    try:
        in_window = ids[0] in list_panes(session, window)
    except ValueError:
        in_window = False
    if not in_window:
        raise ValueError(f"Rex returned {ids[0]}, but it was not confirmed in the authorized window; inspect before retrying")
    return ids[0]

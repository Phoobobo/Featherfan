"""Local operator provisioning. Never infer a Rex session or tab from focus."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
BLOCK = re.compile(r"block:" + UUID)


def scope(session, window):
    if not re.fullmatch(r"session:" + UUID, session or "") or not re.fullmatch(r"window:" + UUID, window or ""):
        raise ValueError("provide the exact authorized Rex --session and --window IDs")
    return ["--session", session, "--window", window]


def rex(*args):
    binary = shutil.which(os.environ.get("REX_BIN_PATH") or "rex")
    if not binary:
        raise ValueError("Rex CLI is not installed")
    return subprocess.run([binary, "--autostart=false", *args], stdin=subprocess.DEVNULL,
                          encoding="utf-8", capture_output=True,
                          errors="replace", timeout=15, check=True).stdout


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


def validate_create_pane(session, window, anchor, directory, agent):
    scoped = scope(session, window)
    if not BLOCK.fullmatch(anchor or ""):
        raise ValueError("--create-pane requires an exact --anchor block ID")
    if directory is None or not directory.is_absolute() or not directory.is_dir():
        raise ValueError("--create-pane requires an existing absolute --cwd")
    if agent not in {"codex", "grok", "pi"}:
        raise ValueError("Rex creation supports --agent codex, grok or pi")
    agent_bin = shutil.which(agent)
    if not agent_bin:
        raise ValueError(f"{agent} is not installed or not on PATH")
    return scoped, agent_bin


def create_pane(session, window, anchor, directory, agent):
    scoped, agent_bin = validate_create_pane(session, window, anchor, directory, agent)
    before = set(list_panes(session, window))
    if anchor not in before:
        raise ValueError("anchor is not in the authorized window")
    try:
        result = json.loads(rex("split", *scoped, "--block", anchor, "--cwd", str(directory),
                                "--focus=false", "--shell=none", "--json", "--", os.path.abspath(agent_bin)))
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

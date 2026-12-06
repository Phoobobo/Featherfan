"""Chuanmen's JSON CLI and explicit-pane adapters."""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from .bac.peer import (
    AGENT_IDENTITIES,
    HC_ID_RE,
    GrokEditor,
    PeerError,
    backend_command,
    dialog_visible,
    grok_editor,
    json_object,
    line_count,
    matches_app,
    matches_process,
    non_shell_foreground,
    readiness,
    run_backend,
    state_word,
    tail_lines,
    valid_agent,
    validate_prompt,
)

ALIAS_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,39}")
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
PANE_IDS = {
    "rex": re.compile(r"block:" + UUID),
    "hc": HC_ID_RE,
    "herdr": re.compile(r"w[0-9A-HJKMNP-TV-Z]+:p[0-9A-HJKMNP-TV-Z]+"),
}
REX_SESSION = re.compile(r"session:" + UUID)
TERMINAL = "com.superlogical.terminal."
# Rex's VT formatter uses CRLF for physical rows. SGR and the OSC sequences
# for palette, colors, and hyperlinks have no effect on the cell positions.
REX_VT_STYLES = re.compile(
    r"\x1b\[[0-9:;]*m|\x1b\](?:4|8|10|11|12);[^\x00-\x1f\x7f]*(?:\x07|\x1b\\)"
)
REX_VT_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
COMMANDS = [
    "chuanmen send ALIAS TEXT",
    "chuanmen read ALIAS [--lines N]",
    "chuanmen status ALIAS",
    "chuanmen targets",
    "chuanmen help",
]


@dataclass(frozen=True)
class Target:
    alias: str
    backend: str
    pane: str
    agent: str
    session: str | None

    def address(self) -> dict:
        return {"target": self.alias, "backend": self.backend, "pane_id": self.pane}


def unique_fields(pairs: list[tuple]) -> dict:
    result: dict = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate field")
        result[key] = value
    return result


def config() -> dict[str, Target]:
    path = Path(os.environ.get("FEATHERFAN_PANES", ""))
    if not path.is_absolute():
        raise PeerError(
            "invalid_config", "FEATHERFAN_PANES must name an absolute JSON file"
        )
    try:
        if not path.is_file():
            raise OSError("not a regular file")
        with path.open(encoding="utf-8") as file:
            source = file.read(131073)
        if len(source) > 131072:
            raise ValueError("configuration exceeds 131072 characters")
        data = json.loads(source, object_pairs_hook=unique_fields)
    except (OSError, ValueError, RecursionError) as exc:
        raise PeerError(
            "invalid_config",
            "FEATHERFAN_PANES must be a readable, unique-key JSON file",
        ) from exc
    if (
        not isinstance(data, dict)
        or data.keys() != {"targets"}
        or not isinstance(data["targets"], dict)
    ):
        raise PeerError(
            "invalid_config", 'pane configuration must contain a "targets" object'
        )
    targets = {}
    for alias, fields in data["targets"].items():
        if not ALIAS_RE.fullmatch(alias) or not isinstance(fields, dict):
            raise PeerError(
                "invalid_config",
                "pane configuration contains an invalid alias or target",
            )
        backend = fields.get("backend")
        pane = fields.get("pane")
        agent = fields.get("agent", "codex")
        session = fields.get("session")
        if not isinstance(backend, str) or backend not in PANE_IDS:
            raise PeerError(
                "invalid_config", f"target {alias} has an unsupported backend"
            )
        if (
            not isinstance(pane, str)
            or not PANE_IDS[backend].fullmatch(pane)
            or not valid_agent(agent)
        ):
            raise PeerError(
                "invalid_config",
                f"target {alias} needs an exact pane ID and valid agent",
            )
        allowed = {"backend", "pane", "agent"}
        if backend == "rex":
            allowed.add("session")
            if not isinstance(session, str) or not REX_SESSION.fullmatch(session):
                raise PeerError(
                    "invalid_config", f"target {alias} needs an exact Rex session ID"
                )
        if fields.keys() - allowed:
            raise PeerError(
                "invalid_config", f"target {alias} contains unsupported fields"
            )
        targets[alias] = Target(alias, backend, pane, agent, session)
    return targets


def rex_api(target: Target, method: str, args: dict | None = None) -> dict:
    rex = backend_command("REX_BIN_PATH", "rex")
    body = {"session_id": target.session, "block_id": target.pane}
    if args is not None:
        body["args"] = args
    assert target.session is not None
    output = run_backend(
        [
            rex,
            "--autostart=false",
            "api",
            "call",
            "-s",
            target.session,
            TERMINAL + method,
            "-",
        ],
        "rex " + method,
        stdin=json.dumps(body),
    )
    result = json_object(output, "rex " + method)
    if result.get("error"):
        raise PeerError("backend_failed", "Rex rejected the operation")
    return result


def rex_identity(target: Target) -> tuple[dict, str, bool]:
    process = rex_api(target, "process")
    foreground = process.get("foreground")
    if not isinstance(foreground, dict) or process.get("last_exit") is not None:
        raise PeerError(
            "target_unavailable", "Rex did not return a live foreground process"
        )

    response = rex_api(target, "program_status")
    records = response.get("records")
    # Rex omits the root's ID. A done record can outlive its process, so bind to its current owner.
    if records is None and "records" in response:
        records = []
    if not isinstance(records, list) or any(
        not isinstance(record, dict) for record in records
    ):
        raise PeerError("invalid_response", "Rex returned invalid status records")
    root = next((record for record in records if not record.get("id")), {})
    owner = root.get("owner")
    reported = (
        isinstance(owner, dict)
        and owner.get("pid") == foreground.get("pid")
        and matches_app(root.get("effective_app") or root.get("app"), target.agent)
    )
    # Status app plus the owning pid is enough. argv0 may differ, as with
    # app antigravity and the agy binary. Shells never qualify.
    if not matches_process(foreground, target.agent, reported=reported) and not (
        reported and non_shell_foreground(foreground)
    ):
        raise PeerError(
            "agent_mismatch", "Rex could not confirm the configured foreground agent"
        )
    state = state_word(root.get("state")) if reported else "unknown"
    if reported and any(
        record.get("id")
        and matches_app(record.get("effective_app") or record.get("app"), target.agent)
        and isinstance(record.get("owner"), dict)
        and record["owner"].get("pid") == foreground.get("pid")
        and record.get("state") == "blocked"
        for record in records
    ):
        state = "blocked"
    return foreground, state, reported


def rex_capture(target: Target, *, vt: bool = False) -> str:
    rex = backend_command("REX_BIN_PATH", "rex")
    assert target.session is not None
    return run_backend(
        [
            rex,
            "--autostart=false",
            "capture",
            "-s",
            target.session,
            "-b",
            target.pane,
            *(["--format", "vt"] if vt else ["--trim"]),
        ],
        "rex capture",
        preserve_newlines=vt,
    )


def rex_grok_screen(target: Target) -> tuple[str, dict]:
    size = rex_api(target, "size")
    rows = size.get("rows")
    columns = size.get("columns")
    if type(rows) is not int or rows < 1 or type(columns) is not int or columns < 1:
        raise PeerError("invalid_response", "Rex did not return a valid screen size")
    capture = rex_capture(target, vt=True)
    # Only a standalone LF is added by the CLI. A final CRLF still starts
    # another physical row. Plain capture removes blank rows at the end.
    if capture.endswith("\n") and not capture.endswith("\r\n"):
        capture = capture[:-1]
    physical = capture.split("\r\n")
    screen = [REX_VT_STYLES.sub("", row) for row in physical[-rows:]]
    if (
        len(physical) < rows
        or any(REX_VT_CONTROL.search(row) for row in screen)
        or rex_api(target, "size") != size
    ):
        raise PeerError("target_not_ready", "Rex could not confirm the visible screen")
    return "\n".join(screen) + "\n", size


def rex_raw_input(target: Target) -> bool:
    mode = rex_api(target, "input_mode")
    return mode.get("canonical") is False and mode.get("echo") is False


def rex_write(target: Target, text: str) -> None:
    queued = rex_api(target, "write", {"data": text})
    if queued.get("bytes_written") != len(text.encode("utf-8")):
        raise PeerError(
            "submission_unconfirmed", "Rex did not confirm it queued all prompt bytes"
        )


def interactive_readiness(
    state: str, screen: str, agent: str, editor: GrokEditor | None
) -> dict:
    if agent != "grok":
        return readiness(state, screen, agent)
    if state not in {"working", "blocked", "error"} and dialog_visible(screen, agent=agent):
        state = "blocked"
    return {
        "state": state,
        "ready": state in {"idle", "done"} and editor is not None and editor.empty,
    }


def check_interactive_prompt(text: str, agent: str) -> None:
    if agent == "grok" and text != text.strip():
        raise PeerError("unsafe_prompt", "Grok prompt edge whitespace cannot be verified")


def rex_reply(target: Target, action: str, text: str | None, lines: int) -> dict:
    foreground, state, reported = rex_identity(target)
    if action == "read":
        screen = rex_capture(target)
        # The CLI capture can resolve block IDs after a pane moves. Return only exact-scope reads.
        rex_api(target, "process")
        return {"text": tail_lines(screen, lines)}
    if target.agent == "grok":
        screen, size = rex_grok_screen(target)
        editor = grok_editor(screen)
    else:
        screen, size, editor = rex_capture(target), None, None
    status = interactive_readiness(state, screen, target.agent, editor)
    if status["ready"]:
        status["ready"] = rex_raw_input(target)
    if action == "status":
        return status
    if not status["ready"]:
        raise PeerError(
            "target_not_ready", f"the configured Rex agent is {status['state']}"
        )
    assert text is not None
    check_interactive_prompt(text, target.agent)
    rex_write(target, text)
    try:
        next_foreground, next_state, _ = rex_identity(target)
        if (
            next_foreground["pid"] != foreground["pid"]
            or next_state in {"working", "blocked", "error"}
            or (reported and next_state not in {"idle", "done"})
        ):
            raise PeerError(
                "submission_unconfirmed", "Rex input changed after the prompt was typed"
            )
        if target.agent == "grok":
            after_typing, after_size = rex_grok_screen(target)
        else:
            after_typing, after_size = rex_capture(target), None
        if (
            after_size != size
            or dialog_visible(
                after_typing,
                agent=target.agent,
                typed_prompt=text,
                previous_grok_editor=editor,
            )
            or not rex_raw_input(target)
        ):
            raise PeerError(
                "submission_unconfirmed", "Rex input changed after the prompt was typed"
            )
        rex_write(target, "\r")
    except PeerError as exc:
        raise PeerError(
            "submission_unconfirmed",
            "the prompt was typed but submission could not be confirmed",
        ) from exc
    return {}


def herdr_json(herdr: str, argv: list[str], field: str) -> dict:
    name = "herdr " + " ".join(argv[:2])
    response = json_object(run_backend([herdr, *argv], name), name)
    payload = response.get("result")
    if (
        response.get("error")
        or not isinstance(payload, dict)
        or not isinstance(payload.get(field), dict)
    ):
        raise PeerError("invalid_response", "Herdr returned an unexpected response")
    return payload[field]


def herdr_identity(herdr: str, target: Target) -> tuple[int, str]:
    info = herdr_json(herdr, ["agent", "get", target.pane], "agent")
    if info.get("pane_id") != target.pane or info.get("agent") != target.agent:
        raise PeerError(
            "agent_mismatch",
            "Herdr could not confirm the configured agent in the exact pane",
        )
    process = herdr_json(herdr, ["pane", "process-info", "--pane", target.pane], "process_info")
    if process.get("pane_id") != target.pane:
        raise PeerError("target_unavailable", "Herdr did not return the exact pane")
    foreground = process.get("foreground_processes")
    if isinstance(foreground, list):
        for member in foreground:
            if matches_process(
                member, target.agent, reported=target.agent in AGENT_IDENTITIES
            ):
                return member["pid"], state_word(info.get("agent_status"))
    raise PeerError(
        "agent_mismatch", "Herdr could not confirm the configured foreground agent"
    )


def herdr_screen(herdr: str, target: Target, action: str, lines: int) -> str:
    if action == "read":
        options = ["--source", "recent-unwrapped", "--lines", str(lines)]
    elif target.agent == "grok":
        # The detection source uses the active screen height even if the user
        # has scrolled the UI back into history.
        options = ["--source", "detection"]
    else:
        options = ["--source", "visible", "--lines", str(lines)]
    return run_backend([herdr, "pane", "read", target.pane, *options], "herdr read")


def herdr_reply(target: Target, action: str, text: str | None, lines: int) -> dict:
    herdr = backend_command("HERDR_BIN_PATH", "herdr")
    pid, state = herdr_identity(herdr, target)
    screen = herdr_screen(herdr, target, action, lines)
    if action == "read":
        return {"text": tail_lines(screen, lines)}
    editor = grok_editor(screen) if target.agent == "grok" else None
    status = interactive_readiness(state, screen, target.agent, editor)
    if action == "status":
        return status
    if not status["ready"]:
        raise PeerError(
            "target_not_ready", f"the configured Herdr agent is {status['state']}"
        )
    assert text is not None
    check_interactive_prompt(text, target.agent)
    run_backend([herdr, "pane", "send-text", target.pane, text], "herdr send-text")
    try:
        next_pid, next_state = herdr_identity(herdr, target)
        after_typing = herdr_screen(herdr, target, "send", lines)
        if (
            next_pid != pid
            or next_state in {"working", "blocked", "error"}
            or (target.agent == "grok" and next_state not in {"idle", "done"})
            or dialog_visible(
                after_typing,
                agent=target.agent,
                typed_prompt=text,
                previous_grok_editor=editor,
            )
        ):
            raise PeerError(
                "submission_unconfirmed",
                "Herdr input changed after the prompt was typed",
            )
        run_backend(
            [herdr, "pane", "send-keys", target.pane, "enter"], "herdr send-keys"
        )
    except PeerError as exc:
        raise PeerError(
            "submission_unconfirmed",
            "the prompt was typed but submission could not be confirmed",
        ) from exc
    return {}


def bac_reply(target: Target, action: str, text: str | None, lines: int) -> dict:
    bac = Path(__file__).parent / "bac" / "bin" / "bac"
    argv = ["/bin/sh", str(bac), "peer", action, target.pane, target.agent]
    if action in {"send", "read"}:
        argv.append(text if text is not None else str(lines))
    env = dict(os.environ, CHUANMEN_PYTHON=sys.executable)
    # Capture the BAC JSON on failure as well as success so its refusal code survives.
    output = run_backend(argv, "bac peer", env=env, check=False, timeout=75)
    response = json_object(output, "bac peer")
    if response.get("backend") != "hc" or response.get("pane_id") != target.pane:
        raise PeerError("invalid_response", "bac peer returned an unexpected pane")
    if response.get("ok") is True:
        return {
            key: response[key] for key in ("state", "ready", "text") if key in response
        }
    error = response.get("error")
    if (
        isinstance(error, dict)
        and isinstance(error.get("code"), str)
        and isinstance(error.get("message"), str)
    ):
        raise PeerError(error["code"], error["message"])
    raise PeerError("backend_failed", "bac peer rejected the operation")


def parse_action(action: str, args: list[str]) -> tuple[str, str | None, int, dict]:
    if args[:1] == ["--"]:
        args = args[1:]
    if not args or not ALIAS_RE.fullmatch(args[0]):
        raise PeerError("usage", f"chuanmen {action} needs a valid target alias")
    alias, *args = args
    text = None
    lines = 80
    if action == "send":
        if not args:
            raise PeerError("usage", "chuanmen send needs one literal prompt argument")
        text, *args = args
    allowed = {"--expect-backend", "--expect-pane"}
    if action == "read":
        allowed.add("--lines")
    options: dict[str, str] = {}
    while args:
        if len(args) < 2 or args[0] not in allowed or args[0] in options:
            raise PeerError("usage", f"invalid options for chuanmen {action}")
        key, value, *args = args
        options[key] = value
    if "--lines" in options:
        lines = line_count(options.pop("--lines"))
    if options and set(options) != {"--expect-backend", "--expect-pane"}:
        raise PeerError("usage", "use --expect-backend and --expect-pane together")
    return alias, text, lines, options


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    action = args.pop(0) if args else "help"
    address: dict = {"target": None, "backend": None, "pane_id": None}
    try:
        if action in {"help", "-h", "--help"} and not args:
            result = {"commands": COMMANDS, "config_env": "FEATHERFAN_PANES"}
        elif action == "targets" and not args:
            targets = config()
            result = {
                "targets": [targets[alias].address() for alias in sorted(targets)]
            }
        elif action in {"send", "read", "status"}:
            alias, text, lines, expected = parse_action(action, args)
            address["target"] = alias
            target = config().get(alias)
            if target is None:
                raise PeerError(
                    "unknown_target", "target alias is absent from FEATHERFAN_PANES"
                )
            address = target.address()
            if expected and (
                target.backend != expected["--expect-backend"]
                or target.pane != expected["--expect-pane"]
            ):
                raise PeerError(
                    "target_changed",
                    "the target no longer has the expected backend and pane",
                )
            if text is not None:
                caller_variable = {
                    "rex": "REX_BLOCK",
                    "hc": "HC_TERMINAL_ID",
                    "herdr": "HERDR_PANE_ID",
                }
                if os.environ.get(caller_variable[target.backend]) == target.pane:
                    raise PeerError("self_target", "send requires a peer pane")
                validate_prompt(text)
            adapter = {"hc": bac_reply, "herdr": herdr_reply, "rex": rex_reply}[
                target.backend
            ]
            result = adapter(target, action, text, lines)
        else:
            raise PeerError("usage", "use chuanmen help for available commands")
        response = {"ok": True, **address, **result}
    except PeerError as exc:
        response = {
            "ok": False,
            **address,
            "error": {"code": exc.code, "message": str(exc)},
        }
    print(json.dumps(response))
    return 0 if response["ok"] else 1

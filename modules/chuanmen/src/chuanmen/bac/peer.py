"""Stateless, explicit hc peer transport invoked by the bundled bac."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

AGENT_RE = re.compile(r"[a-z][a-z0-9_.+\-]{0,31}")
HC_ID_RE = re.compile(r"t[0-9a-z]{1,15}")
STATES = {"idle", "done", "working", "blocked", "error"}
SHELLS = {
    "sh",
    "bash",
    "zsh",
    "dash",
    "fish",
    "ksh",
    "tcsh",
    "csh",
    "nu",
    "pwsh",
    "cmd",
}


def wrapped_pattern(pattern: str) -> re.Pattern[str]:
    # Letter runs in these patterns are literal UI text. A screen row can break
    # between letters as well as between words, without changing the prompt.
    return re.compile(
        re.sub(
            r"(?<=[a-z])(?=[a-z])",
            lambda _: r"(?:[ \t]*\n[ \t]*)?",
            pattern.replace(" ", r"\s+"),
        ),
        re.IGNORECASE | re.MULTILINE,
    )


DIALOG = wrapped_pattern(
    r"hooks? needs? review|t trust all|continue without trusting|"
    r"trust this folder\?|do you trust the (?:contents of this directory|files in this folder)\?|"
    r"enter(?::| )(?:submit|confirm|continue|(?:to )?select|accept)|"
    r"(?:to answer|\? [0-9]+ questions?)\s*$|"
    r"(?:allow|approve) (?:this|once|always)|"
    r"\b(?:opt in|opt out|help improve grok)\b|"
    r"\b(?:up/down to navigate|enter to select|select a model)\b"
)
CODEX_EMPTY_COMPOSERS = {"", "Ask Codex to do anything", "Ask a follow-up question"}
CODEX_CONTEXT = (
    r"(?:Context [0-9]{1,3}% used|[0-9]{1,3}% (?:context )?left)"
    r"(?: · [0-9.]+[kmb]? in · [0-9.]+[kmb]? out)?"
)
CODEX_MODEL_PATH = (
    r"(?:gpt-|codex-|o[0-9])[a-z0-9_.-]+"
    r"(?: (?:minimal|low|medium|high|xhigh|max|ultra))? · [/~][^·]+?"
)
CODEX_MODEL_FOOTER = re.compile(CODEX_MODEL_PATH, re.IGNORECASE)
CODEX_FOOTER = re.compile(
    rf"(?:{CODEX_CONTEXT}|{CODEX_MODEL_PATH} · {CODEX_CONTEXT}|"
    rf"(?:← for agents · )?\? for shortcuts(?:(?:  +| · ){CODEX_CONTEXT})?)",
    re.IGNORECASE,
)
GROK_SHORTCUTS = re.compile(r"(?:^|\s)ctrl\+[.x]:shortcuts(?:\s|$)", re.IGNORECASE)
GROK_MINIMAL_STATUS = re.compile(r"minimal · (?:.* · )?/help", re.IGNORECASE)
GROK_MINIMAL_INFO = re.compile(
    r"(?:^| · )(?:ctrl\+o transcript|/transcript)$", re.IGNORECASE
)
GROK_BOX_TOP = re.compile(r"╭─+.*╮")
GROK_BOX_BOTTOM = re.compile(r"╰─+.*╯")
GROK_PERMISSION = wrapped_pattern(r"yes, proceed[^\0]{0,1024}?no, reject")
PI_USAGE = re.compile(r"(?:[0-9]+(?:\.[0-9]+)?%|\?)/[0-9]+")
PI_BORDER = re.compile(r"─+")
PI_BUSY = re.compile(
    r"(?:working|thinking|running|retrying|compacting)(?:\.{2,}|…)|esc to (?:interrupt|cancel)",
    re.IGNORECASE,
)
AGENT_IDENTITIES = {
    "codex": {
        "codex",
        "codex-aarch64-apple-darwin",
        "codex-x86_64-unknown-linux-musl",
        "codex-aarch64-unknown-linux-musl",
        "codex-x86_64-apple-darwin",
    },
    "grok": {"grok", "grok-build", "grok-cli"},
    "pi": {"pi", "pi.js", "pi-coding-agent", "pi-agent"},
}


class PeerError(Exception):
    """An error safe to return to the caller without subprocess output."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def run_backend(
    argv: list[str],
    name: str,
    *,
    stdin: str | None = None,
    env: dict[str, str] | None = None,
    check: bool = True,
    timeout: int = 20,
) -> str:
    try:
        result = subprocess.run(
            argv,
            input=stdin,
            stdin=subprocess.DEVNULL if stdin is None else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            env=env,
        )
    except (FileNotFoundError, PermissionError) as exc:
        raise PeerError("backend_unavailable", f"{name} is unavailable") from exc
    except subprocess.TimeoutExpired as exc:
        raise PeerError(
            "backend_timeout", f"{name} did not respond within {timeout} seconds"
        ) from exc
    except (OSError, ValueError) as exc:
        raise PeerError("backend_unavailable", f"{name} could not be run") from exc
    if check and result.returncode:
        raise PeerError("backend_failed", f"{name} rejected the operation")
    return result.stdout


def json_object(text: str, name: str) -> dict:
    try:
        value = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise PeerError("invalid_response", f"{name} returned invalid JSON") from exc
    if not isinstance(value, dict):
        raise PeerError("invalid_response", f"{name} returned an unexpected response")
    return value


def line_count(value: str) -> int:
    if not re.fullmatch(r"[0-9]{1,4}", value) or not 1 <= int(value) <= 1000:
        raise PeerError("usage", "--lines must be an integer from 1 to 1000")
    return int(value)


def tail_lines(value: str, lines: int) -> str:
    return "\n".join(value.rstrip("\n").split("\n")[-lines:])


def valid_agent(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(AGENT_RE.fullmatch(value))
        and value not in SHELLS
    )


def validate_prompt(value: str) -> None:
    message = value.lstrip()
    if not message or len(value) > 8192:
        raise PeerError(
            "unsafe_prompt", "provide a nonempty prompt of at most 8192 characters"
        )
    if any(unicodedata.category(c) in {"Cc", "Cs", "Zl", "Zp"} for c in value):
        raise PeerError(
            "unsafe_prompt",
            "prompt text must be a single line without control characters",
        )
    if message.startswith(("!", "/")):
        raise PeerError(
            "unsafe_prompt", "shell escapes and agent commands are disabled"
        )


def state_word(value: object) -> str:
    return value if isinstance(value, str) and value in STATES else "unknown"


def process_basename(value: object) -> str:
    return (
        os.path.basename(value).removesuffix(".exe").lstrip("-").lower()
        if isinstance(value, str)
        else ""
    )


def matches_app(value: object, agent: str) -> bool:
    return isinstance(value, str) and value in AGENT_IDENTITIES.get(agent, {agent})


def matches_process(process: object, agent: str, *, reported: bool = False) -> bool:
    if (
        not isinstance(process, dict)
        or type(process.get("pid")) is not int
        or process["pid"] <= 0
    ):
        return False
    names = {process_basename(process.get(key)) for key in ("name", "path", "argv0")}
    if names & SHELLS:
        return False
    identities = AGENT_IDENTITIES.get(agent, {agent})
    if names & identities or process_basename(process.get("script")) in identities:
        return True
    # Node/Bun can own a genuine reporting agent. The native status must independently identify it.
    return reported and bool(names & {"node", "bun", "deno", "python", "python3"})


def echo_end(lines: list[str], prompt: str) -> int | None:
    """Count the leading rows of an exact prompt, allowing terminal wrapping."""
    remaining = prompt.strip()
    for index, line in enumerate(lines):
        row = line.strip()
        if not row or not remaining.startswith(row):
            return None
        remaining = remaining[len(row) :].lstrip()
        if not remaining:
            return index + 1
    return None


def grok_editor(lines: list[str]) -> tuple[range, list[str]] | None:
    """Find Grok's ordinary editor using the layouts rendered by its TUI."""
    # Fullscreen uses a rounded prompt widget and the ordinary pane shortcut
    # bar. Minimal mode places a borderless editor between its status and info rows.
    if GROK_SHORTCUTS.search(lines[-1]):
        for end in range(len(lines) - 2, max(0, len(lines) - 5), -1):
            if not GROK_BOX_BOTTOM.fullmatch(lines[end].strip()):
                continue
            start = end
            while (
                start
                and lines[start - 1].strip().startswith("│")
                and lines[start - 1].strip().endswith("│")
            ):
                start -= 1
            if (
                start == end
                or not start
                or not GROK_BOX_TOP.fullmatch(lines[start - 1].strip())
            ):
                return None
            body = [line.strip()[1:-1].strip() for line in lines[start:end]]
            break
        else:
            return None
    elif GROK_MINIMAL_INFO.search(lines[-1].strip()):
        end = len(lines) - 1
        for index in reversed(range(end - 1)):
            if GROK_MINIMAL_STATUS.fullmatch(lines[index].strip()):
                start = index + 1
                body = [line.strip() for line in lines[start:end]]
                break
        else:
            return None
    else:
        return None

    # The renderer uses ❯, or > on its legacy console. The prefix is configurable.
    first = body[0]
    if first in {"❯", ">"} or first.startswith(("❯ ", "> ")):
        body[0] = first[1:].lstrip()
    return range(start, end), body


def grok_editor_ready(screen: str) -> bool:
    editor = grok_editor(screen.rstrip().split("\n"))
    return editor is not None and not any(editor[1])


def composer_echo(lines: list[str], agent: str, prompt: str) -> range:
    # Exclude only a complete echo in a recognized editor. Leave other occurrences,
    # including dialog text elsewhere on the same screen, available to the guard.
    if agent == "codex":
        for start in reversed(range(len(lines))):
            if not lines[start].startswith("›"):
                continue
            first = lines[start][1:]
            count = echo_end([first, *lines[start + 1 :]], prompt)
            if count is not None:
                end = start + count
                footer = [line.strip() for line in lines[end:] if line.strip()]
                if (
                    footer
                    and all(
                        CODEX_FOOTER.fullmatch(line)
                        or CODEX_MODEL_FOOTER.fullmatch(line)
                        for line in footer
                    )
                    and all(line.startswith("  ") for line in lines[start + 1 : end])
                ):
                    return range(start, end)
            break
    elif agent == "grok":
        editor = grok_editor(lines)
        if editor is not None:
            span, body = editor
            count = echo_end(body, prompt)
            if count is not None and not any(body[count:]):
                return span[:count]
    elif agent == "pi":
        # Pi ends its editor with a rule followed by the working directory and usage.
        end = len(lines) - 3
        if (
            end >= 2
            and PI_BORDER.fullmatch(lines[end].strip())
            and lines[-2].strip().startswith(("/", "~", "…"))
            and PI_USAGE.search(lines[-1])
        ):
            for border in reversed(range(end)):
                if PI_BORDER.fullmatch(lines[border].strip()):
                    start = border + 1
                    if echo_end(lines[start:end], prompt) == end - start:
                        return range(start, end)
                    break
    return range(0)


def dialog_visible(
    screen: str, *, agent: str = "", typed_prompt: str | None = None
) -> bool:
    lines = screen.rstrip().split("\n")
    echo = (
        composer_echo(lines, agent, typed_prompt)
        if typed_prompt is not None
        else range(0)
    )
    if typed_prompt is not None and agent == "grok" and not echo:
        # An idle process can own a picker. Require evidence Enter will reach the editor.
        return True
    recent = [
        index for index, line in enumerate(lines) if line.strip() and index not in echo
    ][-16:]
    if not recent:
        return False
    # Keep a boundary so text on opposite sides of the echo cannot form a match.
    visible = "\n".join(
        "\0" if echo and index == echo.start else lines[index].strip(" \t│")
        for index in range(recent[0], len(lines))
        if (echo and index == echo.start)
        or (index not in echo and lines[index].strip())
    )
    if agent == "grok" and GROK_PERMISSION.search(visible):
        return True
    return bool(DIALOG.search(visible))


def screen_status(screen: str, agent: str) -> str:
    lines = screen.rstrip().split("\n")
    if dialog_visible(screen):
        return "blocked"
    if agent == "codex":
        if re.search(
            r"esc to interrupt|\bWorking(?:\.\.\.|…)",
            "\n".join(lines[-8:]),
            re.IGNORECASE,
        ):
            return "working"
        recent = lines[-8:]
        composer_index = next(
            (
                index
                for index in reversed(range(len(recent)))
                if recent[index].startswith("›")
            ),
            None,
        )
        if composer_index is None:
            return "unknown"
        composer = recent[composer_index][1:].strip()
        if composer.startswith(("!", "/")):
            return "blocked"
        if composer not in CODEX_EMPTY_COMPOSERS:
            return "unknown"
        # A wrapped draft can start with a blank row or a placeholder. Every following
        # nonblank line must be the recognized footer, not another row in the composer.
        footer = [line.strip() for line in recent[composer_index + 1 :] if line.strip()]
        if len(footer) == 2 and CODEX_MODEL_FOOTER.fullmatch(footer[0]):
            footer = footer[1:]
        if len(footer) == 1 and CODEX_FOOTER.fullmatch(footer[0]):
            return "idle"
    if agent == "pi":
        if PI_BUSY.search("\n".join(lines[-12:])):
            return "working"
        # Pi's default empty editor has full-width rules and a blank row, then the cwd and usage.
        # Require the entire layout so a menu, extension overlay, or draft remains untouched.
        for index in range(max(0, len(lines) - 9), max(0, len(lines) - 4)):
            upper, draft, lower, cwd, usage = (
                line.strip() for line in lines[index : index + 5]
            )
            if (
                PI_BORDER.fullmatch(upper)
                and PI_BORDER.fullmatch(lower)
                and any(
                    PI_BORDER.fullmatch(line.strip()) and len(line.strip()) >= 8
                    for line in lines[max(0, index - 4) : index + 3]
                )
                and not draft
                and cwd.startswith(("/", "~", "…"))
                and PI_USAGE.search(usage)
                and not any(line.strip() for line in lines[index + 5 :])
            ):
                return "idle"
    return "unknown"


def readiness(state: str, screen: str, agent: str) -> dict:
    visual = screen_status(screen, agent)
    if state in {"blocked", "error", "working"}:
        return {"state": state, "ready": False}
    if visual in {"blocked", "working"}:
        return {"state": visual, "ready": False}
    ready = visual == "idle" if agent in {"codex", "pi"} else state in {"idle", "done"}
    return {"state": "idle" if ready and state == "unknown" else state, "ready": ready}


def backend_command(variable: str, default: str) -> str:
    return os.environ.get(variable) or default


def hc_reply(action: str, pane: str, agent: str, argument: str | None = None) -> dict:
    hc = backend_command("HC_BIN_PATH", "hc")
    socket = os.environ.get("HC_SOCKET")
    if socket and not Path(socket).is_socket():
        raise PeerError(
            "backend_unavailable", "the configured hc socket does not exist"
        )
    terminal = json_object(run_backend([hc, "get", "--json", pane], "hc get"), "hc get")
    if terminal.get("address") != pane or terminal.get("state") != "live":
        raise PeerError(
            "target_unavailable", "hc did not return the exact live terminal"
        )
    raw = terminal.get("status")
    raw = raw if isinstance(raw, dict) else {}
    reported = terminal.get("reported") is True and matches_app(raw.get("app"), agent)
    if not matches_process(terminal.get("foreground"), agent, reported=reported):
        raise PeerError(
            "agent_mismatch", "hc could not confirm the configured foreground agent"
        )
    state = state_word(raw.get("state")) if reported else "unknown"
    if action == "read":
        assert argument is not None
        lines = line_count(argument)
        output = run_backend([hc, "read", "--lines", str(lines), pane], "hc read")
        return {"text": tail_lines(output, lines)}

    screen = run_backend([hc, "read", "--lines", "0", pane], "hc read")
    ready = readiness(state, screen, agent)
    # hc only accepts idle or working for a guarded send, compared to the exact native word.
    ready["ready"] = ready["ready"] and state == "idle"
    if action == "status":
        return ready
    if not ready["ready"]:
        raise PeerError(
            "target_not_ready", f"the configured hc agent is {ready['state']}"
        )
    assert argument is not None
    # An inherited hc caller ID causes core to add a terminal message tag to the prompt.
    env = dict(os.environ)
    env.pop("HC_TERMINAL_ID", None)
    sent = json_object(
        run_backend(
            [hc, "send", "--if", "idle", "--json", pane, "--", argument],
            "hc send",
            env=env,
        ),
        "hc send",
    )
    if sent.get("started") is not True or sent.get("error"):
        raise PeerError(
            "submission_unconfirmed", "hc did not confirm the prompt started a turn"
        )
    return {}


def main() -> int:
    argv = sys.argv[1:]
    pane = None
    try:
        if len(argv) < 3 or argv[0] not in {"send", "read", "status"}:
            raise PeerError(
                "usage",
                "bac peer accepts send, read, or status for one local hc terminal",
            )
        action, pane_arg, agent, *argument = argv
        if not HC_ID_RE.fullmatch(pane_arg) or not valid_agent(agent):
            raise PeerError(
                "usage",
                "bac peer needs an exact local hc terminal ID and agent identifier",
            )
        pane = pane_arg
        if len(argument) != (0 if action == "status" else 1):
            raise PeerError("usage", "bac peer needs one argument for send or read")
        if action == "send":
            validate_prompt(argument[0])
        result = {
            "ok": True,
            **hc_reply(action, pane, agent, argument[0] if argument else None),
        }
    except PeerError as exc:
        result = {"ok": False, "error": {"code": exc.code, "message": str(exc)}}
    print(json.dumps({"backend": "hc", "pane_id": pane, **result}))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

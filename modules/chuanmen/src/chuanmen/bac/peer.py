"""Stateless, explicit hc peer transport invoked by the bundled bac."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import unicodedata
from dataclasses import dataclass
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
    "ssh",
    "login",
}


def wrapped_pattern(pattern: str) -> re.Pattern[str]:
    # Letter runs outside character classes and escapes are literal UI text.
    # A screen row can break between letters as well as between words.
    out: list[str] = []
    in_class = False
    class_start = -1
    i = 0
    length = len(pattern)
    while i < length:
        ch = pattern[i]
        if ch == "\\" and i + 1 < length:
            out.append(pattern[i : i + 2])
            i += 2
            continue
        if in_class:
            out.append(ch)
            if ch == "]" and i > class_start:
                in_class = False
            i += 1
            continue
        if ch == "[":
            in_class = True
            class_start = i + 2 if i + 1 < length and pattern[i + 1] == "^" else i + 1
            out.append(ch)
            i += 1
            continue
        if ch == " ":
            out.append(r"\s+")
            i += 1
            continue
        out.append(ch)
        if "a" <= ch <= "z" and i + 1 < length and "a" <= pattern[i + 1] <= "z":
            out.append(r"(?:[ \t]*\n[ \t]*)?")
        i += 1
    return re.compile("".join(out), re.IGNORECASE | re.MULTILINE)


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
GROK_SPECIAL_EDITOR = re.compile(
    r"\b(?:run shell|save memory|editing queued|multiline)\b", re.IGNORECASE
)
# Ordinary instructions in the transcript can contain any of these words.
# Match rendered rows and controls, including titles broken across rows.
GROK_PICKER = wrapped_pattern(
    r"^select a model\n(?:[─━]+\n)*"
    r"(?:[0-9]+[.)]|[>›❯○◉●]|\([○◉●]\))[^\S\n]+\S"
)
GROK_PERMISSION = wrapped_pattern(
    r"^(?:(?:[0-9]+[.)]?|[>›❯]) (?:\([○◉●•]\) )?)?"
    r"(?:yes, proceed|allow once)\n(?:[0-9]+[.)]?[^\S\n]+[^\n\0]+\n){0,8}"
    r"(?:(?:[0-9]+[.)]?|[>›❯]) (?:\([○◉●•]\) )?)?"
    r"(?:no, reject(?: \(type to add feedback\))?|reject once)$"
)
# A clipped permission panel can show just its affirmative option.
GROK_MARKED_PERMISSION = wrapped_pattern(
    r"^(?:[0-9]+[.)]?|[>›❯○◉●]) (?:\([○◉●•]\) )?"
    r"(?:allow once|always allow|allow always|approve once|always approve|yes, proceed)$"
)
GROK_PRIVACY = wrapped_pattern(r"^help improve grok(?: \[opt out\] \[opt in\])?$")
GROK_DIALOG_CONTROLS = wrapped_pattern(
    r"^(?:up/down to navigate(?: ·| \|)? enter to select|"
    r"enter:[ \t]*(?:submit|confirm|continue|select|accept))$"
)
GROK_DIALOGS = (
    GROK_PICKER,
    GROK_PERMISSION,
    GROK_MARKED_PERMISSION,
    GROK_PRIVACY,
    GROK_DIALOG_CONTROLS,
)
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
    # The Antigravity CLI reports app=antigravity and starts as argv0 agy.
    "antigravity": {"antigravity", "agy"},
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
    preserve_newlines: bool = False,
) -> str:
    stdin_data = stdin.encode("utf-8") if preserve_newlines and stdin is not None else stdin
    try:
        result = subprocess.run(
            argv,
            input=stdin_data,
            stdin=subprocess.DEVNULL if stdin is None else None,
            capture_output=True,
            text=not preserve_newlines,
            encoding=None if preserve_newlines else "utf-8",
            errors=None if preserve_newlines else "replace",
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
    if isinstance(result.stdout, bytes):
        return result.stdout.decode("utf-8", errors="replace")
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
    return "\n".join(value.rstrip("\n").rsplit("\n", lines)[-lines:])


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
    if any(
        unicodedata.category(c) in {"Cc", "Cs", "Zl", "Zp"}
        or c in "\ufeff\u200b\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
        for c in value
    ):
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


def process_names(process: object) -> set[str]:
    if not isinstance(process, dict):
        return set()
    return {process_basename(process.get(key)) for key in ("name", "path", "argv0")}


def non_shell_foreground(process: object) -> bool:
    """A live foreground whose name, path, and argv0 are not shells."""
    if (
        not isinstance(process, dict)
        or type(process.get("pid")) is not int
        or process["pid"] <= 0
    ):
        return False
    return not process_names(process) & SHELLS


def matches_process(process: object, agent: str, *, reported: bool = False) -> bool:
    if not non_shell_foreground(process):
        return False
    names = process_names(process)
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


@dataclass(frozen=True)
class GrokEditor:
    span: range
    body: tuple[str, ...]
    frame: tuple[object, ...]
    above: tuple[str, ...]
    inset: str | None

    @property
    def empty(self) -> bool:
        # Grok's decorative arrow is configurable. In a plain snapshot a bare
        # arrow could be a draft typed in a prefix-hidden editor.
        return len(self.body) == 1 and not self.body[0].strip(" ")


def grok_editor(screen: str) -> GrokEditor | None:
    """Find Grok's ordinary editor using the layouts rendered by its TUI."""
    physical = screen.removesuffix("\n").split("\n")
    lines = screen.rstrip().split("\n")
    bottom_padding = len(physical) - len(lines)
    inset = None
    # Fullscreen uses a rounded prompt widget and the ordinary pane shortcut
    # bar. Minimal mode places a borderless editor between its status and info rows.
    if shortcuts := GROK_SHORTCUTS.search(lines[-1]):
        for end in range(len(lines) - 2, max(0, len(lines) - 5), -1):
            bottom = lines[end].strip(" ")
            if not GROK_BOX_BOTTOM.fullmatch(bottom):
                continue
            # A narrow box may clip the label that identifies a special mode.
            if len(bottom) < 24 or GROK_SPECIAL_EDITOR.search(bottom):
                return None
            start = end
            indent = len(lines[end]) - len(lines[end].lstrip(" "))
            left = " " * indent + "│"
            while (
                start
                and lines[start - 1].startswith(left)
                and lines[start - 1].rstrip(" ").endswith("│")
            ):
                start -= 1
            if (
                start == end
                or not start
                or not lines[start - 1].startswith(" " * indent + "╭")
                or not GROK_BOX_TOP.fullmatch(lines[start - 1].strip(" "))
            ):
                return None
            body = tuple(line.rstrip(" ")[len(left) : -1] for line in lines[start:end])
            boundary = start - 1
            frame = (
                "box",
                bottom_padding,
                indent,
                lines[boundary].rstrip(" "),
                len(bottom),
                tuple(lines[end + 1 : -1]),
                shortcuts[0].strip().lower(),
            )
            break
        else:
            return None
    elif info := GROK_MINIMAL_INFO.search(lines[-1].strip()):
        if GROK_SPECIAL_EDITOR.search(lines[-1]):
            return None
        end = len(lines) - 1
        for index in reversed(range(end - 1)):
            if GROK_MINIMAL_STATUS.fullmatch(lines[index].strip()):
                start = index + 1
                body = tuple(lines[start:end])
                boundary = index
                frame = ("minimal", bottom_padding, lines[index], info[0].lower())
                # The minimal renderer aligns the entire live region, including
                # the hidden-prefix editor, with its status row.
                inset = lines[index][: len(lines[index]) - len(lines[index].lstrip(" "))]
                break
        else:
            return None
    else:
        return None

    above = tuple(line for line in lines[:boundary] if line.strip())
    return GrokEditor(range(start, end), body, frame, above, inset)


def grok_echo(screen: str, previous: GrokEditor | None, prompt: str) -> range:
    editor = grok_editor(screen)
    if (
        previous is None
        or not previous.empty
        or editor is None
        or editor.frame != previous.frame
    ):
        return range(0)
    # Growth can displace transcript rows. An insertion or replacement could
    # be another UI taking focus while the old editor is still on-screen.
    lost = len(previous.above) - len(editor.above)
    if not 0 <= lost <= len(editor.body) - len(previous.body):
        return range(0)
    if editor.above not in (previous.above[lost:], previous.above[: len(editor.above)]):
        return range(0)

    # The preceding blank editor proved no visible prefix. The first nonblank
    # character is input, including an arrow. Grok uses a fixed left inset and
    # splits a single input line into successive visual rows.
    inset = editor.inset
    if inset is None:
        inset = " " * (len(editor.body[0]) - len(editor.body[0].lstrip(" ")))
    remaining = prompt
    for row in editor.body:
        if not row.startswith(inset):
            return range(0)
        content = row[len(inset) :].rstrip(" ")
        if not content or not remaining.startswith(content):
            return range(0)
        remaining = remaining[len(content) :].removeprefix(" ")
    return editor.span if not remaining else range(0)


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
    screen: str,
    *,
    agent: str = "",
    typed_prompt: str | None = None,
    previous_grok_editor: GrokEditor | None = None,
) -> bool:
    lines = screen.rstrip().split("\n")
    echo = range(0)
    if typed_prompt is not None:
        if agent == "grok":
            echo = grok_echo(screen, previous_grok_editor, typed_prompt)
            if not echo:
                # An idle process can own a picker. Require evidence Enter will reach the editor.
                return True
        else:
            echo = composer_echo(lines, agent, typed_prompt)
    recent = [
        index for index, line in enumerate(lines) if line.strip() and index not in echo
    ]
    if agent != "grok":
        recent = recent[-16:]
    if not recent:
        return False
    # Keep a boundary so text on opposite sides of the echo cannot form a match.
    visible = "\n".join(
        "\0" if echo and index == echo.start else lines[index].strip(" \t│")
        for index in range(recent[0], len(lines))
        if (echo and index == echo.start)
        or (index not in echo and lines[index].strip())
    )
    if agent == "grok":
        return any(pattern.search(visible) for pattern in GROK_DIALOGS)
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


def backend_command(variable: str, default: str) -> str:
    return os.environ.get(variable) or default


def hc_reply(action: str, pane: str, agent: str, argument: str | None = None) -> dict:
    hc = backend_command("HC_BIN_PATH", "hc")
    socket = os.environ.get("HC_SOCKET")
    if socket:
        try:
            is_sock = Path(socket).is_socket()
        except OSError as exc:
            raise PeerError(
                "backend_unavailable", "the configured hc socket cannot be accessed"
            ) from exc
        if not is_sock:
            raise PeerError(
                "backend_unavailable", "the configured hc socket does not exist"
            )
    if action == "send" and os.environ.get("HC_TERMINAL_ID") == pane:
        raise PeerError("self_target", "send requires a peer pane")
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
    editor = grok_editor(screen) if agent == "grok" else None
    ready = interactive_readiness(state, screen, agent, editor)
    # hc only accepts idle or working for a guarded send, compared to the exact native word.
    ready["ready"] = ready["ready"] and state == "idle"
    if action == "status":
        return ready
    if not ready["ready"]:
        raise PeerError(
            "target_not_ready", f"the configured hc agent is {ready['state']}"
        )
    assert argument is not None
    check_interactive_prompt(argument, agent)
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

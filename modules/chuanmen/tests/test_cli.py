"""Chuanmen regression tests with local CLI stubs and scoped IDs."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1]
ROOT = MODULE.parents[1]
REX_BLOCK = "block:aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
REX_SESSION = "session:11111111-2222-4333-8444-555555555555"

STUB = r"""
import json
import os
from pathlib import Path
import sys

name = Path(sys.argv[0]).name
args = sys.argv[1:]
mode = os.environ.get("STUB_MODE", "")
pane = os.environ["STUB_PANE"]
session = os.environ["STUB_SESSION"]
pid = 13
agent = os.environ.get("STUB_AGENT", "codex")
owner_pid = pid
if os.environ.get("STUB_PROCESS"):
    process = json.loads(os.environ["STUB_PROCESS"])
    owner_pid = process["pid"]
elif mode == "shell":
    process = {"pid": 14, "name": "zsh"}
else:
    process = {"pid": pid, "name": "node" if agent == "pi" else agent}
app = os.environ.get("STUB_APP", agent)

def grok_screen(prompt=""):
    # Synthetic layouts from Grok's prompt_widget, render.rs and minimal live.rs.
    style = os.environ.get("STUB_GROK_STYLE", "prefix_hidden")
    rows = prompt.split("\n")
    marker = {"legacy": "> ", "fullscreen": "❯ "}.get(style, "")
    rows[0] = marker + rows[0]
    if style.startswith("minimal"):
        hint = "ctrl+o transcript" if style == "minimal_ctrl_o" else "/transcript"
        footer = "Run shell command" if style == "minimal_bash" else "Model X · 12K / 100K (12%)"
        return "minimal · /help\n" + "\n".join(rows) + "\n" + footer + " · " + hint
    if style == "unknown":
        return "\n".join(rows)
    body = "\n".join("│ " + row.ljust(75) + " │" for row in rows)
    extra_status = "sample-project │ Model X │ 12% ctx\n" if style == "legacy" else ""
    label = "Save memory note" if style == "hidden_remember" else "Model X"
    return (
        "╭" + "─" * 77 + "╮\n" + body + "\n"
        "╰─ " + label + " " + "─" * (74 - len(label)) + "╯\n" + extra_status + "Ctrl+x:shortcuts"
    )

def long_grok_picker():
    return "│ Sel │\n│ ect a mo │\n│ del │\n" + "".join(f"  {i}. Model {i}\n" for i in range(1, 96))

def grok_help_transcript():
    older = "You can select a model later.\n" + "".join(
        f"Ordinary history row {i}\n" for i in range(1, 21)
    )
    if mode == "after_grok_older_help":
        return older
    return older + (
        "Select a model\n"
        "You can opt out again in settings.\n"
        "Enter to select\n"
        "The dialog says to press Enter to select the value.\n"
        "Say yes, proceed with review or no, reject it with feedback.\n"
    )

def grok_permission():
    return "1 (●) Yes, pro\nceed\n2 (○) No, rej\nect (type to add feedback)\n"

def capture():
    writes = Path(os.environ["STUB_WRITES"])
    if mode.startswith("after_") and writes.exists():
        prompt = json.loads(writes.read_text().splitlines()[0])[2]
        if mode in {"after_wrapped_echo", "after_wrapped_dialog"}:
            first, rest = prompt.split(" select", 1)
            prompt = first + ("\nselect" if agent == "grok" else "\n  select") + rest
        if mode == "after_hard_wrapped_echo":
            prompt = prompt.replace("select", "sel\nect" if agent == "grok" else "sel\n  ect", 1)
        if mode == "after_inline_dialog":
            prompt += "    Enter to select"
        if mode == "after_extra_arrow":
            prompt = "> " + prompt
        if mode == "after_missing_echo_char":
            prompt = prompt[1:]
        if mode == "after_replaced_whitespace":
            prompt = prompt.replace("  ", " ", 1)
        if agent == "grok":
            editor = grok_screen(prompt)
            if mode in {"after_grok_older_help", "after_grok_help_transcript"}:
                editor = grok_help_transcript() + editor
        elif agent == "pi":
            editor = "─" * 80 + "\n" + prompt + "\n" + "─" * 80 + "\n/tmp/peer\n0.0%/128k (auto)"
        else:
            editor = "› " + prompt + "\n  ? for shortcuts"
        if mode == "after_dialog_and_echo":
            return "Select a model\n  1. Default\n" + editor
        if mode == "after_wrapped_dialog":
            return "Enter\n  to select\n" + editor
        if mode == "after_permission_dialog":
            return "Allow this command?\n  1. Allow once\n" + editor
        if mode == "after_hard_wrapped_picker":
            return "Select a mo\ndel\n  1. Default\n  2. Advanced"
        if mode == "after_hard_wrapped_picker_with_echo":
            return "Select a mo\ndel\n  1. Default\n  2. Advanced\n" + editor
        if mode == "after_long_grok_picker":
            return long_grok_picker() + editor
        if mode == "after_multiple_hard_wraps":
            return "│ Sel │\n│ ect a m │\n│ o │\n│ del │\n  1. Default\n  2. Advanced"
        if mode == "after_grok_permission":
            return grok_permission() + editor
        if mode == "after_grok_loses_editor":
            return "Waiting on an unfamiliar surface\n" + prompt
        if mode == "after_grok_relocated":
            return "\n".join("  " + line for line in editor.split("\n"))
        if mode == "after_grok_unfamiliar_overlay":
            return "Choose a profile.\n  1. Work\n  2. Personal\n" + editor
        if mode == "after_grok_metrics":
            return editor.replace("12K / 100K (12%)", "13K / 100K (13%)")
        if mode == "after_replaced_editor":
            return "› Select a model\n  1. Default\n  2. Advanced"
        if mode == "after_no_footer":
            return "› Select a model"
        return editor
    if mode == "dialog":
        return "Folder access\nTrust this folder?\n› 1. Trust and continue\nenter continue\n"
    if mode == "empty_codex":
        return "response\n›\n\n ? for shortcuts\n   \n"
    if mode == "codex_model_footer":
        return "response\n› Ask a follow-up question\nGPT-6.1-Sol low · /tmp/peer\n ← for agents · ? for shortcuts"
    if mode == "codex_context_footer":
        return "response\n› Ask Codex to do anything\nGPT-6.1-Sol low · /tmp/peer · Context 7% used · 12k in · 2k out"
    if mode == "codex_draft":
        return "response\n› Draft from the operator\n ? for shortcuts"
    if mode == "similar_codex_placeholder":
        return "response\n› Ask Codex to do anything later\n ? for shortcuts"
    if mode == "wrapped_codex_draft":
        return "response\n›\n  Draft on a continuation row\n ? for shortcuts"
    if mode == "wrapped_codex_placeholder":
        return "response\n› Ask Codex to do anything\n  for shortcuts at the end\n ? for shortcuts"
    if mode == "wrapped_codex_prompt_marker":
        return "response\n› First draft row\n  › Ask Codex to do anything\n ? for shortcuts"
    if agent == "grok":
        if mode == "grok_legacy_draft":
            return grok_screen("> ")
        if mode == "grok_modern_draft":
            return grok_screen("❯ ")
        if mode == "grok_human_draft":
            return grok_screen("> Please finish my draft.")
        if mode == "grok_long_picker":
            return long_grok_picker() + grok_screen()
        if mode == "grok_permission":
            return grok_permission() + grok_screen()
        if mode == "grok_allow_once":
            return "Allow this command?\n  1. Allow once\n" + grok_screen()
        if mode == "grok_privacy":
            return "Help improve Grok      [Opt out] [Opt in]\n" + grok_screen()
        if mode in {"after_grok_older_help", "after_grok_help_transcript"}:
            return grok_help_transcript() + grok_screen()
        return grok_screen()
    if agent == "pi":
        return "response one\nresponse two\n" + "─" * 80 + "\n\n─\n\n─\n/tmp/peer\n0.0%/128k (auto)"
    return "response one\nresponse two\n› Ask Codex to do anything\n ? for shortcuts"

if name == "rex":
    assert args.pop(0) == "--autostart=false"
    if args[0] == "capture":
        assert args[:5] == ["capture", "-s", session, "-b", pane]
        if args[5:] == ["--trim"]:
            print(capture())
        else:
            assert args[5:] == ["--format", "vt"] and agent == "grok"
            current = capture().split("\n")
            assert len(current) <= 110
            history = ["previous transcript"]
            if mode == "after_with_scrollback":
                history += long_grok_picker().splitlines()
            # Ghostty VT preserves CRLF row boundaries, while the Rex CLI
            # appends a standalone LF only if the VT output lacks one.
            end_padding = 0 if mode == "after_vt_last_row_used" else 3
            current = [""] * (110 - end_padding - len(current)) + current + [""] * end_padding
            if mode == "after_vt_cursor_move" and Path(os.environ["STUB_WRITES"]).exists():
                current[-1] = "\x1b[1;1H"
            for i, row in enumerate(current):
                if row:
                    current[i] = "\x1b[38;2;100;120;140m" + row + "\x1b[0m"
            vt = "\r\n".join(history + current)
            sys.stdout.buffer.write((vt if vt.endswith("\n") else vt + "\n").encode())
        raise SystemExit(0)
    assert args[:4] == ["api", "call", "-s", session]
    method = args[4].removeprefix("com.superlogical.terminal.")
    data = json.load(sys.stdin)
    assert data["session_id"] == session and data["block_id"] == pane
    if method == "process":
        val = {"foreground": process, "last_exit": None}
    elif method == "program_status":
        record = {
            "app": app, "owner": {"pid": owner_pid, "name": process.get("name", "")},
            "state": "working" if mode == "working" else "idle",
        }
        if os.environ.get("STUB_EFFECTIVE_APP"):
            record["effective_app"] = os.environ["STUB_EFFECTIVE_APP"]
        val = {"records": [record]}
    elif method == "input_mode":
        val = {"echo": False, "canonical": False}
    elif method == "size":
        assert agent == "grok"
        submitted = Path(os.environ["STUB_WRITES"]).exists()
        val = {"columns": 79, "rows": 109 if mode == "after_grok_resize" and submitted else 110}
    elif method == "write":
        data = data["args"]["data"]
        with open(os.environ["STUB_WRITES"], "a") as file:
            print(json.dumps([name, pane, data]), file=file)
        val = {"bytes_written": len(data.encode())}
    else:
        raise RuntimeError(method)
elif name == "hc":
    if args[0] == "get":
        assert args == ["get", "--json", pane]
        val = {"address": pane if mode != "wrong_id" else "t2", "state": "live",
               "reported": True, "status": {"app": agent, "state": mode if mode == "done" else "idle"},
               "foreground": process}
    elif args[0] == "read":
        assert args[1] == "--lines" and args[-1] == pane
        print(capture())
        raise SystemExit(0)
    elif args[0] == "send":
        assert args[:6] == ["send", "--if", "idle", "--json", pane, "--"]
        with open(os.environ["STUB_WRITES"], "a") as file:
            print(json.dumps([name, pane, args[6]]), file=file)
        val = {"started": True}
    else:
        raise RuntimeError(args)
elif name == "herdr":
    if args[:2] == ["pane", "process-info"]:
        assert args == ["pane", "process-info", "--pane", pane]
    else:
        assert len(args) >= 3 and args[2] == pane
    if args[:2] == ["agent", "get"]:
        val = {"result": {"agent": {
            "pane_id": pane, "agent": agent, "agent_status": "idle",
        }}}
    elif args[:2] == ["pane", "process-info"]:
        val = {"result": {"process_info": {"pane_id": pane, "foreground_processes": [process]}}}
    elif args[:2] == ["pane", "read"]:
        if agent == "grok":
            assert args[3:] in (["--source", "detection"],
                                ["--source", "recent-unwrapped", "--lines", "80"])
        print(capture())
        raise SystemExit(0)
    elif args[1] == "send-text":
        assert len(args) == 5 and args[3] == "--"
        with open(os.environ["STUB_WRITES"], "a") as file:
            print(json.dumps([name, pane, args[4]]), file=file)
        val = {"result": {}}
    elif args[1] == "send-keys":
        with open(os.environ["STUB_WRITES"], "a") as file:
            print(json.dumps([name, pane, args[3]]), file=file)
        val = {"result": {}}
    else:
        raise RuntimeError(args)
print(json.dumps(val))
"""


class ChuanmenTest(unittest.TestCase):
    def setUp(self) -> None:
        # A temporary directory within the build output keeps the source and user state isolated.
        work = ROOT / ".pstack"
        work.mkdir(exist_ok=True)
        directory = tempfile.TemporaryDirectory(dir=work)
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)
        self.writes = self.work / "writes.jsonl"
        self.config = self.work / "targets.json"
        self.env = {
            **os.environ,
            "FEATHERFAN_PANES": str(self.config),
            "BAC_STATE_DIR": str(self.work / "must-not-exist"),
            "BAC_ISOLATED_SCOPE": "explicit-chuanmen-test",
            "STUB_WRITES": str(self.writes),
            "STUB_SESSION": REX_SESSION,
        }
        for key in ("HC_SOCKET", "HC_TERMINAL_ID", "REX_BLOCK", "HERDR_PANE_ID"):
            self.env.pop(key, None)
        for name in ("rex", "hc", "herdr"):
            path = self.work / name
            path.write_text(f"#!{sys.executable}\n{STUB}", encoding="utf-8")
            path.chmod(0o700)
            self.env[f"{name.upper()}_BIN_PATH"] = str(path)

    def target(self, backend: str, agent: str = "codex") -> str:
        pane = {"rex": REX_BLOCK, "hc": "t1b", "herdr": "wA:pZ"}[backend]
        config = {"backend": backend, "pane": pane, "agent": agent}
        if backend == "rex":
            config["session"] = REX_SESSION
        self.config.write_text(
            json.dumps({"targets": {"writer": config}}), encoding="utf-8"
        )
        self.env.update(STUB_PANE=pane, STUB_AGENT=agent)
        return pane

    def call(self, *args: str, code: int = 0) -> dict:
        result = subprocess.run(
            [str(ROOT / "bin" / "chuanmen"), *args],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(result.returncode, code, (result.stdout, result.stderr))
        self.assertEqual(result.stderr, "")
        self.assertEqual(len(result.stdout.splitlines()), 1)
        self.assertFalse((self.work / "must-not-exist").exists())
        return json.loads(result.stdout)

    def sent(self) -> list:
        return [json.loads(line) for line in self.writes.read_text().splitlines()]

    def test_rex_pi_ready_read_and_literal_scoped_send(self) -> None:
        pane = self.target("rex", "pi")
        status = self.call("status", "writer")
        self.assertEqual(
            (status["state"], status["ready"], status["pane_id"]), ("idle", True, pane)
        )
        self.assertEqual(
            len(self.call("read", "writer", "--lines", "2")["text"].splitlines()), 2
        )
        send = self.call(
            "send",
            "--",
            "writer",
            "-Résumé this",
            "--expect-backend",
            "rex",
            "--expect-pane",
            pane,
        )
        self.assertEqual(send["pane_id"], pane)
        self.assertEqual(
            self.sent(), [["rex", pane, "-Résumé this"], ["rex", pane, "\r"]]
        )

    def test_hc_peer_hook_is_stateless_and_guards_status(self) -> None:
        pane = self.target("hc")
        status = self.call("status", "writer")
        self.assertEqual((status["state"], status["ready"]), ("idle", True))
        self.assertIn("Ask Codex", self.call("read", "writer", "--lines", "2")["text"])
        self.call("send", "writer", "Please report results.")
        self.assertEqual(self.sent(), [["hc", pane, "Please report results."]])

    def test_hc_done_can_read_but_does_not_bypass_guarded_send(self) -> None:
        self.target("hc", "pi")
        self.env["STUB_MODE"] = "done"
        status = self.call("status", "writer")
        self.assertEqual((status["state"], status["ready"]), ("done", False))
        self.assertIn("0.0%/128k", self.call("read", "writer")["text"])
        self.assertEqual(
            self.call("send", "writer", "Review again.", code=1)["error"]["code"],
            "target_not_ready",
        )
        self.assertFalse(self.writes.exists())

    def test_herdr_agent_send(self) -> None:
        pane = self.target("herdr")
        self.call("send", "writer", "Please report results.")
        self.assertEqual(
            self.sent(),
            [["herdr", pane, "Please report results."], ["herdr", pane, "enter"]],
        )

    def test_select_model_language_in_a_prompt_is_submitted(self) -> None:
        prompt = "Explain how to select a model"
        for backend, key in (("rex", "\r"), ("herdr", "enter")):
            for agent in ("codex", "pi"):
                for mode, typed in (
                    ("after_echo", prompt),
                    ("after_wrapped_echo", prompt),
                    ("after_hard_wrapped_echo", prompt + " and when to opt out"),
                ):
                    with self.subTest(backend=backend, agent=agent, mode=mode):
                        self.writes.unlink(missing_ok=True)
                        pane = self.target(backend, agent)
                        self.env["STUB_MODE"] = mode
                        self.call("send", "writer", typed)
                        self.assertEqual(
                            self.sent(), [[backend, pane, typed], [backend, pane, key]]
                        )

    def test_a_dialog_appearing_after_typing_is_never_submitted(self) -> None:
        for backend in ("rex", "herdr"):
            for mode, prompt in (
                ("after_dialog_and_echo", "Explain how to select a model"),
                ("after_wrapped_dialog", "Explain how to select a model"),
                ("after_inline_dialog", "Explain how to select a model"),
                ("after_permission_dialog", "Explain how to select a model"),
                ("after_replaced_editor", "Select a model"),
                ("after_no_footer", "Select a model"),
                ("after_hard_wrapped_picker", "Please review."),
                ("after_multiple_hard_wraps", "Please review."),
                (
                    "after_hard_wrapped_picker_with_echo",
                    "Explain how to select a model",
                ),
            ):
                with self.subTest(backend=backend, mode=mode):
                    self.writes.unlink(missing_ok=True)
                    pane = self.target(backend)
                    self.env["STUB_MODE"] = mode
                    result = self.call("send", "writer", prompt, code=1)
                    self.assertEqual(result["error"]["code"], "submission_unconfirmed")
                    self.assertEqual(self.sent(), [[backend, pane, prompt]])

    def test_grok_native_idle_and_recognized_composer_allow_send(self) -> None:
        prompt = "Explain how to select a model"
        for backend, key in (("rex", "\r"), ("herdr", "enter")):
            for style, mode in (
                ("prefix_hidden", "after_echo"),
                ("prefix_hidden", "after_hard_wrapped_echo"),
                ("minimal_ctrl_o", "after_wrapped_echo"),
                ("minimal_slash", "after_grok_metrics"),
            ):
                with self.subTest(backend=backend, style=style):
                    self.writes.unlink(missing_ok=True)
                    pane = self.target(backend, "grok")
                    self.env.update(STUB_MODE=mode, STUB_GROK_STYLE=style)
                    self.call("send", "writer", prompt)
                    self.assertEqual(
                        self.sent(), [[backend, pane, prompt], [backend, pane, key]]
                    )

    def test_grok_native_idle_does_not_override_dialog_or_missing_editor(self) -> None:
        prompt = "Explain how to select a model"
        for backend in ("rex", "herdr"):
            for style, mode in (
                ("prefix_hidden", "after_hard_wrapped_picker_with_echo"),
                ("prefix_hidden", "after_long_grok_picker"),
                ("minimal_slash", "after_grok_permission"),
                ("prefix_hidden", "after_grok_loses_editor"),
                ("prefix_hidden", "after_grok_relocated"),
                ("prefix_hidden", "after_grok_unfamiliar_overlay"),
            ):
                with self.subTest(backend=backend, style=style, mode=mode):
                    self.writes.unlink(missing_ok=True)
                    pane = self.target(backend, "grok")
                    self.env.update(STUB_MODE=mode, STUB_GROK_STYLE=style)
                    result = self.call("send", "writer", prompt, code=1)
                    self.assertEqual(result["error"]["code"], "submission_unconfirmed")
                    self.assertEqual(self.sent(), [[backend, pane, prompt]])
            with self.subTest(backend=backend, style="unknown"):
                self.writes.unlink(missing_ok=True)
                self.env.update(STUB_MODE="after_echo", STUB_GROK_STYLE="unknown")
                result = self.call("send", "writer", "Please review.", code=1)
                self.assertEqual(result["error"]["code"], "target_not_ready")
                self.assertFalse(self.writes.exists())

    def test_grok_hidden_prefix_preserves_the_literal_echo(self) -> None:
        for backend, key in (("rex", "\r"), ("herdr", "enter")):
            for style in ("prefix_hidden", "minimal_slash"):
                for prompt in ("> Please review", "❯ Please review", "Keep  two spaces"):
                    with self.subTest(backend=backend, style=style, prompt=prompt):
                        pane = self.target(backend, "grok")
                        self.writes.unlink(missing_ok=True)
                        self.env.update(STUB_MODE="after_echo", STUB_GROK_STYLE=style)
                        self.call("send", "writer", prompt)
                        self.assertEqual(
                            self.sent(), [[backend, pane, prompt], [backend, pane, key]]
                        )
            for mode, prompt in (
                ("after_extra_arrow", "Please review"),
                ("after_missing_echo_char", "> Please review"),
                ("after_replaced_whitespace", "Keep  two spaces"),
            ):
                with self.subTest(backend=backend, mode=mode):
                    self.writes.unlink(missing_ok=True)
                    self.env["STUB_MODE"] = mode
                    result = self.call("send", "writer", prompt, code=1)
                    self.assertEqual(result["error"]["code"], "submission_unconfirmed")
                    self.assertEqual(self.sent(), [[backend, pane, prompt]])

    def test_grok_distinguishes_picker_structure_from_transcript_and_echo(self) -> None:
        prompt = "Select a model"
        for backend, key in (("rex", "\r"), ("herdr", "enter")):
            for style, mode in (
                ("prefix_hidden", "after_grok_older_help"),
                ("minimal_slash", "after_grok_help_transcript"),
            ):
                with self.subTest(backend=backend, style=style):
                    pane = self.target(backend, "grok")
                    self.writes.unlink(missing_ok=True)
                    self.env.update(STUB_MODE=mode, STUB_GROK_STYLE=style)
                    self.assertTrue(self.call("status", "writer")["ready"])
                    self.call("send", "writer", prompt)
                    self.assertEqual(self.sent(), [[backend, pane, prompt], [backend, pane, key]])
                    self.writes.unlink()
                    for dialog in ("grok_long_picker", "grok_permission", "grok_privacy"):
                        self.env["STUB_MODE"] = dialog
                        status = self.call("status", "writer")
                        self.assertEqual(status["state"], "blocked")
                        self.assertFalse(status["ready"])
                        result = self.call("send", "writer", prompt, code=1)
                        self.assertEqual(result["error"]["code"], "target_not_ready")
                        self.assertFalse(self.writes.exists())

    def test_grok_refuses_a_preexisting_single_authorization_option(self) -> None:
        for backend in ("rex", "herdr"):
            with self.subTest(backend=backend):
                self.target(backend, "grok")
                self.env.update(STUB_MODE="grok_allow_once", STUB_GROK_STYLE="prefix_hidden")
                self.assertFalse(self.call("status", "writer")["ready"])
                refusal = self.call("send", "writer", "Please review", code=1)
                self.assertEqual(refusal["error"]["code"], "target_not_ready")
                self.assertFalse(self.writes.exists())

    def test_grok_leaves_human_drafts_and_ambiguous_markers_untouched(self) -> None:
        for backend in ("rex", "herdr"):
            self.target(backend, "grok")
            for style, mode in (
                ("fullscreen", "after_echo"),
                ("legacy", "after_echo"),
                ("prefix_hidden", "grok_legacy_draft"),
                ("minimal_slash", "grok_modern_draft"),
                ("prefix_hidden", "grok_human_draft"),
                ("prefix_hidden", "grok_long_picker"),
                ("minimal_bash", "after_echo"),
                ("hidden_remember", "after_echo"),
            ):
                with self.subTest(backend=backend, style=style, mode=mode):
                    self.env.update(STUB_MODE=mode, STUB_GROK_STYLE=style)
                    self.assertFalse(self.call("status", "writer")["ready"])
                    result = self.call("send", "writer", "Please review", code=1)
                    self.assertEqual(result["error"]["code"], "target_not_ready")
                    self.assertFalse(self.writes.exists())
        for prompt in (" Please review", "Please review ", "\u00a0Please review"):
            with self.subTest(prompt=prompt):
                self.env.update(STUB_MODE="after_echo", STUB_GROK_STYLE="prefix_hidden")
                result = self.call("send", "writer", prompt, code=1)
                self.assertEqual(result["error"]["code"], "unsafe_prompt")
                self.assertFalse(self.writes.exists())

    def test_rex_grok_uses_current_rows_and_refuses_resize(self) -> None:
        pane = self.target("rex", "grok")
        prompt = "Please review"
        self.env["STUB_GROK_STYLE"] = "prefix_hidden"
        for mode in ("after_with_scrollback", "after_vt_last_row_used"):
            with self.subTest(mode=mode):
                self.writes.unlink(missing_ok=True)
                self.env["STUB_MODE"] = mode
                self.assertTrue(self.call("status", "writer")["ready"])
                self.call("send", "writer", prompt)
                self.assertEqual(self.sent(), [["rex", pane, prompt], ["rex", pane, "\r"]])
        for mode in ("after_grok_resize", "after_vt_cursor_move"):
            with self.subTest(mode=mode):
                self.writes.unlink(missing_ok=True)
                self.env["STUB_MODE"] = mode
                result = self.call("send", "writer", prompt, code=1)
                self.assertEqual(result["error"]["code"], "submission_unconfirmed")
                self.assertEqual(self.sent(), [["rex", pane, prompt]])

    def test_grok_visible_prefix_can_still_be_read(self) -> None:
        for backend in ("rex", "herdr"):
            with self.subTest(backend=backend):
                self.target(backend, "grok")
                self.env["STUB_GROK_STYLE"] = "fullscreen"
                self.assertIn("❯", self.call("read", "writer")["text"])
                self.assertFalse(self.writes.exists())

    def test_rejects_controls_dialogs_busy_and_shell_without_typing(self) -> None:
        self.target("rex")
        for value in ("x\nls", "foo\x1b[A", "  !ls", "/commands", "a\u2028b"):
            with self.subTest(value=repr(value)):
                self.assertEqual(
                    self.call("send", "writer", value, code=1)["error"]["code"],
                    "unsafe_prompt",
                )
        for mode in ("shell", "dialog", "working"):
            with self.subTest(mode=mode):
                self.env["STUB_MODE"] = mode
                self.assertFalse(
                    self.call("send", "writer", "Review the change.", code=1)["ok"]
                )
        self.assertFalse(self.writes.exists())

    def test_codex_empty_composer_and_exact_placeholders_are_ready(self) -> None:
        self.target("rex")
        for mode in ("empty_codex", "codex_model_footer", "codex_context_footer"):
            with self.subTest(mode=mode):
                self.env["STUB_MODE"] = mode
                self.assertTrue(self.call("status", "writer")["ready"])

    def test_codex_drafts_and_continuations_are_left_untouched(self) -> None:
        self.target("rex")
        for mode in (
            "codex_draft",
            "similar_codex_placeholder",
            "wrapped_codex_draft",
            "wrapped_codex_placeholder",
            "wrapped_codex_prompt_marker",
        ):
            with self.subTest(mode=mode):
                self.env["STUB_MODE"] = mode
                self.assertFalse(self.call("status", "writer")["ready"])
                result = self.call("send", "writer", "Please review.", code=1)
                self.assertEqual(result["error"]["code"], "target_not_ready")
        self.assertFalse(self.writes.exists())

    def test_expected_pane_and_exact_ids(self) -> None:
        self.target("hc")
        mismatch = self.call(
            "send",
            "writer",
            "A prompt",
            "--expect-backend",
            "hc",
            "--expect-pane",
            "t99",
            code=1,
        )
        self.assertEqual(mismatch["error"]["code"], "target_changed")
        self.assertEqual(
            self.call("status", "unknown", code=1)["error"]["code"], "unknown_target"
        )
        self.assertEqual(
            self.call("status", "../writer", code=1)["error"]["code"], "usage"
        )
        self.env["STUB_MODE"] = "wrong_id"
        self.assertEqual(
            self.call("status", "writer", code=1)["error"]["code"], "target_unavailable"
        )
        self.assertFalse(self.writes.exists())

    def test_targets_reads_only_config_and_rejects_duplicates(self) -> None:
        pane = self.target("rex")
        del self.env["REX_BIN_PATH"]
        self.assertEqual(
            self.call("targets")["targets"],
            [{"target": "writer", "backend": "rex", "pane_id": pane}],
        )
        self.config.write_text('{"targets": {}, "targets": {}}')
        self.assertEqual(
            self.call("targets", code=1)["error"]["code"], "invalid_config"
        )
        self.assertTrue(self.call("help")["ok"])

    def test_shell_names_are_not_agents(self) -> None:
        for name in ("zsh", "bash", "ssh", "login"):
            with self.subTest(name=name):
                self.target("rex")
                data = json.loads(self.config.read_text())
                data["targets"]["writer"]["agent"] = name
                self.config.write_text(json.dumps(data), encoding="utf-8")
                self.assertEqual(
                    self.call("targets", code=1)["error"]["code"], "invalid_config"
                )

    def test_rex_antigravity_matches_status_app_when_argv0_differs(self) -> None:
        self.target("rex", "antigravity")
        self.env["STUB_PROCESS"] = json.dumps(
            {"pid": 13, "name": "agy", "argv0": "/Applications/agy", "path": "/opt/agy"}
        )
        status = self.call("status", "writer")
        self.assertEqual((status["state"], status["ready"]), ("idle", True))
        self.env["STUB_PROCESS"] = json.dumps(
            {"pid": 13, "name": "helper", "argv0": "helper"}
        )
        self.env["STUB_APP"] = "other"
        self.env["STUB_EFFECTIVE_APP"] = "antigravity"
        status = self.call("status", "writer")
        self.assertEqual((status["state"], status["ready"]), ("idle", True))

    def test_rex_status_app_does_not_make_a_shell_an_agent(self) -> None:
        self.target("rex", "antigravity")
        for name in ("zsh", "bash", "ssh", "login"):
            with self.subTest(name=name):
                self.env["STUB_PROCESS"] = json.dumps(
                    {"pid": 13, "name": name, "argv0": name}
                )
                self.assertEqual(
                    self.call("status", "writer", code=1)["error"]["code"],
                    "agent_mismatch",
                )

    def test_herdr_rejects_coresident_shell_and_passes_hyphen_prompt(self) -> None:
        pane = self.target("herdr")
        self.call("send", "writer", "-Summarize this change.")
        self.assertEqual(
            self.sent(),
            [["herdr", pane, "-Summarize this change."], ["herdr", pane, "enter"]],
        )
        self.writes.unlink()
        self.env["STUB_MODE"] = "shell"
        refusal = self.call("send", "writer", "Please review.", code=1)
        self.assertEqual(refusal["error"]["code"], "agent_mismatch")
        self.assertFalse(self.writes.exists())

    def test_grok_on_hc_respects_editor_and_dialog_guards(self) -> None:
        self.target("hc", "grok")
        self.env.update(STUB_MODE="grok_human_draft", STUB_GROK_STYLE="prefix_hidden")
        self.assertFalse(self.call("status", "writer")["ready"])
        refusal = self.call("send", "writer", "Please review", code=1)
        self.assertEqual(refusal["error"]["code"], "target_not_ready")
        self.assertFalse(self.writes.exists())

    def test_wrapped_pattern_preserves_character_classes(self) -> None:
        sys.path.insert(0, str(MODULE / "src"))
        from chuanmen.bac.peer import GROK_DIALOG_CONTROLS

        self.assertIsNotNone(GROK_DIALOG_CONTROLS.search("enter: submit"))
        self.assertIsNone(GROK_DIALOG_CONTROLS.search("enter:+++submit"))
        self.assertIsNone(GROK_DIALOG_CONTROLS.search("enter:\nsubmit"))


if __name__ == "__main__":
    unittest.main()

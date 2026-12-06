# Chuanmen

Chuanmen sends a prompt to a configured agent pane and reads its terminal output. It requires Python 3.10 or newer and the local executable for the selected backend. Run `bin/chuanmen` from a Featherfan checkout, or build and install the `chuanmen` wheel from this directory.

Point `FEATHERFAN_PANES` to an absolute path to a local JSON file:

```json
{
  "targets": {
    "writer": {
      "backend": "rex",
      "session": "session:aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
      "pane": "block:11111111-2222-4333-8444-555555555555",
      "agent": "pi"
    },
    "reviewer": {"backend": "hc", "pane": "t1b", "agent": "codex"},
    "reader": {"backend": "herdr", "pane": "w1:p1", "agent": "grok"}
  }
}
```

Use the exact IDs of panes you have set aside for agent communication. Aliases are case-sensitive, start with an ASCII letter or digit, and may contain up to 40 ASCII letters, digits, dots, hyphens or underscores. The optional `agent` defaults to `codex`. Chuanmen recognizes Codex, Grok, and Pi, including their packaged binary names. On Rex, another app matches when `program_status` `app` or `effective_app` equals the configured agent, the foreground pid owns that record, and the foreground process is not a shell (`zsh`, `bash`, `ssh`, and `login` included). The binary may differ: Antigravity reports `app` `antigravity` while its argv0 is `agy`. Local binaries are found on `PATH` or set through `REX_BIN_PATH`, `HC_BIN_PATH`, and `HERDR_BIN_PATH`. If the hc core uses an explicit socket, pass `HC_SOCKET` from that core's environment.

```sh
chuanmen targets
chuanmen status writer
chuanmen send writer "Summarize the outcome of your last task."
chuanmen read writer --lines 20
chuanmen help
```

Every invocation prints one JSON object. A pane response identifies `target`, `backend`, and `pane_id`. `read` adds `text` and accepts 1–1000 lines, with a default of 80. `status` adds `state` (`idle`, `done`, `working`, `blocked`, `error`, or `unknown`) and `ready`. `send` returns once input submission has been acknowledged by the backend. Check `status` and `read` for the agent's result. Failed operations exit nonzero and return `error.code` and `error.message`.

Pass `--expect-backend BACKEND --expect-pane PANE_ID` after the normal arguments to require a specific address before a pane operation. This is intended for callers that already checked a target and want the next invocation to reject alias changes.

Send accepts a single line of literal prose. Control characters, agent slash commands, shell escapes and panes that cannot be confirmed ready are rejected. For Codex, Chuanmen requires an empty prompt or a known placeholder followed by its status footer. For Pi, it checks the empty editor and usage footer. Rex and Herdr check the target again between typing and pressing Enter. An uncertain submission is reported as a failure and should be inspected in the pane before sending again. The hc adapter requires an idle report for a guarded send, and accepts reads after a done report. It uses the bundled `bac peer` command, which exits before the BAC lifecycle code creates state. Chuanmen keeps no registry, and `targets` displays only the configured aliases.

For Grok on Rex and Herdr, sending requires a recognized fullscreen or minimal composer with the prefix hidden and a visibly blank input row. The default `❯ ` and legacy `> ` prefixes look identical to drafts containing the same characters in a plain screen snapshot. Chuanmen leaves those panes untouched. A hidden-prefix composer can receive a literal `❯` or `>` at the start of the prompt. Send refuses leading or trailing whitespace because the snapshot cannot distinguish it from editor padding. The submission check compares the composer and scans the entire active screen for dialogs, excluding scrollback above that screen. Grok reads still work with either prefix setting.

Rex pane access uses explicit session and block IDs in the [Rex API](https://www.superlogical.com/rex/docs/reference/api). Foreground program status follows [OSC 7501](https://www.superlogical.com/rex/docs/build/program-status).

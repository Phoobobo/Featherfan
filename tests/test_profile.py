"""Exercise configure against isolated, generated profile files."""

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CHECKOUT = Path(__file__).resolve().parents[1]


class Profile(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="featherfan-profile-test-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.profile = self.root / "isolated profiles" / "worker's profile"
        self.environment = {
            "PATH": os.pathsep.join((str(Path(sys.executable).parent), os.defpath)),
            "FEATHERFAN_PYTHON": sys.executable,
            "PYTHONDONTWRITEBYTECODE": "1",
        }

    def configure(self, *, target="ff-check", backend="herdr", pane="w42:pA", extra=()):
        return subprocess.run(
            [
                str(CHECKOUT / "bin/featherfan"),
                "configure",
                "--dir",
                str(self.profile),
                "--target",
                target,
                "--backend",
                backend,
                *(["--pane", pane] if pane is not None else []),
                "--agent",
                "codex",
                "--port",
                "48516",
                *extra,
            ],
            cwd=self.root,
            env=self.environment,
            capture_output=True,
            check=False,
            text=True,
            timeout=15,
        )

    def public_environment(self, filename):
        # Evaluate only the generated test file and emit public settings and role flags.
        probe = subprocess.run(
            [
                "/bin/sh",
                "-c",
                """
                . "$1"
                printf '%s\\n' "$FEATHERFAN_ZHANGLUO_URL" "${FEATHERFAN_ORDER_TARGETS:-}" \
                    "${FEATHERFAN_PANES:-}" "${SUPERBOT_STATE:-}" \
                    "${FEATHERFAN_ZHANGLUO_TARGETS:-}" "${SUPERBOT_TOKEN+x}" \
                    "${FEATHERFAN_BRIDGE_TOKEN+x}"
                """,
                "sh",
                str(self.profile / filename),
            ],
            cwd=self.root,
            env=self.environment,
            capture_output=True,
            check=False,
            text=True,
            timeout=5,
        )
        self.assertEqual(probe.returncode, 0)
        self.assertFalse(probe.stderr)
        return probe.stdout.splitlines()

    def test_configure_creates_private_profile_and_usable_operator_environment(self):
        result = self.configure()
        self.assertEqual(result.returncode, 0)
        self.assertFalse(result.stderr)
        endpoint = "http://127.0.0.1:48516"
        self.assertEqual(
            json.loads(result.stdout),
            {
                "profile": str(self.profile),
                "target": "ff-check",
                "coordinator": endpoint,
                "dots_configured": False,
            },
        )
        self.assertEqual(stat.S_IMODE(self.profile.stat().st_mode), 0o700)
        self.assertEqual(
            {file.name for file in self.profile.iterdir()},
            {
                "coordinator.sh",
                "operator.sh",
                "panes.json",
            },
        )
        for name in ("coordinator.sh", "operator.sh", "panes.json"):
            self.assertEqual(stat.S_IMODE((self.profile / name).stat().st_mode), 0o600)
        self.assertEqual(
            json.loads((self.profile / "panes.json").read_text()),
            {
                "targets": {
                    "ff-check": {
                        "backend": "herdr",
                        "pane": "w42:pA",
                        "agent": "codex",
                    },
                }
            },
        )
        self.assertEqual(
            self.public_environment("operator.sh"), [endpoint, "", "", "", "", "x", ""]
        )
        self.assertEqual(
            self.public_environment("coordinator.sh"),
            [
                endpoint,
                "ff-check",
                str(self.profile / "panes.json"),
                str(self.profile / "state"),
                "",
                "x",
                "",
            ],
        )

    @unittest.skipUnless(
        sys.version_info >= (3, 11), "Shaohua uses Python 3.11 or newer"
    )
    def test_configure_dots_persists_explicit_origin_callback_and_separate_role(self):
        import tomllib

        session = "session:11111111-2222-4333-8444-555555555555"
        block = "block:ffffffff-eeee-4ddd-8ccc-bbbbbbbbbbbb"
        origin = "https://featherfan.example.invalid"
        callback = "https://dots.example.invalid/registrations/featherfan?example=1"
        result = self.configure(
            backend="rex",
            pane=block,
            extra=(
                "--session",
                session,
                "--dots-origin",
                origin,
                "--dots-callback",
                callback,
                "--dots-port",
                "48765",
            ),
        )
        self.assertEqual(result.returncode, 0)
        self.assertFalse(result.stderr)
        self.assertTrue(json.loads(result.stdout)["dots_configured"])
        self.assertEqual(
            json.loads((self.profile / "panes.json").read_text())["targets"][
                "ff-check"
            ],
            {
                "backend": "rex",
                "pane": block,
                "agent": "codex",
                "session": session,
            },
        )
        bridge_path = self.profile / "bridge.toml"
        for name in ("bridge.toml", "dots.sh"):
            self.assertEqual(stat.S_IMODE((self.profile / name).stat().st_mode), 0o600)
        expected = {
            "public_base_url": origin,
            "redirect_uri": callback,
            "host": "127.0.0.1",
            "port": 48765,
            "db_path": "data/bridge.sqlite3",
        }
        with bridge_path.open(encoding="utf-8") as source:
            public = tomllib.loads(
                "".join(line for line in source if line.partition(" = ")[0] in expected)
            )
        self.assertEqual(public, expected)
        endpoint = "http://127.0.0.1:48516"
        self.assertEqual(
            self.public_environment("dots.sh"),
            [
                endpoint,
                "",
                "",
                "",
                "ff-check",
                "",
                "x",
            ],
        )
        self.assertEqual(
            self.public_environment("coordinator.sh"),
            [
                endpoint,
                "ff-check",
                str(self.profile / "panes.json"),
                str(self.profile / "state"),
                "ff-check",
                "x",
                "x",
            ],
        )
        self.assertFalse((self.profile / "data").exists())
        self.assertFalse((self.profile / "state").exists())

    @unittest.skipUnless(
        sys.version_info >= (3, 11), "Shaohua uses Python 3.11 or newer"
    )
    def test_profile_discards_inherited_routes_and_key_overrides(self):
        disabled = {
            "coordinator.sh": (
                "SUPERBOT_BOT_URL",
                "SUPERBOT_BOT_TOKEN",
                "SUPERBOT_QUOTA_FILE",
                "SUPERBOT_MODEL_FILE",
                "SUPERBOT_BAC_BIN",
                "SUPERBOT_CODEX_BIN",
                "FEATHERFAN_CHUANMEN_BIN",
                "BAC_STATE_DIR",
                "BAC_DATA_DIR",
                "BAC_CONFIG",
                "BAC_ISOLATED_SCOPE",
            ),
            "dots.sh": (
                "SUPERBOT_TOKEN",
                "DOTS_BRIDGE_NO_AUTH",
                "FEATHERFAN_CHUANMEN_ACCESS",
                "FEATHERFAN_CHUANMEN_BIN",
                "DOTS_BRIDGE_OWNER_KEY",
                "DOTS_BRIDGE_API_KEY",
                "DOTS_BRIDGE_STORAGE_KEY",
            ),
            "operator.sh": ("FEATHERFAN_BRIDGE_TOKEN",),
        }
        self.environment.update(
            {key: "inherited-fixture" for keys in disabled.values() for key in keys}
        )
        result = self.configure(
            extra=(
                "--dots-origin",
                "https://featherfan.example.invalid",
                "--dots-callback",
                "https://dots.example.invalid/callback",
            )
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")
        for filename, keys in disabled.items():
            with self.subTest(filename=filename):
                probe = subprocess.run(
                    [
                        "/bin/sh",
                        "-c",
                        """
                        . "$1" || exit 1
                        shift
                        for key; do
                            if printenv "$key" >/dev/null; then printf '%s\\n' "$key"; fi
                        done
                        """,
                        "sh",
                        str(self.profile / filename),
                        *keys,
                    ],
                    cwd=self.root,
                    env=self.environment,
                    capture_output=True,
                    check=False,
                    text=True,
                    timeout=5,
                )
                self.assertEqual(probe.returncode, 0)
                self.assertEqual(probe.stdout, "")
                self.assertFalse(probe.stderr)

    def test_lists_authorized_rex_window_and_associates_a_new_worker(self):
        session = "session:11111111-1111-1111-1111-111111111111"
        window = "window:22222222-2222-2222-2222-222222222222"
        anchor = "block:33333333-3333-3333-3333-333333333333"
        created = "block:44444444-4444-4444-4444-444444444444"
        fake_rex = self.root / "rex"
        fake_agent = self.root / "codex"
        fake_agent.touch(mode=0o700)
        marker = self.root / "created"
        fake_rex.write_text(f"""#!{sys.executable}
import json, sys
from pathlib import Path
args = sys.argv[1:]
marker = Path({str(marker)!r})
scope = ['--session', {session!r}, '--window', {window!r}]
assert args.pop(0) == '--autostart=false'
if args == ['block', 'ls', *scope, '--quiet', '--short=false']:
    print({anchor!r})
    if marker.exists():
        print({created!r})
elif args == ['split', *scope, '--block', {anchor!r}, '--cwd', {str(self.root)!r},
              '--focus=false', '--shell=none', '--json', '--', {str(fake_agent)!r}]:
    marker.touch()
    print(json.dumps({{'block_ids': [{created!r}]}}))
else:
    raise AssertionError(args)
""")
        fake_rex.chmod(0o700)
        self.environment["REX_BIN_PATH"] = str(fake_rex)
        self.environment["PATH"] = str(self.root) + os.pathsep + self.environment["PATH"]
        listed = subprocess.run(
            [str(CHECKOUT / "bin/featherfan"), "panes", "--session", session, "--window", window],
            env=self.environment, capture_output=True, check=True, text=True, timeout=10,
        )
        self.assertEqual(json.loads(listed.stdout), {
            "backend": "rex", "session": session, "window": window, "panes": [anchor],
        })
        self.assertFalse(marker.exists())
        result = self.configure(backend="rex", pane=None, extra=(
            "--create-pane", "--session", session, "--window", window, "--anchor", anchor,
            "--cwd", str(self.root),
        ))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(marker.exists())
        self.assertEqual(json.loads(result.stdout)["pane_id"], created)
        self.assertEqual(json.loads((self.profile / "panes.json").read_text()), {
            "targets": {"ff-check": {"backend": "rex", "session": session, "pane": created, "agent": "codex"}},
        })

    def test_prompt_requires_a_user_selection(self):
        from io import StringIO
        from featherfan.pane_setup import prompt

        panes = ["block:one", "block:two"]  # Already validated by the adapter.
        output = StringIO()
        self.assertEqual(prompt(panes, StringIO("2\n"), output), "block:two")
        self.assertIn("1. block:one", output.getvalue())
        with self.assertRaisesRegex(ValueError, "no pane selected"):
            prompt(panes, StringIO("\n"), StringIO())

    def test_configure_leaves_existing_profile_untouched(self):
        self.assertEqual(self.configure().returncode, 0)
        names = ("coordinator.sh", "operator.sh", "panes.json")
        before = {name: (self.profile / name).stat() for name in names}
        public_config = (self.profile / "panes.json").read_text()
        duplicate = self.configure(target="other-worker", pane="w43:p1")
        self.assertNotEqual(duplicate.returncode, 0)
        self.assertEqual(duplicate.stdout, "")
        self.assertIn("already exists", json.loads(duplicate.stderr)["error"])
        self.assertEqual((self.profile / "panes.json").read_text(), public_config)
        for name, original in before.items():
            after = (self.profile / name).stat()
        self.assertEqual(
            (after.st_ino, after.st_size, after.st_mtime_ns),
            (original.st_ino, original.st_size, original.st_mtime_ns),
        )

    def run_featherfan(self, *args):
        return subprocess.run(
            [str(CHECKOUT / "bin/featherfan"), *args],
            cwd=self.root,
            env=self.environment,
            capture_output=True,
            check=False,
            text=True,
            timeout=15,
        )

    def install_session_rex(self):
        world = {
            "sessions": [
                "session:11111111-1111-1111-1111-111111111111",
                "session:aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
                "session:12121212-3434-4545-8678-9abcdef01234",
                "session:abcdefab-cdef-4abc-8def-0123456789ab",
            ],
            "windows": {
                "session:11111111-1111-1111-1111-111111111111": [
                    "window:22222222-2222-2222-2222-222222222222",
                ],
                "session:aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee": [
                    "window:bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
                ],
                "session:12121212-3434-4545-8678-9abcdef01234": [
                    "window:34343434-3434-4343-8343-434343434343",
                ],
                "session:abcdefab-cdef-4abc-8def-0123456789ab": [
                    "window:bbbbbbbb-cccc-4ddd-8eee-ffffffffffff",
                ],
            },
            "blocks": {
                "window:22222222-2222-2222-2222-222222222222": [
                    "block:33333333-3333-3333-3333-333333333333",
                    "block:44444444-4444-4444-4444-444444444444",
                ],
                "window:bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb": [
                    "block:cccccccc-cccc-4ccc-8ccc-cccccccccccc",
                    "block:dddddddd-dddd-4ddd-8ddd-dddddddddddd",
                ],
                "window:34343434-3434-4343-8343-434343434343": [
                    "block:55555555-5555-4555-8555-555555555555",
                ],
                "window:bbbbbbbb-cccc-4ddd-8eee-ffffffffffff": [
                    "block:66666666-6666-4666-8666-666666666666",
                    "block:77777777-7777-4777-8777-777777777777",
                ],
            },
            "agents": {
                "block:33333333-3333-3333-3333-333333333333": {
                    "pid": 10, "name": "codex", "argv0": "codex", "app": "codex",
                },
                "block:44444444-4444-4444-4444-444444444444": {
                    "pid": 11, "name": "zsh", "argv0": "zsh", "app": "codex",
                },
                "block:cccccccc-cccc-4ccc-8ccc-cccccccccccc": {
                    "pid": 12, "name": "agy", "argv0": "agy", "app": "antigravity",
                },
                "block:dddddddd-dddd-4ddd-8ddd-dddddddddddd": {
                    "pid": 13, "name": "grok", "argv0": "grok", "app": "grok",
                },
                "block:55555555-5555-4555-8555-555555555555": {
                    "pid": 14, "name": "bash", "argv0": "bash", "app": "bash",
                },
                "block:66666666-6666-4666-8666-666666666666": {
                    "pid": 15, "name": "codex", "argv0": "codex", "app": "codex",
                },
                "block:77777777-7777-4777-8777-777777777777": {
                    "pid": 16, "name": "codex-aarch64-apple-darwin", "argv0": "codex", "app": "codex",
                },
            },
        }
        script = "#!" + sys.executable + "\nimport json, sys\nworld = json.loads(" + json.dumps(json.dumps(world)) + ")\n" + REX_SESSION_STUB
        binary = self.root / "rex"
        binary.write_text(script, encoding="utf-8")
        binary.chmod(0o700)
        self.environment["REX_BIN_PATH"] = str(binary)

    def configure_session(self, session, agent=None, directory=None):
        directory = directory or self.profile
        command = [
            "configure", "--dir", str(directory), "--backend", "rex", "--session", session,
            "--target", "ff-check", "--port", "48516",
        ]
        if agent is not None:
            command.extend(["--agent", agent])
        return self.run_featherfan(*command)

    def test_lists_rex_sessions_and_binds_the_only_live_agent(self):
        self.install_session_rex()
        single = "session:11111111-1111-1111-1111-111111111111"
        mixed = "session:aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
        shells = "session:12121212-3434-4545-8678-9abcdef01234"
        listed = self.run_featherfan("sessions")
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertNotIn("block:", listed.stdout)
        self.assertNotIn("window:", listed.stdout)
        payload = json.loads(listed.stdout)
        self.assertEqual(payload["backend"], "rex")
        self.assertEqual(
            [(item["session"], item["agents"]) for item in payload["sessions"]],
            [
                (single, ["codex"]),
                (mixed, ["antigravity", "grok"]),
                ("session:abcdefab-cdef-4abc-8def-0123456789ab", ["codex", "codex"]),
            ],
        )
        self.assertNotIn(shells, listed.stdout)
        wrong = self.configure_session(single, agent="grok")
        self.assertNotEqual(wrong.returncode, 0)
        self.assertEqual(json.loads(wrong.stderr)["error"], "Rex session agents: codex")
        self.assertNotIn("block:", wrong.stderr)
        self.assertNotIn("window:", wrong.stderr)
        bound = self.configure_session(single)
        self.assertEqual(bound.returncode, 0, bound.stderr)
        self.assertNotIn("block:", bound.stdout)
        self.assertEqual(json.loads((self.profile / "panes.json").read_text())["targets"]["ff-check"], {
            "backend": "rex",
            "session": single,
            "pane": "block:33333333-3333-3333-3333-333333333333",
            "agent": "codex",
        })

    def test_multi_agent_session_requires_an_exact_agent_name(self):
        self.install_session_rex()
        mixed = "session:aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
        duplicated = "session:abcdefab-cdef-4abc-8def-0123456789ab"
        missing = self.configure_session(mixed)
        self.assertNotEqual(missing.returncode, 0)
        self.assertEqual(json.loads(missing.stderr)["error"], "Rex session agents: antigravity, grok")
        self.assertNotIn("block:", missing.stderr)
        self.assertNotIn("window:", missing.stderr)
        self.assertFalse(self.profile.exists())
        ambiguous = self.configure_session(duplicated, agent="codex", directory=self.root / "ambiguous")
        self.assertNotEqual(ambiguous.returncode, 0)
        self.assertEqual(json.loads(ambiguous.stderr)["error"], "Rex session agents: codex, codex")
        self.assertNotIn("block:", ambiguous.stderr)
        chosen = self.configure_session(mixed, agent="antigravity", directory=self.root / "chosen")
        self.assertEqual(chosen.returncode, 0, chosen.stderr)
        self.assertEqual(
            json.loads((self.root / "chosen" / "panes.json").read_text())["targets"]["ff-check"],
            {
                "backend": "rex",
                "session": mixed,
                "pane": "block:cccccccc-cccc-4ccc-8ccc-cccccccccccc",
                "agent": "antigravity",
            },
        )

    def test_create_pane_accepts_non_shell_agents_and_maps_antigravity(self):
        session = "session:11111111-1111-1111-1111-111111111111"
        window = "window:22222222-2222-2222-2222-222222222222"
        anchor = "block:33333333-3333-3333-3333-333333333333"
        created = "block:44444444-4444-4444-4444-444444444444"
        record = self.root / "split.json"
        marker = self.root / "created"
        fake_rex = self.root / "rex"
        fake_rex.write_text(
            "#!" + sys.executable + "\n"
            "import json, sys\n"
            "from pathlib import Path\n"
            "args = sys.argv[1:]\n"
            "assert args.pop(0) == '--autostart=false'\n"
            f"scope = ['--session', {session!r}, '--window', {window!r}]\n"
            "if args == ['block', 'ls', *scope, '--quiet', '--short=false']:\n"
            f"    print({anchor!r})\n"
            f"    if Path({str(marker)!r}).exists():\n"
            f"        print({created!r})\n"
            "elif args[:12] == ['split', *scope, '--block', "
            f"{anchor!r}, '--cwd', {str(self.root)!r}, "
            "'--focus=false', '--shell=none', '--json'] and args[12] == '--':\n"
            f"    Path({str(record)!r}).write_text(json.dumps(args))\n"
            f"    Path({str(marker)!r}).touch()\n"
            f"    print(json.dumps({{'block_ids': [{created!r}]}}))\n"
            "else:\n"
            "    raise SystemExit('unexpected ' + json.dumps(args))\n",
            encoding="utf-8",
        )
        fake_rex.chmod(0o700)
        agy = self.root / "agy"
        opencode = self.root / "opencode"
        agy.touch(mode=0o700)
        opencode.touch(mode=0o700)
        self.environment["REX_BIN_PATH"] = str(fake_rex)
        self.environment["PATH"] = str(self.root) + os.pathsep + self.environment["PATH"]
        for name in ("bash", "ssh", "login"):
            with self.subTest(name=name):
                refused = self.run_featherfan(
                    "configure", "--dir", str(self.root / name), "--backend", "rex",
                    "--create-pane", "--session", session, "--window", window,
                    "--anchor", anchor, "--cwd", str(self.root), "--agent", name,
                    "--target", "ff-check",
                )
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn("shells", json.loads(refused.stderr)["error"])
                self.assertFalse(record.exists())
        created_profile = self.root / "created-agent"
        result = self.run_featherfan(
            "configure", "--dir", str(created_profile), "--backend", "rex",
            "--create-pane", "--session", session, "--window", window,
            "--anchor", anchor, "--cwd", str(self.root), "--agent", "antigravity",
            "--target", "ff-check",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(record.read_text())[-1], str(agy))
        self.assertEqual(
            json.loads((created_profile / "panes.json").read_text())["targets"]["ff-check"]["agent"],
            "antigravity",
        )
        marker.unlink()
        record.unlink()
        other = self.root / "other-agent"
        again = self.run_featherfan(
            "configure", "--dir", str(other), "--backend", "rex",
            "--create-pane", "--session", session, "--window", window,
            "--anchor", anchor, "--cwd", str(self.root), "--agent", "opencode",
            "--target", "ff-check",
        )
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(json.loads(record.read_text())[-1], str(opencode))
        self.assertEqual(
            json.loads((other / "panes.json").read_text())["targets"]["ff-check"]["agent"],
            "opencode",
        )

    def test_other_backends_still_require_a_pane(self):
        result = self.run_featherfan(
            "configure", "--dir", str(self.profile), "--backend", "herdr",
            "--agent", "codex", "--target", "ff-check",
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--pane", json.loads(result.stderr)["error"])
        self.assertFalse(self.profile.exists())


REX_SESSION_STUB = r'''
args = sys.argv[1:]
if not args or args.pop(0) != "--autostart=false":
    raise SystemExit("missing autostart")
if args == ["session", "ls", "--quiet", "--short=false"]:
    print("\n".join(world["sessions"]))
elif len(args) == 6 and args[:3] == ["window", "ls", "--session"] and args[4:] == ["--quiet", "--short=false"]:
    print("\n".join(world["windows"][args[3]]))
elif (
    len(args) == 8 and args[:3] == ["block", "ls", "--session"] and args[4] == "--window"
    and args[6:] == ["--quiet", "--short=false"]
):
    print("\n".join(world["blocks"][args[5]]))
elif len(args) == 6 and args[:3] == ["api", "call", "-s"] and args[5] == "-":
    data = json.load(sys.stdin)
    info = world["agents"][data["block_id"]]
    method = args[4]
    if method.endswith(".process"):
        print(json.dumps({
            "foreground": {"pid": info["pid"], "name": info["name"], "argv0": info["argv0"]},
            "last_exit": info.get("last_exit"),
        }))
    elif method.endswith(".program_status"):
        record = {
            "app": info["app"],
            "owner": {"pid": info["pid"], "name": info["name"]},
            "state": "idle",
        }
        if info.get("effective_app"):
            record["effective_app"] = info["effective_app"]
        print(json.dumps({"records": [record]}))
    else:
        raise SystemExit("bad method " + method)
else:
    raise SystemExit("unexpected " + json.dumps(args))
'''


if __name__ == "__main__":
    unittest.main()

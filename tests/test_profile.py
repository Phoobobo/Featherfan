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


if __name__ == "__main__":
    unittest.main()

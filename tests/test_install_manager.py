"""Exercise the portable entry point with a local checkout and a small runtime."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest


REPO = Path(__file__).resolve().parents[1]
BUILD = """#!/bin/sh
set -eu
printf '%s\\n' "$1" > "$1/build-path"
cat > "$1/run" <<'SCRIPT'
#!/bin/sh
set -eu
release=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
cat "$release/message"
for argument do
    printf '<%s>\\n' "$argument"
done
if [ "${1:-}" = exit ]; then
    exit "$2"
fi
SCRIPT
chmod +x "$1/run"
"""


class PortableInstallTest(unittest.TestCase):
    def test_local_install_and_trunk_updates(self):
        with tempfile.TemporaryDirectory(prefix="featherfan-manager-") as directory:
            work = Path(directory).resolve()
            checkout = work / "checkout"
            checkout.mkdir()
            (checkout / "deploy").mkdir()
            for name in ("setup", "deploy/manage.py", "deploy/installed-featherfan"):
                shutil.copyfile(REPO / name, checkout / name)
            (checkout / "deploy" / "build-runtime").write_text(BUILD, encoding="utf-8")

            env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
            env.update(
                PATH=str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", os.defpath),
                FEATHERFAN_AUTO_UPDATE="0",
                FEATHERFAN_UPDATE_SOURCE=str(checkout),
                GIT_CONFIG_GLOBAL=os.devnull,
                GIT_CONFIG_NOSYSTEM="1",
            )

            def run(*args, prefix=None, status=0, auto_update=False):
                current_env = dict(env)
                if prefix is not None:
                    current_env["FEATHERFAN_INSTALL_ROOT"] = str(prefix)
                if auto_update:
                    current_env.pop("FEATHERFAN_AUTO_UPDATE")
                result = subprocess.run(
                    args, cwd=checkout, env=current_env, capture_output=True, text=True, timeout=15,
                )
                self.assertEqual(result.returncode, status, result.stderr + result.stdout)
                return result.stdout

            def commit(message):
                (checkout / "message").write_text(message + "\n", encoding="utf-8")
                run("git", "add", "setup", "deploy", "message")
                run("git", "-c", "user.name=Featherfan fixture", "-c", "user.email=fixture@example.invalid",
                    "-c", "commit.gpgsign=false", "commit", "-qm", message)
                return run("git", "rev-parse", "HEAD").strip()

            def release(prefix, executable, expected):
                self.assertEqual(run(executable, "--version", prefix=prefix), f"Featherfan {expected}\n")
                active = (prefix / "current").resolve(strict=True)
                self.assertEqual(active.parent, prefix / "releases")
                self.assertEqual((active / "build-path").read_text(encoding="utf-8").strip(), str(active))
                return active

            run("git", "init", "-q")
            run("git", "symbolic-ref", "HEAD", "refs/heads/trunk")
            first = commit("one")

            # Model a private prefix that the operator already uses for unrelated files.
            prefix = work / "installed with spaces"
            prefix.mkdir(mode=0o700)
            note = prefix / "private.txt"
            note.write_text("private settings", encoding="utf-8")
            other = work / "existing-settings"
            other.mkdir()
            link = prefix / "settings"
            link.symlink_to(other)
            (prefix / "bin").mkdir()
            private_tool = prefix / "bin" / "private-tool"
            private_tool.write_text("operator command", encoding="utf-8")

            (checkout / "message").write_text("dirty checkout\n", encoding="utf-8")
            (checkout / "not-for-release").write_text("untracked operator input", encoding="utf-8")
            run("sh", "setup", prefix=prefix)
            executable = prefix / "bin" / "featherfan"
            chuanmen = prefix / "bin" / "chuanmen"
            first_release = release(prefix, executable, first)
            self.assertEqual(run(executable, "order", "a b", "--count=3", prefix=prefix), "one\n<order>\n<a b>\n<--count=3>\n")
            self.assertEqual(run(chuanmen, "status", "writer", prefix=prefix), "one\n<chuanmen>\n<status>\n<writer>\n")
            self.assertFalse((first_release / "not-for-release").exists())
            self.assertEqual(note.read_text(encoding="utf-8"), "private settings")
            self.assertEqual(private_tool.read_text(encoding="utf-8"), "operator command")
            self.assertEqual(link.resolve(strict=True), other)

            wrapper_alias = work / "ff"
            wrapper_alias.symlink_to(executable)
            self.assertEqual(run(wrapper_alias, "exit", "7", prefix=prefix, status=7), "one\n<exit>\n<7>\n")
            run("sh", "setup", prefix=prefix)
            self.assertEqual(release(prefix, executable, first), first_release)
            self.assertEqual(list((prefix / "releases").iterdir()), [first_release])

            second = commit("two")
            self.assertIn(second, run(executable, "update", prefix=prefix))
            self.assertNotEqual(release(prefix, executable, second), first_release)
            self.assertEqual(run(chuanmen, "status", "writer", prefix=prefix), "two\n<chuanmen>\n<status>\n<writer>\n")

            daily_prefix = work / "daily"
            run("sh", "setup", prefix=daily_prefix)
            daily = daily_prefix / "bin" / "featherfan"
            release(daily_prefix, daily, second)
            third = commit("three")
            direct = daily_prefix / "bin" / "chuanmen"
            self.assertEqual(run(direct, "status", "writer", prefix=daily_prefix, auto_update=True), "two\n<chuanmen>\n<status>\n<writer>\n")
            self.assertFalse((daily_prefix / ".installer" / "last-checked").exists())
            run(daily, "show", "first", prefix=daily_prefix, auto_update=True)
            deadline = time.monotonic() + 15
            while not (daily_prefix / "current").resolve().name.startswith(third + "-"):
                if time.monotonic() >= deadline:
                    log = daily_prefix / ".installer" / "last-update.log"
                    self.fail(log.read_text(encoding="utf-8") if log.exists() else "daily update did not start")
                time.sleep(0.05)
            release(daily_prefix, daily, third)


if __name__ == "__main__":
    unittest.main()

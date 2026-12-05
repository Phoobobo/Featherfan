"""Exercise normal portable updates with local fixtures and stubbed downloads."""

from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from deploy.portable import launch


API = "https://api.github.com/repos/Phoobobo/Featherfan"
LATEST = API + "/releases/latest"
DOWNLOADS = "https://github.com/Phoobobo/Featherfan/releases/download/v0.2.0"
INSTALLED = "a" * 40
NEXT = "b" * 40


@unittest.skipUnless(sys.version_info >= (3, 12), "portable launcher uses Python 3.12")
class PortableReleaseTest(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.prefix = self.work / "portable prefix"
        self.prefix.mkdir(mode=0o700)
        (self.prefix / "bin").mkdir()
        self.installed = self.prefix / "releases" / INSTALLED
        self.write_manifest(self.installed, INSTALLED)
        self.current = self.prefix / "current"
        self.current.symlink_to(Path("releases") / INSTALLED)
        self.enterContext(patch.object(launch, "BUNDLE", self.installed))
        self.check = self.enterContext(patch.object(launch, "check"))
        self.responses = {}
        self.requests = []
        self.enterContext(patch.object(launch.subprocess, "run", side_effect=self.stub_curl))
        self.output = self.enterContext(redirect_stdout(io.StringIO()))

    def stub_curl(self, command, **options):
        self.assertEqual(command[:2], ["/usr/bin/curl", "--disable"])
        self.assertEqual(command[command.index("--proto") + 1], "=https")
        self.assertEqual(command[command.index("--proto-redir") + 1], "=https")
        self.assertEqual(options["env"], {})
        url = command[-1]
        self.assertEqual("--location" in command, url.startswith(DOWNLOADS))
        timeout = "300" if url.endswith(".tar.gz") else "30"
        self.assertEqual(command[command.index("--max-time") + 1], timeout)
        self.requests.append(url)
        Path(command[command.index("--output") + 1]).write_bytes(self.responses[url])

    def write_manifest(self, bundle, commit):
        bundle.mkdir(parents=True)
        manifest = {"format": 1, "platform": "darwin-arm64", "commit": commit}
        (bundle / "release.json").write_text(json.dumps(manifest), encoding="utf-8")

    def archive(self):
        bundle = self.work / "featherfan-darwin-arm64"
        self.write_manifest(bundle, NEXT)
        archive = self.work / "local.tar.gz"
        with tarfile.open(archive, "w:gz") as payload:
            payload.add(bundle, arcname=bundle.name)
        return archive

    def stub_release(self, commit):
        name = f"featherfan-{commit}-darwin-arm64.tar.gz"
        names = (name + ".sha256", "install-macos.sh", name)
        assets = [{"name": item, "browser_download_url": f"{DOWNLOADS}/{item}"} for item in names]
        record = {"tag_name": "v0.2.0", "draft": False, "prerelease": False, "assets": assets}
        self.responses[LATEST] = json.dumps(record).encode()
        return name

    def assert_activated(self):
        self.assertEqual(self.current.readlink(), Path("releases") / NEXT)
        self.assertTrue(self.installed.is_dir())
        self.check.assert_called_once()

    def test_update_downloads_and_activates_latest_release(self):
        name = self.stub_release(NEXT)
        url = f"{DOWNLOADS}/{name}"
        archive = self.archive().read_bytes()
        digest = hashlib.sha256(archive).hexdigest()
        compare = f"{API}/compare/{INSTALLED}...{NEXT}?per_page=1"
        self.responses[compare] = json.dumps({"status": "ahead", "merge_base_commit": {"sha": INSTALLED}}).encode()
        self.responses[url + ".sha256"] = f"{digest}  {name}\n".encode()
        self.responses[url] = archive

        self.assertEqual(launch.main(str(self.prefix), "featherfan", "update"), 0)
        self.assertEqual(self.requests, [LATEST, compare, url + ".sha256", url])
        self.assert_activated()

    def test_update_skips_downloads_when_source_commit_is_current(self):
        self.stub_release(INSTALLED)

        self.assertEqual(launch.main(str(self.prefix), "featherfan", "update"), 0)
        self.assertEqual(self.requests, [LATEST])
        self.assertIn("already up to date", self.output.getvalue())
        self.assertEqual(self.current.resolve(), self.installed)
        self.check.assert_not_called()

    def test_update_help_is_offline(self):
        self.assertEqual(launch.main(str(self.prefix), "featherfan", "update", "--help"), 0)
        self.assertIn("featherfan update [ARCHIVE SHA256]", self.output.getvalue())
        self.assertEqual(self.requests, [])

    def test_update_with_explicit_archive_and_digest_is_offline(self):
        archive = self.archive()
        digest = hashlib.sha256(archive.read_bytes()).hexdigest().upper()

        self.assertEqual(launch.main(str(self.prefix), "featherfan", "update", str(archive), digest), 0)
        self.assertEqual(self.requests, [])
        self.assert_activated()

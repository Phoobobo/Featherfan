import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch, MagicMock

from featherfan import cli


class FrontDoor(unittest.TestCase):
    def test_module_help_runs_without_coordinator(self):
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run([str(root / "bin/featherfan"), "--help"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0)
        self.assertIn("handoff", result.stdout)

    def test_cli_uses_reviewed_revision_and_literal_plan(self):
        connection = MagicMock()
        response = connection.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"order":{"revision":3}}'
        with patch.object(cli.http.client, "HTTPConnection", return_value=connection), patch("builtins.print"):
            self.assertEqual(cli.main(["plan", "release-1", "read README; verify", "--revision", "2"]), 0)
        method, path, body, _headers = connection.request.call_args.args
        self.assertEqual((method, path), ("POST", "/v1/orders/release-1/plan"))
        self.assertEqual(json.loads(body), {"revision": 2, "plan": "read README; verify"})

    def test_reject_external_coordinator_before_transport(self):
        with patch.dict(os.environ, {"FEATHERFAN_ZHANGLUO_URL": "https://example.invalid"}), patch("builtins.print"):
            self.assertEqual(cli.main(["show", "example"]), 1)

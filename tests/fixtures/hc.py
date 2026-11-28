#!/usr/bin/env python3
"""Single fixture terminal used by the three-module integration test."""
import json
import re
import sys
from pathlib import Path

screen = Path(__file__).with_suffix(".screen")
args = sys.argv[1:]
if args == ["get", "--json", "t1"]:
    print(json.dumps({
        "address": "t1", "state": "live", "reported": True,
        "status": {"app": "codex", "state": "idle"},
        "foreground": {"name": "codex", "pid": 17},
    }))
elif args[:2] == ["read", "--lines"] and args[-1] == "t1":
    if screen.is_file():
        print(screen.read_text())
    print("› Ask Codex to do anything\n ? for shortcuts")
elif args[:6] == ["send", "--if", "idle", "--json", "t1", "--"]:
    prompt = args[6]
    receipt, = set(re.findall(r"\b[0-9a-f]{32}\b", prompt))
    assert "\n" not in prompt and "Compare both revisions" in prompt
    body = "Compare the two revision numbers." if "Propose a plan" in prompt else "Checked head 7 and base 6."
    screen.write_text(f"{prompt}\nFEATHERFAN-RESULT {receipt}\n{body}\nFEATHERFAN-END {receipt}\n")
    print(json.dumps({"started": True}))
else:
    sys.exit("Unexpected arguments for fixture terminal")

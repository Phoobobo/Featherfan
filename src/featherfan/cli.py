"""Send operator requests to the local coordinator, or open one independent module."""
import argparse
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.parse import urlsplit
from uuid import uuid4

MODULES = ("chuanmen", "zhangluo", "shaohua")
ACTIONS = {
    "order": "Open an order for a configured pane",
    "show": "Display the saved order",
    "note": "Record a discussion or review note",
    "propose": "Ask the worker to propose a plan",
    "plan": "Save a revised plan",
    "approve": "Approve and dispatch a particular plan revision",
    "handoff": "Hand an order to another configured target",
    "result": "Collect the worker's plan or result",
    "accept": "Accept a reviewed result",
}


def parser():
    app = argparse.ArgumentParser(prog="featherfan", description="游手好闲 · Featherfan")
    app.add_argument("--version", action="version", version="Featherfan 0.1.0")
    commands = app.add_subparsers(dest="action", required=True)
    for mod, detail in zip(MODULES, ("stateless pane communication", "local coordinator", "Dots bridge")):
        commands.add_parser(mod, help=detail, add_help=False)
    panes = commands.add_parser("panes", help="list exact pane IDs in one authorized Rex window")
    panes.add_argument("--session", required=True, help="exact Rex session ID")
    panes.add_argument("--window", required=True, help="exact Rex window ID")
    commands.add_parser("sessions", help="list Rex sessions that can be taken over")
    configure = commands.add_parser("configure", help="prepare a private profile for one authorized pane")
    configure.add_argument("--dir", type=Path, required=True, help="new private profile directory")
    configure.add_argument("--target", default="ff-accept", help="local alias for this worker")
    configure.add_argument("--backend", required=True, choices=("rex", "herdr", "hc"))
    worker = configure.add_mutually_exclusive_group()
    worker.add_argument("--pane", help="exact authorized worker pane/block ID")
    worker.add_argument("--choose-pane", action="store_true", help="choose a pane interactively in the specified Rex window")
    worker.add_argument("--create-pane", action="store_true", help="start the selected agent in a new split in the specified Rex window")
    configure.add_argument("--session", help="exact Rex session ID; alone, takes over that session's agent")
    configure.add_argument("--window", help="exact Rex window ID for selection or creation")
    configure.add_argument("--anchor", help="exact Rex block ID to split when creating a worker")
    configure.add_argument("--cwd", type=Path, help="absolute working directory for a new worker")
    configure.add_argument("--agent", help="agent running in the target; required when a Rex session has several")
    configure.add_argument("--port", default=47231, type=int, help="Zhangluo loopback port")
    configure.add_argument("--dots-port", type=int, help="Shaohua loopback port (default 8765)")
    configure.add_argument("--dots-origin", help="dedicated public HTTPS origin for OAuth")
    configure.add_argument("--dots-callback", help="exact HTTPS callback from the Dot registration")
    for action, detail in ACTIONS.items():
        cmd = commands.add_parser(action, help=detail, description=detail)
        if action == "order":
            cmd.add_argument("target", help="operator-configured Chuanmen alias")
            cmd.add_argument("brief", help="work to discuss")
            cmd.add_argument("--id", help="stable request ID for retries")
        else:
            cmd.add_argument("id")
        if action in ("plan", "note"):
            cmd.add_argument("text")
        if action == "handoff":
            cmd.add_argument("target")
            cmd.add_argument("--reason", required=True)
        if action in ("approve", "propose", "plan", "handoff", "accept"):
            cmd.add_argument("--revision", type=int, required=True, help="revision returned by show")
    return app


def module_program(name):
    checkout = Path(__file__).resolve().parents[2]
    adjacent = checkout / "bin" / name
    if (checkout / "modules").is_dir() and adjacent.is_file() and os.access(adjacent, os.X_OK):
        return str(adjacent)
    sibling = Path(sys.executable).resolve().parent / name
    if sibling.is_file() and os.access(sibling, os.X_OK):
        return str(sibling)
    return shutil.which(name)


def request(action, args):
    name = args.id if args.id is not None else str(uuid4())
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", name):
        raise ValueError("invalid order id")
    url = urlsplit(os.environ.get("FEATHERFAN_ZHANGLUO_URL", "http://127.0.0.1:47231"))
    try:
        port = url.port
    except ValueError:
        raise ValueError("FEATHERFAN_ZHANGLUO_URL must have a valid port between 1 and 65535") from None
    if (url.scheme != "http" or url.hostname not in {"127.0.0.1", "::1"}
            or (port is not None and not 1 <= port <= 65535)
            or url.username is not None or url.password is not None
            or url.path not in ("", "/") or url.query or url.fragment):
        raise ValueError("FEATHERFAN_ZHANGLUO_URL must be a numeric HTTP loopback origin")
    path = "/v1/orders"
    payload = {}
    if action == "order":
        payload = {"id": name, "target": args.target, "brief": args.brief}
    else:
        path += "/" + name
        if action != "show":
            path += "/" + action
        if hasattr(args, "revision"):
            payload["revision"] = args.revision
        if action == "plan":
            payload["plan"] = args.text
        elif action == "note":
            payload["note"] = args.text
        elif action == "handoff":
            payload.update(target=args.target, reason=args.reason)
    headers = {"Content-Type": "application/json"}
    token = os.environ.get("SUPERBOT_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    connection = http.client.HTTPConnection(url.hostname, 80 if port is None else port, timeout=120)
    try:
        method = "GET" if action == "show" else "POST"
        connection.request(method, path, None if method == "GET" else json.dumps(payload), headers)
        response = connection.getresponse()
        raw = response.read(4 * 1024 * 1024 + 1)
        if len(raw) > 4 * 1024 * 1024:
            raise ValueError(f"coordinator response exceeds 4 MiB (HTTP {response.status})")
        try:
            body = json.loads(raw)
        except ValueError as exc:
            raise ValueError(f"coordinator returned a non-JSON response (HTTP {response.status})") from exc
        if not isinstance(body, dict):
            raise ValueError("coordinator returned an invalid response")
        print(json.dumps(body, ensure_ascii=False, indent=2))
        return 0 if 200 <= response.status < 300 else 1
    finally:
        connection.close()


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        if args and args[0] in MODULES:
            exe = module_program(args[0])
            if not exe:
                raise ValueError("install the optional " + args[0] + " module first")
            os.execv(exe, [exe, *args[1:]])
        options = parser().parse_args(args)
        if options.action == "panes":
            from .pane_setup import list_panes
            items = list_panes(options.session, options.window)
            print(json.dumps({"backend": "rex", "session": options.session, "window": options.window, "panes": items}))
            return 0
        if options.action == "sessions":
            from .pane_setup import list_takeover_sessions
            print(json.dumps({"backend": "rex", "sessions": list_takeover_sessions()}))
            return 0
        if options.action == "configure":
            from .profile import create_profile
            return create_profile(options, module_program)
        return request(options.action, options)
    except subprocess.TimeoutExpired:
        print(json.dumps({"ok": False, "error": "a profile configuration step timed out"}), file=sys.stderr)
        return 1
    except (OSError, ValueError, http.client.HTTPException) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

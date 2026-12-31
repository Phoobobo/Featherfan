"""Prepare a local operator profile; only explicit Rex setup can discover or start a pane."""
import json
import os
from pathlib import Path
import secrets
import shlex
import subprocess
import tempfile
from urllib.parse import urlsplit


def write_env(path, values, *, unset=()):
    with path.open("x", encoding="utf-8") as out:
        os.fchmod(out.fileno(), 0o600)
        for key in unset:
            out.write(f"unset {key}\n")
        for key, value in values.items():
            out.write(f"export {key}={shlex.quote(str(value))}\n")


def create_profile(options, module_program):
    from . import pane_setup
    provision = options.choose_pane or options.create_pane
    takeover = options.pane is None and not provision
    if provision:
        if options.backend != "rex":
            raise ValueError("interactive selection and creation currently require --backend rex")
        pane_setup.scope(options.session, options.window)
    elif takeover:
        if options.window is not None:
            raise ValueError("--window requires --choose-pane or --create-pane")
        if options.backend != "rex" or not options.session:
            raise ValueError("provide --pane, or --backend rex with an exact --session to take over")
    elif options.window is not None:
        raise ValueError("--window requires --choose-pane or --create-pane")
    if not options.create_pane and (options.anchor is not None or options.cwd is not None):
        raise ValueError("--anchor and --cwd require --create-pane")
    if not takeover and not options.agent:
        raise ValueError("--agent is required")
    # Placeholder until creation or selection returns a real block. It is never published.
    agent = options.agent
    pane = "block:00000000-0000-0000-0000-000000000000" if provision else options.pane
    target = {"backend": options.backend, "pane": pane, "agent": agent}
    if options.session:
        target["session"] = options.session
    if not 1 <= options.port <= 65535:
        raise ValueError("choose a port between 1 and 65535")
    if bool(options.dots_origin) != bool(options.dots_callback):
        raise ValueError("supply both --dots-origin and --dots-callback to prepare Dots")
    dots_port = options.dots_port if options.dots_port is not None else 8765
    if options.dots_port is not None and not options.dots_origin:
        raise ValueError("--dots-port requires --dots-origin and --dots-callback")
    if options.dots_origin:
        for is_origin, url in ((True, options.dots_origin), (False, options.dots_callback)):
            parsed = urlsplit(url)
            try:
                parsed_port = parsed.port
            except ValueError:
                raise ValueError("use the HTTPS origin and exact HTTPS registration callback") from None
            if (parsed.scheme != "https" or not parsed.hostname
                    or (parsed_port is not None and not 1 <= parsed_port <= 65535)
                    or parsed.username is not None or parsed.password is not None or parsed.fragment
                    or (is_origin and (parsed.path not in ("", "/") or parsed.query))):
                raise ValueError("use the HTTPS origin and exact HTTPS registration callback")
        if not 1 <= dots_port <= 65535 or options.port == dots_port:
            raise ValueError("choose a valid Shaohua port separate from the coordinator port")
    chuanmen = module_program("chuanmen")
    shaohua = module_program("shaohua") if options.dots_origin else None
    if not chuanmen or (options.dots_origin and not shaohua):
        raise ValueError("install the selected Featherfan modules before configuring the profile")

    profile = options.dir.expanduser().absolute()
    if os.path.lexists(profile):
        raise ValueError("profile path already exists; reuse the profile or choose a new directory")
    if options.create_pane:
        pane_setup.validate_create_pane(options.session, options.window, options.anchor, options.cwd, options.agent)
    if takeover:
        pane, agent = pane_setup.bind_session(options.session, options.agent)
        target["pane"] = pane
        target["agent"] = agent
    profile.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    endpoint = f"http://127.0.0.1:{options.port}"
    # Validate using the actual Chuanmen configuration parser before publishing anything.
    with tempfile.TemporaryDirectory(dir=profile.parent) as temp:
        stage = Path(temp)
        panes = stage / "panes.json"
        panes.write_text(json.dumps({"targets": {options.target: target}}, indent=2) + "\n", encoding="utf-8")
        panes.chmod(0o600)
        check = subprocess.run([chuanmen, "targets"], env={**os.environ, "FEATHERFAN_PANES": str(panes)},
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
        if check.returncode:
            raise ValueError("invalid pane configuration; check the backend, alias, agent and exact pane/session IDs")
        operator = {"FEATHERFAN_ZHANGLUO_URL": endpoint, "SUPERBOT_TOKEN": secrets.token_urlsafe(32)}
        coordinator = {**operator, "FEATHERFAN_ORDER_TARGETS": options.target,
                       "FEATHERFAN_PANES": profile / "panes.json", "SUPERBOT_STATE": profile / "state"}
        write_env(stage / "operator.sh", operator, unset=("FEATHERFAN_BRIDGE_TOKEN",))
        if shaohua:
            bridge = {"FEATHERFAN_ZHANGLUO_TARGETS": options.target,
                      "FEATHERFAN_BRIDGE_TOKEN": secrets.token_urlsafe(32)}
            coordinator.update(bridge)
            write_env(stage / "dots.sh", {**bridge, "FEATHERFAN_ZHANGLUO_URL": endpoint},
                      unset=("SUPERBOT_TOKEN", "DOTS_BRIDGE_NO_AUTH", "FEATHERFAN_CHUANMEN_ACCESS",
                             "FEATHERFAN_CHUANMEN_BIN", "DOTS_BRIDGE_OWNER_KEY", "DOTS_BRIDGE_API_KEY",
                             "DOTS_BRIDGE_STORAGE_KEY"))
            init_env = {k: v for k, v in os.environ.items() if not k.startswith("DOTS_BRIDGE_")}
            init = subprocess.run([shaohua, "--config", str(stage / "bridge.toml"), "init",
                                   "--public-url", options.dots_origin, "--redirect-uri", options.dots_callback,
                                   "--port", str(dots_port)],
                                  env=init_env, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45)
            if init.returncode:
                raise ValueError("could not initialize Shaohua; check the HTTPS origin and registration callback")
        # Let the active release choose its own bundled executables and scope BAC to this state.
        inherited = ("SUPERBOT_BOT_URL", "SUPERBOT_BOT_TOKEN", "SUPERBOT_QUOTA_FILE",
                     "SUPERBOT_MODEL_FILE", "SUPERBOT_BAC_BIN", "SUPERBOT_CODEX_BIN",
                     "FEATHERFAN_CHUANMEN_BIN", "BAC_STATE_DIR", "BAC_DATA_DIR", "BAC_CONFIG",
                     "BAC_ISOLATED_SCOPE")
        if not shaohua:
            inherited += ("FEATHERFAN_BRIDGE_TOKEN", "FEATHERFAN_ZHANGLUO_TARGETS")
        write_env(stage / "coordinator.sh", coordinator, unset=inherited)
        if provision:
            if options.create_pane:
                target["pane"] = pane_setup.create_pane(options.session, options.window, options.anchor,
                                                       options.cwd, options.agent)
            else:
                target["pane"] = pane_setup.choose_pane(options.session, options.window)
        try:
            if provision:
                panes.write_text(json.dumps({"targets": {options.target: target}}, indent=2) + "\n", encoding="utf-8")
            # Publish a complete profile in one rename. An existing nonempty profile is preserved.
            stage.rename(profile)
        except OSError as exc:
            if options.create_pane:
                raise ValueError(f"Rex created {target['pane']} but could not publish the profile; use --pane to associate it") from exc
            raise
    result = {"profile": str(profile), "target": options.target,
              "coordinator": endpoint, "dots_configured": bool(shaohua)}
    if provision:
        result["pane_id"] = target["pane"]
    print(json.dumps(result, ensure_ascii=False))
    return 0

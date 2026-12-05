"""Launcher and offline installer for the macOS arm64 release archive."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

BUNDLE = Path(__file__).resolve().parent
NAME = "featherfan-darwin-arm64"
MODULES = ("chuanmen", "zhangluo", "shaohua")


def metadata(bundle):
    data = json.loads((bundle / "release.json").read_text(encoding="utf-8"))
    if (data.get("format") != 1 or data.get("platform") != "darwin-arm64"
            or not re.fullmatch(r"[0-9a-f]{40}", data.get("commit", ""))):
        raise ValueError("incompatible release manifest")
    return data


def check(bundle, scratch):
    env = {"HOME": str(scratch), "PATH": str(scratch), "TMPDIR": str(scratch)}
    args = [("--version",), ("chuanmen", "help"), ("zhangluo", "--help"), ("shaohua", "--help")]
    for arg in args:
        subprocess.run([bundle / "featherfan", *arg], env=env, cwd=scratch,
                       stdout=subprocess.DEVNULL, check=True, timeout=60)
    subprocess.run([bundle / "bin" / "ff", "--version"], env=env, cwd=scratch,
                   stdout=subprocess.DEVNULL, check=True, timeout=60)


def publish(prefix, bundle, *, initial):
    commit = metadata(bundle)["commit"]
    releases = prefix / "releases"
    destination = releases / commit
    if os.path.lexists(destination):
        raise ValueError(f"release {commit} is already installed")
    with tempfile.TemporaryDirectory(prefix=".stage-", dir=releases) as tmp:
        stage = Path(tmp)
        candidate = stage / "bundle"
        shutil.copytree(bundle, candidate, symlinks=True)
        check(candidate, stage)
        candidate.rename(destination)
        if initial:
            bin_dir = prefix / "bin"
            bin_dir.mkdir(mode=0o700)
            shutil.copy2(destination / "featherfan", bin_dir / "featherfan")
            for name in MODULES:
                (bin_dir / name).symlink_to("featherfan")
        pointer = stage / "current"
        pointer.symlink_to(Path("releases") / commit)
        short = prefix / "bin" / "ff"
        if not os.path.lexists(short):
            short.symlink_to("../current/featherfan")
        pointer.replace(prefix / "current")
    print(f"Installed Featherfan {commit}: {prefix / 'bin' / 'featherfan'}")


def install(raw_prefix):
    path = Path(raw_prefix).expanduser()
    if not path.is_absolute() or path.is_symlink():
        raise ValueError("install requires an absolute, private prefix that is not a symlink")
    prefix = path.resolve()
    if prefix.is_relative_to(BUNDLE):
        raise ValueError("install prefix must be outside the unpacked bundle")
    prefix.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = prefix.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077 or any(prefix.iterdir()):
        raise ValueError("install requires an empty private directory owned by this user (mode 0700)")
    (prefix / "releases").mkdir(mode=0o700)
    publish(prefix, BUNDLE, initial=True)


def update(prefix, archive, digest):
    if not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
        raise ValueError("provide the archive's 64-digit SHA-256 from the trusted release record")
    releases = prefix / "releases"
    if releases.is_symlink() or BUNDLE != releases / metadata(BUNDLE)["commit"]:
        raise ValueError("not a managed portable installation")
    with tempfile.TemporaryDirectory(prefix=".update-", dir=releases) as tmp:
        stage = Path(tmp)
        # Hash the private copy that will actually be extracted, not the caller's file.
        copy = stage / "bundle.tar.gz"
        shutil.copyfile(archive, copy)
        with copy.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest.lower():
                raise ValueError("archive SHA-256 mismatch")
            stream.seek(0)
            with tarfile.open(fileobj=stream, mode="r:gz") as payload:
                payload.extractall(stage / "payload", filter="data")
        publish(prefix, stage / "payload" / NAME, initial=False)


def main(prefix_arg, entry, *argv):
    data = metadata(BUNDLE)
    prefix = Path(prefix_arg) if prefix_arg else None
    if entry == "featherfan":
        if argv == ("--version",):
            print("Featherfan " + data["commit"])
            return 0
        if argv == ("--release-info",):
            print(json.dumps(data, indent=2))
            return 0
        if argv[:1] == ("install",):
            if prefix or len(argv) != 2:
                raise ValueError("usage from the verified, unpacked bundle: ./featherfan install ABS_PREFIX")
            install(argv[1])
            return 0
        if argv[:1] == ("update",):
            if not prefix or len(argv) != 3:
                raise ValueError("usage from an installed prefix: featherfan update ARCHIVE SHA256")
            update(prefix, argv[1], argv[2])
            return 0
    os.environ["PATH"] = str(BUNDLE / "bin") + os.pathsep + (os.environ.get("PATH") or "/usr/bin:/bin")
    if entry == "zhangluo":
        node = BUNDLE / "runtime" / "node" / "bin" / "node"
        os.environ.pop("NODE_OPTIONS", None)
        os.environ.pop("NODE_PATH", None)
        os.execv(node, [node, BUNDLE / "app" / "zhangluo" / "dist" / "cli.js", *argv])
    sys.path[:0] = [str(BUNDLE / "app"), str(BUNDLE / "app" / "site")]
    sys.argv = [entry, *argv]
    if entry == "chuanmen":
        from chuanmen.cli import main as cli
    elif entry == "shaohua":
        from dots_bridge.cli import shaohua_main as cli
    elif entry == "featherfan":
        from featherfan.cli import main as cli
    else:
        raise ValueError(f"unknown entry: {entry}")
    return cli()


if __name__ == "__main__":
    try:
        raise SystemExit(main(*sys.argv[1:]))
    except (OSError, ValueError, subprocess.SubprocessError, tarfile.TarError) as exc:
        print(f"featherfan: {exc}", file=sys.stderr)
        raise SystemExit(1)

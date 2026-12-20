"""Launcher, installer and updater for the macOS arm64 release archive."""
from contextlib import contextmanager
import fcntl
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
REPOSITORY_API = "https://api.github.com/repos/Phoobobo/Featherfan"
LATEST_RELEASE = REPOSITORY_API + "/releases/latest"
RELEASE_DOWNLOADS = "https://github.com/Phoobobo/Featherfan/releases/download"
RELEASE_TAG = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
RELEASE_ARCHIVE = re.compile(r"featherfan-([0-9a-f]{40})-darwin-arm64\.tar\.gz")
UPDATE_USAGE = "Usage from an installed prefix: featherfan update [ARCHIVE SHA256]"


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


@contextmanager
def prefix_lock(prefix):
    lock_path = prefix / ".update.lock"
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _refresh_launcher(destination, bin_dir, stage):
    source = destination / "featherfan"
    target = bin_dir / "featherfan"
    if not source.is_file() or target.is_symlink():
        return
    temp_launcher = stage / "featherfan.next"
    shutil.copy2(source, temp_launcher)
    os.replace(temp_launcher, target)


def publish(prefix, bundle, *, initial):
    commit = metadata(bundle)["commit"]
    releases = prefix / "releases"
    destination = releases / commit
    with prefix_lock(prefix):
        if os.path.lexists(destination):
            current = prefix / "current"
            is_active = current.is_symlink() and current.resolve() == destination.resolve()
            if is_active or (destination / ".ready").is_file():
                raise ValueError(f"release {commit} is already installed")
            if destination.is_symlink() or destination.is_file():
                destination.unlink()
            else:
                shutil.rmtree(destination)
        with tempfile.TemporaryDirectory(prefix=".stage-", dir=releases) as tmp:
            stage = Path(tmp)
            candidate = stage / "bundle"
            shutil.copytree(bundle, candidate, symlinks=True)
            check(candidate, stage)
            (candidate / ".ready").write_text("ok\n", encoding="utf-8")
            candidate.rename(destination)
            bin_dir = prefix / "bin"
            if initial:
                bin_dir.mkdir(mode=0o700)
                shutil.copy2(destination / "featherfan", bin_dir / "featherfan")
                for name in MODULES:
                    (bin_dir / name).symlink_to("featherfan")
            elif bin_dir.is_dir():
                _refresh_launcher(destination, bin_dir, stage)
            pointer = stage / "current"
            pointer.symlink_to(Path("releases") / commit)
            short = bin_dir / "ff"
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


def managed_releases(prefix, commit):
    releases = prefix / "releases"
    if releases.is_symlink() or BUNDLE != releases / commit:
        raise ValueError("not a managed portable installation")
    return releases


def activate_update(prefix, stage, archive, digest, *, expected_commit=None):
    # Hash the private copy that will actually be extracted.
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest.lower():
            raise ValueError("archive SHA-256 mismatch")
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode="r:gz") as payload:
            payload.extractall(stage / "payload", filter="data")
    bundle = stage / "payload" / NAME
    if expected_commit is not None and metadata(bundle)["commit"] != expected_commit:
        raise ValueError("archive source commit does not match the release asset name")
    publish(prefix, bundle, initial=False)


def update(prefix, archive, digest, commit):
    if not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
        raise ValueError("provide the archive's 64-digit SHA-256 from the trusted release record")
    releases = managed_releases(prefix, commit)
    with tempfile.TemporaryDirectory(prefix=".update-", dir=releases) as tmp:
        stage = Path(tmp)
        copy = stage / "bundle.tar.gz"
        shutil.copyfile(archive, copy)
        activate_update(prefix, stage, copy, digest)


def download(url, output, *, timeout, follow_redirects=False):
    args = ["/usr/bin/curl", "--disable", "--fail", "--silent", "--show-error",
            "--proto", "=https", "--proto-redir", "=https", "--connect-timeout", "15",
            "--max-time", str(timeout)]
    if follow_redirects:
        args += ["--location", "--max-redirs", "5"]
    else:
        args += ["--header", "Accept: application/vnd.github+json"]
    subprocess.run([*args, "--output", output, "--", url], env={}, check=True, timeout=timeout + 5)


def latest_release_assets(release):
    tag = release.get("tag_name") if isinstance(release, dict) else None
    if (not isinstance(tag, str) or not RELEASE_TAG.fullmatch(tag)
            or release.get("draft") is not False or release.get("prerelease") is not False):
        raise ValueError("latest GitHub release must have a stable vMAJOR.MINOR.PATCH tag")

    assets = release.get("assets")
    if not isinstance(assets, list) or any(
            not isinstance(asset, dict) or not isinstance(asset.get("name"), str) for asset in assets):
        raise ValueError("invalid GitHub release asset list")
    macos_assets = [
        asset for asset in assets if RELEASE_ARCHIVE.fullmatch(asset["name"].removesuffix(".sha256"))
    ]
    if len(macos_assets) != 2:
        raise ValueError("latest GitHub release must have one macOS arm64 archive and its checksum")
    archive, checksum = sorted(macos_assets, key=lambda asset: asset["name"])
    name = archive["name"]
    match = RELEASE_ARCHIVE.fullmatch(name)
    url = f"{RELEASE_DOWNLOADS}/{tag}/{name}"
    if (not match or checksum["name"] != name + ".sha256"
            or archive.get("browser_download_url") != url
            or checksum.get("browser_download_url") != url + ".sha256"):
        raise ValueError("latest GitHub release assets must be a matching archive and checksum pinned to its tag")
    return name, match[1], url


def update_latest(prefix, commit):
    releases = managed_releases(prefix, commit)
    with tempfile.TemporaryDirectory(prefix=".update-", dir=releases) as tmp:
        stage = Path(tmp)
        record = stage / "latest.json"
        download(LATEST_RELEASE, record, timeout=30)
        name, release_commit, url = latest_release_assets(json.loads(record.read_text(encoding="utf-8")))
        if release_commit == commit:
            print(f"Featherfan {commit} is already up to date")
            return

        ancestry = stage / "ancestry.json"
        # Do not silently replace a newer or divergent build with whatever GitHub marks Latest.
        url_compare = f"{REPOSITORY_API}/compare/{commit}...{release_commit}?per_page=1"
        download(url_compare, ancestry, timeout=30)
        comparison = json.loads(ancestry.read_text(encoding="utf-8"))
        if not isinstance(comparison, dict) or comparison.get("status") != "ahead":
            raise ValueError("latest release is not a successor of the installed commit; use an explicit archive to switch")
        base = comparison.get("merge_base_commit")
        if not isinstance(base, dict) or base.get("sha") != commit:
            raise ValueError("could not verify the installed commit as the update base")

        checksum = stage / (name + ".sha256")
        download(url + ".sha256", checksum, timeout=30, follow_redirects=True)
        digest = re.fullmatch(r"([0-9a-fA-F]{64})  " + re.escape(name) + r"\n?",
                              checksum.read_text(encoding="ascii"))
        if not digest:
            raise ValueError("invalid SHA-256 checksum for the release archive")
        archive = stage / name
        download(url, archive, timeout=300, follow_redirects=True)
        activate_update(prefix, stage, archive, digest[1], expected_commit=release_commit)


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
            if argv[1:] in (("--help",), ("-h",)):
                print(UPDATE_USAGE)
                print("With no arguments, update from the latest stable GitHub release.")
                return 0
            if not prefix or len(argv) not in (1, 3):
                raise ValueError(UPDATE_USAGE)
            if len(argv) == 1:
                update_latest(prefix, data["commit"])
            else:
                update(prefix, argv[1], argv[2], data["commit"])
            return 0
        if argv and argv[0] in MODULES:
            entry, argv = argv[0], argv[1:]
    os.environ["PATH"] = str(BUNDLE / "bin") + os.pathsep + (os.environ.get("PATH") or "/usr/bin:/bin")
    if entry == "zhangluo":
        node = BUNDLE / "runtime" / "node" / "bin" / "node"
        os.environ.pop("NODE_OPTIONS", None)
        os.environ.pop("NODE_PATH", None)
        state_home = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
        state_dir = os.environ.setdefault("SUPERBOT_STATE", str(Path(state_home) / "featherfan" / "zhangluo"))
        os.environ.setdefault("FEATHERFAN_CHUANMEN_BIN", str(BUNDLE / "bin" / "chuanmen"))
        os.environ.setdefault("SUPERBOT_BAC_BIN", str(BUNDLE / "app" / "chuanmen" / "bac" / "bin" / "bac"))
        os.environ.setdefault("BAC_STATE_DIR", str(Path(state_dir) / "bac" / "state"))
        os.environ.setdefault("BAC_DATA_DIR", str(Path(state_dir) / "bac" / "data"))
        os.environ.setdefault("BAC_CONFIG", str(Path(state_dir) / "bac" / "config.toml"))
        os.environ.setdefault("BAC_ISOLATED_SCOPE", "featherfan")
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

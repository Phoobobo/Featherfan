"""Build immutable source releases and switch the stable Featherfan entry point."""

from contextlib import contextmanager
from datetime import date
import fcntl
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import urlsplit
from uuid import uuid4


UPSTREAM = "https://github.com/Phoobobo/Featherfan.git"
TRUNK = "refs/heads/trunk"
UPSTREAM_REF = "refs/featherfan/upstream"
COMMIT = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
RELEASE = re.compile(r"([0-9a-f]{40}(?:[0-9a-f]{24})?)-[a-z0-9_]+")
READY = ".featherfan-ready"
BUILDING = ".featherfan-building"
INSTALLATION_FORMAT = b"featherfan-runtime-v1\n"
WRAPPER = Path("deploy/installed-featherfan")
WRAPPER_SIGNATURE = b"# Featherfan installation launcher v1.\n"


class InstallError(Exception):
    pass


def install_root():
    root = Path(os.environ.get("FEATHERFAN_INSTALL_ROOT") or "~/.local/share/featherfan-runtime").expanduser()
    if not root.is_absolute() or root.is_symlink() or root.resolve() == Path("/"):
        raise InstallError("FEATHERFAN_INSTALL_ROOT must be an absolute private directory")
    return root.resolve()


def plain_directory(path, *, parents=False):
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        raise InstallError(f"expected a directory at {path}")
    path.mkdir(mode=0o700, parents=parents, exist_ok=True)
    require_owned_directory(path)


def plain_file(path):
    return not path.is_symlink() and path.is_file()


def require_owned_directory(path):
    info = path.stat()
    if info.st_uid != os.geteuid() or info.st_mode & 0o022:
        raise InstallError(f"expected a directory owned and writable only by this user at {path}")


def atomic_file(path, content, mode=0o600):
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise InstallError(f"expected a regular file at {path}")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        temp_path = Path(temporary.name)
        try:
            os.fchmod(temporary.fileno(), mode)
            temporary.write(content)
            temporary.close()
            os.replace(temp_path, path)
        finally:
            temp_path.unlink(missing_ok=True)


@contextmanager
def update_lock(root, *, wait=True):
    directory = root / ".installer"
    if not directory.is_dir() or directory.is_symlink():
        raise InstallError("the installer metadata directory is missing or invalid")
    require_owned_directory(directory)
    path = directory / "update.lock"
    if path.exists() and not plain_file(path):
        raise InstallError(f"expected a regular file at {path}")
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            yield None
        else:
            yield descriptor
    finally:
        # A background child may hold the same file description after the parent closes it.
        os.close(descriptor)


def git(*arguments, timeout=30, stdout=subprocess.PIPE, check=True):
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_TERMINAL_PROMPT="0",
        GIT_SSH_COMMAND="ssh -o BatchMode=yes",
    )
    result = subprocess.run(
        ["git", "-c", "core.hooksPath=" + os.devnull, *map(str, arguments)],
        env=env, stdin=subprocess.DEVNULL, stdout=stdout, stderr=subprocess.PIPE,
        timeout=timeout,
    )
    if check and result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise InstallError(f"Git {arguments[0]} failed" + (f": {detail}" if detail else ""))
    return result


def repository(root):
    return root / ".installer" / "repository.git"


def check_metadata(root, *, initialize=False):
    directory = root / ".installer"
    marker = directory / "format"
    if plain_file(marker) and marker.read_bytes() == INSTALLATION_FORMAT:
        return
    if not initialize or any(item.name != "update.lock" for item in directory.iterdir()):
        raise InstallError("the installer metadata directory is already in use")
    runtime = root / "runtime"
    if runtime.exists() or runtime.is_symlink():
        raise InstallError(f"a different runtime directory already exists at {runtime}")
    atomic_file(marker, INSTALLATION_FORMAT)


def repo_git(root, *arguments, **options):
    return git("--git-dir=" + str(repository(root)), *arguments, **options)


def oid(result):
    value = result.stdout.decode("ascii").strip()
    if not COMMIT.fullmatch(value):
        raise InstallError("Git did not return a supported commit ID")
    return value


def prepare_repository(root, commit):
    store = repository(root)
    object_format = "sha1" if len(commit) == 40 else "sha256"
    if store.is_symlink():
        raise InstallError(f"expected a Git repository at {store}")
    if not store.exists():
        format_args = ["--object-format=sha256"] if object_format == "sha256" else []
        git("init", "--bare", "--quiet", "--template=", *format_args, store)
    if not store.is_dir() or repo_git(root, "rev-parse", "--is-bare-repository").stdout.strip() != b"true":
        raise InstallError(f"expected a bare Git repository at {store}")
    configured_format = repo_git(root, "config", "--get", "extensions.objectformat", check=False).stdout.strip()
    if (configured_format or b"sha1") != object_format.encode():
        raise InstallError("the checkout uses a different Git object format from this installation")


def fetch(root, source, refspec):
    repo_git(root, "fetch", "--quiet", "--no-tags", "--no-recurse-submodules", "--update-shallow", "--", source, refspec)


def update_source():
    source = os.environ.get("FEATHERFAN_UPDATE_SOURCE") or UPSTREAM
    if Path(source).is_absolute():
        path = Path(source).resolve(strict=True)
        if path.is_dir():
            return str(path)
    else:
        url = urlsplit(source)
        if (url.scheme in {"https", "ssh"} and url.hostname and url.path
                and not url.password and (url.scheme == "ssh" or not url.username)
                and not url.query and not url.fragment):
            return source
    raise InstallError("FEATHERFAN_UPDATE_SOURCE must be an absolute Git directory or an HTTPS/SSH Git URL")


def release_commit(release):
    match = RELEASE.fullmatch(release.name)
    receipt = release / READY
    run = release / "run"
    if not match or release.is_symlink() or not release.is_dir() or not plain_file(receipt):
        return None
    commit = receipt.read_text(encoding="ascii", errors="replace").strip()
    if commit == match[1] and plain_file(run) and os.access(run, os.X_OK):
        return commit
    return None


def current_release(root):
    current = root / "current"
    if not current.is_symlink():
        if current.exists():
            raise InstallError(f"expected a managed link at {current}")
        return None
    relative = PurePosixPath(os.readlink(current))
    if len(relative.parts) != 2 or relative.parts[0] != "releases":
        raise InstallError("current does not point to a managed Featherfan release")
    release = root / relative
    if release.resolve() != release or not release_commit(release):
        raise InstallError("current points to an unrecognized or incomplete Featherfan release")
    return release


def checked_current(root):
    release = current_release(root)
    if release is None:
        raise InstallError("no Featherfan release is installed")
    return release


def extract_release(root, release, commit):
    with tempfile.TemporaryFile(dir=root / ".installer") as archive:
        repo_git(root, "archive", "--format=tar", commit, stdout=archive)
        archive.seek(0)
        with tarfile.open(fileobj=archive) as source:
            members = source.getmembers()
            for item in members:
                name = PurePosixPath(item.name)
                if (name.is_absolute() or ".." in name.parts or not name.parts
                        or name.parts[0] in {READY, BUILDING, "run"}
                        or not (item.isdir() or item.isfile())):
                    raise InstallError("release contains an unsupported archive entry")
            source.extractall(release, members=members)
    for required in ("setup", "deploy/manage.py", "deploy/build-runtime", WRAPPER):
        if not plain_file(release / required):
            raise InstallError(f"commit {commit} does not contain {required}")


def build_release(root, commit, descriptor):
    releases = root / "releases"
    plain_directory(releases)
    for release in sorted(releases.iterdir()):
        if release_commit(release) == commit:
            return release
        progress = release / BUILDING
        if (RELEASE.fullmatch(release.name) and release.is_dir() and not release.is_symlink()
                and plain_file(progress) and not (release / READY).exists()
                and progress.read_text(encoding="ascii", errors="replace").strip() == release.name):
            shutil.rmtree(release)

    release = Path(tempfile.mkdtemp(prefix=commit + "-", dir=releases))
    try:
        (release / BUILDING).write_text(release.name + "\n", encoding="ascii")
        extract_release(root, release, commit)
        plain_directory(root / "runtime")
        result = subprocess.run(
            ["sh", str(release / "deploy" / "build-runtime"), str(release), str(root)],
            cwd=release, stdin=subprocess.DEVNULL, pass_fds=(descriptor,),
        )
        if result.returncode:
            raise InstallError(f"runtime build for {commit} exited with status {result.returncode}")
        run = release / "run"
        if not plain_file(run) or not os.access(run, os.X_OK):
            raise InstallError("runtime build did not produce an executable run")
        atomic_file(release / READY, (commit + "\n").encode("ascii"))
        (release / BUILDING).unlink()
    except Exception:
        shutil.rmtree(release)
        raise
    return release


def install_wrappers(root, release):
    plain_directory(root / "bin")
    payload = (release / WRAPPER).read_bytes()
    if WRAPPER_SIGNATURE not in payload.splitlines(keepends=True):
        raise InstallError("release contains an unrecognized stable launcher")
    missing = []
    for command in ("featherfan", "chuanmen"):
        destination = root / "bin" / command
        if destination.exists() or destination.is_symlink():
            if (not plain_file(destination)
                    or WRAPPER_SIGNATURE not in destination.read_bytes().splitlines(keepends=True)
                    or not os.access(destination, os.X_OK)):
                raise InstallError(f"a different file already exists at {destination}")
        else:
            missing.append(destination)
    for destination in missing:
        atomic_file(destination, payload, 0o755)


def activate(root, release):
    current_release(root)
    install_wrappers(root, release)
    link = root / (".current-" + uuid4().hex)
    try:
        link.symlink_to(release.relative_to(root))
        os.replace(link, root / "current")
    finally:
        link.unlink(missing_ok=True)


def install(checkout):
    root = install_root()
    commit = oid(git("-C", checkout, "rev-parse", "--verify", "HEAD^{commit}"))
    plain_directory(root, parents=True)
    plain_directory(root / ".installer")
    with update_lock(root) as descriptor:
        plain_directory(root / "bin")
        plain_directory(root / "releases")
        current = current_release(root)
        check_metadata(root, initialize=True)
        prepare_repository(root, commit)
        if current is None or release_commit(current) != commit:
            fetch(root, checkout, commit + ":refs/featherfan/releases/" + commit)
            current = build_release(root, commit, descriptor)
            activate(root, current)
        else:
            install_wrappers(root, current)
        print(f"Installed Featherfan {commit}\n{root / 'bin' / 'featherfan'}")


def check_for_update(root, descriptor):
    current = checked_current(root)
    before = release_commit(current)
    fetch(root, update_source(), "+" + TRUNK + ":" + UPSTREAM_REF)
    after = oid(repo_git(root, "rev-parse", "--verify", UPSTREAM_REF + "^{commit}"))
    if after == before:
        print(f"Featherfan {before} is up to date.")
        return
    ancestry = repo_git(root, "merge-base", "--is-ancestor", before, after, check=False)
    if ancestry.returncode == 1:
        print(f"Featherfan {before} remains installed. Upstream trunk is not a fast-forward.")
        return
    if ancestry.returncode:
        raise InstallError("could not verify upstream commit ancestry")
    release = build_release(root, after, descriptor)
    repo_git(root, "update-ref", "refs/featherfan/releases/" + after, after)
    activate(root, release)
    print(f"Updated Featherfan to {after}.")


def mark_checked(root, today):
    atomic_file(root / ".installer" / "last-checked", (today + "\n").encode("ascii"))


def schedule_daily(root):
    stamp = root / ".installer" / "last-checked"
    today = date.today().isoformat()
    if plain_file(stamp) and stamp.read_text(encoding="ascii").strip() == today:
        return
    with update_lock(root, wait=False) as descriptor:
        if descriptor is None or (plain_file(stamp) and stamp.read_text(encoding="ascii").strip() == today):
            return
        check_metadata(root)
        mark_checked(root, today)
        log_path = root / ".installer" / "last-update.log"
        atomic_file(log_path, b"")
        with log_path.open("ab") as log:
            subprocess.Popen(
                [sys.executable, "-B", str(Path(__file__).resolve()), "_daily", str(root), str(descriptor)],
                stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                start_new_session=True, pass_fds=(descriptor,),
            )


def dispatch(root, args):
    if args and args[0] == "update":
        if args[1:] in (["-h"], ["--help"]):
            print("Usage: featherfan update")
            return
        if len(args) != 1:
            raise InstallError("usage: featherfan update")
        with update_lock(root) as descriptor:
            check_metadata(root)
            mark_checked(root, date.today().isoformat())
            check_for_update(root, descriptor)
        return

    if os.environ.get("FEATHERFAN_AUTO_UPDATE") != "0":
        try:
            schedule_daily(root)
        except (InstallError, OSError, ValueError) as error:
            print(f"featherfan: could not start daily update: {error}", file=sys.stderr)

    release = checked_current(root)
    if args == ["--version"]:
        print(f"Featherfan {release_commit(release)}")
        return
    run_release(release, args)


def run_release(release, args):
    run = str(release / "run")
    os.execv(run, [run, *args])


def main(args):
    if sys.version_info < (3, 9):
        raise InstallError("Python 3.9 or later is required")
    action, address, *remaining = args
    path = Path(address)
    if action == "install":
        install(path)
    elif action == "dispatch":
        dispatch(path, remaining)
    elif action == "direct":
        run_release(checked_current(path), remaining)
    elif action == "_daily":
        descriptor = int(remaining[0])
        os.set_inheritable(descriptor, False)
        check_for_update(path, descriptor)
    else:
        raise InstallError("unrecognized version manager command")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except KeyboardInterrupt:
        print("featherfan: interrupted", file=sys.stderr)
        raise SystemExit(130)
    except (InstallError, OSError, ValueError, tarfile.TarError, subprocess.SubprocessError) as error:
        print(f"featherfan: {error}", file=sys.stderr)
        raise SystemExit(1)

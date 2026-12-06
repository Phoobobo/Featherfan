#!/bin/sh
set -eu
umask 077
[ "$#" -eq 2 ] || { echo 'usage: sh ci/check.sh portable FIRST_ARCHIVE NEXT_ARCHIVE' >&2; exit 2; }
root=$(CDPATH= cd -P -- "$(dirname -- "$0")/.." && pwd -P)
work=$(mktemp -d "${TMPDIR:-/tmp}/featherfan-verify.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
trap 'exit 1' HUP INT TERM
mkdir "$work/home" "$work/no-tools" "$work/tmp"

clean() {
    /usr/bin/env -i HOME="$work/home" PATH="$work/no-tools" TMPDIR="$work/tmp" "$@"
}
sh "$root/deploy/release/prepare-macos.sh" v0.0.1 "$1" "$work/a"
sh "$root/deploy/release/prepare-macos.sh" v0.0.2 "$2" "$work/b"
first=$(/usr/bin/awk 'NR == 1 {print $1}' "$work"/a/*.sha256)
next=$(/usr/bin/awk 'NR == 1 {print $1}' "$work"/b/*.sha256)
[ "$first" != "$next" ]
/usr/bin/sw_vers
/usr/bin/uname -m
printf 'Archive A SHA-256: %s\nArchive B SHA-256: %s\n' "$first" "$next"
prefix="$work/installed with spaces"
ff=$prefix/bin/featherfan
profile=$work/profile

clean /bin/sh -s -- --prefix "$prefix" --archive "$work/a/${1##*/}" < "$work/a/install-macos.sh"
version_a=$(clean "$ff" --version)
clean "$ff" --release-info
clean "$ff" configure --dir "$profile" --backend hc --pane t0portable --agent codex --target ff-portable
cp "$profile/panes.json" "$work/panes-before.json"
clean /usr/bin/env FEATHERFAN_PANES="$profile/panes.json" "$prefix/bin/chuanmen" targets
run_order() {
    # The helper starts and closes only its own loopback server. No host or BAC CLI is called.
    current=$prefix/current
    clean "$current/runtime/node/bin/node" "$root/ci/check-portable-order.mjs" "$current" "$ff" "$profile/state" "$1"
}
run_order create
clean /bin/sh -s -- --update --prefix "$prefix" --archive "$work/b/${2##*/}" < "$work/b/install-macos.sh"
clean /bin/sh -s -- --prefix "$prefix" --archive "$work/b/${2##*/}" < "$work/b/install-macos.sh"
version_b=$(clean "$ff" --version)
[ "$(clean "$prefix/bin/ff" --version)" = "$version_b" ]
[ "$version_a" != "$version_b" ]
clean "$ff" --release-info
cmp "$work/panes-before.json" "$profile/panes.json"
run_order show
clean "$prefix/bin/shaohua" --help >/dev/null
clean "$prefix/bin/zhangluo" --help >/dev/null
printf 'PASS: %s -> %s; pane config and SQLite order preserved; no toolchain on PATH\n' "$version_a" "$version_b"

# Verify a new interactive zsh without touching the caller's startup files.
dotdir="$work/zsh config"
mkdir "$dotdir"
zsh_env() {
    clean /usr/bin/env SHELL=/bin/zsh ZDOTDIR="$dotdir" "$@"
}
archive_b=$work/b/${2##*/}
installer_b=$work/b/install-macos.sh
zsh_env /bin/sh -s -- --no-shell-setup --archive "$archive_b" < "$installer_b"
[ ! -e "$dotdir/.zshrc" ]
printf '%s\n' '# existing local zsh settings' > "$dotdir/.zshrc"
zsh_env /bin/sh -s -- --archive "$archive_b" < "$installer_b"
cp "$dotdir/.zshrc" "$work/zshrc-once"
zsh_env /bin/sh -s -- --archive "$archive_b" < "$installer_b"
cmp "$dotdir/.zshrc" "$work/zshrc-once"
[ "$(/usr/bin/head -n 1 "$dotdir/.zshrc")" = '# existing local zsh settings' ]
zsh_env /bin/zsh -di -c '
    [[ "$(command -v ff)" == "$HOME/.local/share/featherfan-portable/bin/ff" ]] &&
    [[ "$(ff --version)" == "$1" && "$(featherfan --version)" == "$1" ]]
' zsh "$version_b"
# An existing ff earlier on PATH keeps precedence.
printf '#!/bin/sh\nprintf "existing ff\\n"\n' > "$work/no-tools/ff"
chmod 700 "$work/no-tools/ff"
zsh_env /bin/zsh -di -c '[[ "$(ff)" == "existing ff" ]]'
printf 'PASS: zsh PATH setup, ff entry, opt-out and existing command precedence\n'

#!/bin/sh
# Maintainer: prepare release assets from a successful build's archive and SHA-256.
set -eu
umask 077

die() { printf 'Featherfan release: %s\n' "$*" >&2; exit 1; }
[ "$#" -eq 3 ] || die 'usage: sh deploy/release/prepare-macos.sh vMAJOR.MINOR.PATCH ARCHIVE NEW_ASSET_DIRECTORY'
tag=$1
archive=$2
out=$3
here=$(CDPATH= cd -P -- "$(dirname -- "$0")" && pwd -P)
name=${archive##*/}
printf '%s\n' "$tag" | /usr/bin/grep -Eq '^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$' || die 'expected a stable vMAJOR.MINOR.PATCH tag'
printf '%s\n' "$name" | /usr/bin/grep -Eq '^featherfan-[a-f0-9]{40}-darwin-arm64\.tar\.gz$' || die 'expected a commit-named macOS arm64 archive'
commit=${name#featherfan-}
commit=${commit%-darwin-arm64.tar.gz}
actual=$(/usr/bin/shasum -a 256 < "$archive")
digest=${actual%% *}
expected=$(/usr/bin/awk -v name="$name" 'NR == 1 && NF == 2 && $2 == name { print $1 }' "$archive.sha256")
[ "$digest" = "$expected" ] || die 'archive does not match the build checksum'
/bin/mkdir -- "$out"
/bin/cp -- "$archive" "$out/$name"
printf '%s  %s\n' "$digest" "$name" > "$out/$name.sha256"
{
    printf '%s\n' '#!/bin/sh'
    printf '# Featherfan %s (native macOS arm64)\n' "$tag"
    printf "asset_url='%s'\n" "https://github.com/Phoobobo/Featherfan/releases/download/$tag/$name"
    printf "asset_name='%s'\n" "$name"
    printf "asset_sha256='%s'\n" "$digest"
    printf "release_commit='%s'\n" "$commit"
    /bin/cat "$here/install-macos.sh.in"
} > "$out/install-macos.sh"

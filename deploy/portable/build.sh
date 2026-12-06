#!/bin/sh
# Builder only. Installs neither Featherfan nor tools into the caller's home.
set -eu
umask 077

die() { printf 'Featherfan bundle: %s\n' "$*" >&2; exit 1; }
[ "$#" -eq 2 ] || die 'usage: sh deploy/portable/build.sh SOURCE_COMMIT ABS_NEW_OUTPUT_DIRECTORY'
[ "$(uname -s):$(uname -m)" = Darwin:arm64 ] || die 'build on native macOS arm64'
case $2 in /*) ;; *) die 'output path must be absolute' ;; esac
out=$2
here=$(CDPATH= cd -P -- "$(dirname -- "$0")" && pwd -P)
root=$(CDPATH= cd -P -- "$here/../.." && pwd -P)
commit=$(git -C "$root" rev-parse --verify --end-of-options "$1^{commit}")
packaging_commit=$(git -C "$root" rev-parse HEAD)
[ -z "$(git -C "$root" status --porcelain --untracked-files=all -- deploy/portable deploy/runtime-tools)" ] ||
    die 'commit the packaging sources before building a release'
uv=$(command -v uv) || die 'uv is required on the build machine'
. "$here/../runtime-tools"
python_version=3.12.13
name=featherfan-darwin-arm64
work=$(mktemp -d "${TMPDIR:-/tmp}/featherfan-build.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
trap 'exit 1' HUP INT TERM
mkdir -p "$work/home" "$work/tmp" "$work/source" "$work/download"
: > "$work/netrc"

clean() {
    env -i HOME="$work/home" PATH=/usr/bin:/bin TMPDIR="$work/tmp" NETRC="$work/netrc" "$@"
}
uv_run() {
    clean env UV_PYTHON_INSTALL_DIR="$work/python" "$uv" --no-config --cache-dir "$work/uv-cache" "$@"
}

# Only committed app sources enter the artifact. The packaging code is from this checkout.
git -C "$root" archive -o "$work/source.tar" "$commit"
/usr/bin/tar -xf "$work/source.tar" -C "$work/source"
src=$work/source
bundle=$work/$name
mkdir -p "$bundle/app/zhangluo" "$bundle/bin" "$bundle/runtime/node/bin"
install -m 755 "$here/featherfan" "$bundle/featherfan"
cp "$here/launch.py" "$src/LICENSE" "$bundle/"
for mod in ff chuanmen zhangluo shaohua; do
    ln -s ../featherfan "$bundle/bin/$mod"
done
cp -R "$src/src/featherfan" "$src/modules/chuanmen/src/chuanmen" "$src/modules/shaohua/src/dots_bridge" "$bundle/app/"
cp "$src/modules/shaohua/LICENSE" "$bundle/app/SHAOHUA-LICENSE"

uv_run python install --no-bin "$python_version"
python=$(uv_run python find --managed-python --no-python-downloads "$python_version")
cp -R "$(dirname "$(dirname "$python")")" "$bundle/runtime/python"
python=$bundle/runtime/python/bin/python3.12
# Only wheels are accepted; no source build or package code runs during installation.
uv_run pip install --no-python-downloads --python "$python" --target "$bundle/app/site" \
    --index-url https://pypi.org/simple --only-binary :all: --require-hashes -r "$here/shaohua-darwin-arm64.txt"
# Third-party console scripts are not exposed: their shebangs refer to build paths.
rm -rf "$bundle/app/site/bin"

node_asset=node-v$node_version-$node_platform
node_archive=$work/download/$node_asset.tar.gz
clean /usr/bin/curl --disable --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
    --connect-timeout 15 --max-time 300 --retry 2 --output "$node_archive" \
    "https://nodejs.org/dist/v$node_version/$node_asset.tar.gz"
node_actual=$(/usr/bin/shasum -a 256 < "$node_archive")
[ "${node_actual%% *}" = "$node_sha" ] || die 'upstream Node.js checksum mismatch'
/usr/bin/tar -xzf "$node_archive" -C "$work/download"
node_home=$work/download/$node_asset
cp "$node_home/bin/node" "$bundle/runtime/node/bin/"
cp "$node_home/LICENSE" "$bundle/runtime/node/"
zh=$src/modules/zhangluo
(
    cd "$zh"
    clean env PATH="$node_home/bin:/usr/bin:/bin" npm ci --ignore-scripts --include=dev \
        --registry https://registry.npmjs.org --no-audit --no-fund
    clean env PATH="$node_home/bin:/usr/bin:/bin" npm run --ignore-scripts build
)
cp -R "$zh/dist" "$zh/contracts" "$bundle/app/zhangluo/"
cp "$zh/package.json" "$zh/LICENSE" "$zh/NOTICE" "$bundle/app/zhangluo/"

"$python" -I -S -B - "$bundle" "$commit" "$packaging_commit" "$node_version" <<'PY'
import json
from pathlib import Path
import sys

root, commit, packaging_commit, node = sys.argv[1:]
manifest = {"format": 1, "platform": "darwin-arm64", "commit": commit,
            "packaging_commit": packaging_commit, "python": sys.version.split()[0], "node": node}
(Path(root) / "release.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
PY
clean "$bundle/featherfan" --version
clean "$bundle/featherfan" chuanmen help >/dev/null
clean "$bundle/featherfan" zhangluo --help >/dev/null
clean "$bundle/featherfan" shaohua --help >/dev/null

mkdir "$out"
archive=featherfan-$commit-darwin-arm64.tar.gz
COPYFILE_DISABLE=1 /usr/bin/tar -czf "$out/$archive" -C "$work" "$name"
(cd "$out" && /usr/bin/shasum -a 256 "$archive" > "$archive.sha256")
cp "$bundle/release.json" "$out/"
printf '%s\n' "$out/$archive"

#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$root"
if [ "${1:-}" = portable ]; then
    shift
    exec sh ci/check-portable.sh "$@"
fi
python=${FEATHERFAN_TEST_PYTHON:-python3}
(cd modules/zhangluo && npm run check)
featherfan --version
chuanmen help
shaohua --help
"$python" -m unittest discover -s tests -p test_frontdoor.py
"$python" -m unittest discover -s tests -p test_profile.py
"$python" -m unittest discover -s tests -p test_install_manager.py
"$python" -m unittest discover -s tests -p test_portable_release.py
"$python" -m unittest discover -s modules/chuanmen/tests
(cd modules/shaohua && "$python" -m pytest -q tests/test_mcp.py tests/test_progress_mcp.py tests/test_featherfan_mcp.py)
"$python" -m pytest -q tests/test_suite.py

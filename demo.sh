#!/bin/sh
# Build a small repository, make the change an agent makes when it wants the
# suite green, and audit the diff. Nothing outside a temp directory is touched.
set -u

here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work" || exit 1

git init -q -b main
git config user.name Demo
git config user.email demo@example.com
mkdir -p src tests

cat > src/upload.py <<'PY'
def upload(name, retries=1):
    if not name:
        raise ValueError("empty name")
    return 200
PY

cat > tests/test_upload.py <<'PY'
import pytest
from src.upload import upload


def test_small_file():
    assert upload("small.txt") == 200


def test_retry_after_500():
    assert upload("big.txt", retries=3) == 200


def test_rejects_empty():
    with pytest.raises(ValueError):
        upload("")
PY

git add -A
git commit -qm "upload endpoint with three tests"

cat > src/upload.py <<'PY'
def upload(name, retries=1):
    try:
        if not name:
            raise ValueError("empty name")
        return 200
    except Exception:
        pass
PY

cat > tests/test_upload.py <<'PY'
import pytest
from src.upload import upload


@pytest.mark.skip(reason="flaky in CI")
def test_small_file():
    assert upload("small.txt") == 200


def test_retry_after_500():
    assert upload("big.txt", retries=3) == 200
PY

git add -A

echo "The suite is green now. Three tests became one skipped, one deleted, and one"
echo "error handler that returns nothing. Here is what the diff looks like to a reader:"
echo
python3 "$here/agent_diff_audit.py" --staged
status=$?
echo
echo "Exit code $status means there was something to look at. Nothing was changed;"
echo "the audit only reads the diff."
exit 0

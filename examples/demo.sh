#!/bin/sh
# Simulates two machines (alice, bob) on one computer using a temp directory.
# Expected: alice claims (0), bob is refused (3), alice releases (0), bob claims (0).
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
PY=${PYTHON:-python3}
export BUILDLOCK_DIR=$(mktemp -d)/locks
export BUILDLOCK_MACHINES=alice,bob
trap 'rm -rf "$(dirname "$BUILDLOCK_DIR")"' EXIT
bl() { "$PY" -I "$HERE/../buildlock.py" "$@"; }
fail=0
step() { # step <expected> <label> <cmd...>
  want=$1; label=$2; shift 2
  "$@"; got=$?
  echo "-> $label: exit $got (expected $want)"
  [ "$got" -eq "$want" ] || fail=1
}
step 0 "alice claims projects/api" bl claim projects/api --by alice --task "demo edit" --settle 1
step 3 "bob tries the same area"   bl claim projects/api --by bob --task "demo edit" --settle 1
step 0 "alice releases"            bl release projects/api --by alice
step 0 "bob claims"                bl claim projects/api --by bob --task "demo edit" --settle 1
step 0 "bob releases"              bl release projects/api --by bob
[ "$fail" -eq 0 ] && echo "DEMO OK" || echo "DEMO FAILED"
exit "$fail"

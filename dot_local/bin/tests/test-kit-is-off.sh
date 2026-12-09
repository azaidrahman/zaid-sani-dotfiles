#!/bin/bash
# Tests for kit-is-off, the helper that tells a program if kit stopped it.
#
# The helper reads the state files of kit under KIT_STATE_DIR. This script
# makes a temporary state directory for each case. It does not read or write
# the real state directory.
#
# Run: bash dot_local/bin/tests/test-kit-is-off.sh
set -uo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
helper="$here/../executable_kit-is-off"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

fails=0
# check <name> <want exit code> <files to make in the state directory> <arguments...>
check() {
  local name="$1" want="$2" files="$3" got f
  shift 3
  rm -rf "$tmp/state"
  mkdir -p "$tmp/state/off.d"
  for f in $files; do : >"$tmp/state/$f"; done
  KIT_STATE_DIR="$tmp/state" bash "$helper" "$@" 2>/dev/null
  got=$?
  if [[ $got == "$want" ]]; then
    echo "ok   $name"
  else
    echo "FAIL $name: got exit $got, want $want"
    fails=$((fails + 1))
  fi
}

check "no file: on"                  1 ""        x
check "off file: off"                0 "off"     x
check "off file with --core: on"     1 "off"     --core x
check "off.d file with --core: off"  0 "off.d/x" --core x

if ((fails > 0)); then
  echo "$fails failed"
  exit 1
fi
echo "all passed"

#!/bin/bash
# Tests for aerospace-monitor-watch.
#
# A fake aerospace command prints a state from a file and records the other
# commands. The test connects two monitors one at a time and checks that the
# watcher shows the workspaces of the full setup again. It does not use the
# live AeroSpace.
#
# Run: bash dot_local/bin/tests/test-aerospace-monitor-watch.sh
set -uo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

cat >"$tmp/aerospace" <<'EOF'
#!/bin/bash
if [[ $1 == list-workspaces ]]; then
  cat "$FAKE_STATE"
else
  echo "$*" >>"$FAKE_CALLS"
fi
EOF
chmod +x "$tmp/aerospace"

export FAKE_STATE="$tmp/state" FAKE_CALLS="$tmp/calls"
export AEROSPACE="$tmp/aerospace" AEROSPACE_MONITOR_WATCH_DIR="$tmp/snapshots"
export SETTLE_POLLS=2
# shellcheck source=/dev/null
source "$here/../executable_aerospace-monitor-watch"

# setup <state lines...>: set the state, then read it until the watcher saves.
setup() {
  printf '%s\n' "$@" >"$FAKE_STATE"
  for _ in 1 2 3 4; do tick 2>/dev/null; done
}

: >"$FAKE_CALLS"
# The full setup: workspace 2 on the left monitor has the focus, and the right
# monitor shows workspace 7.
setup '1|DELL P2425H (2)|2|true' '2|DELL P2425H (1)|7|false'
# Disconnect both monitors, then connect one. AeroSpace shows workspace 1.
setup '1|DELL P2425H (1)|1|true'
# Connect the second monitor. AeroSpace shows the lowest workspaces, and macOS
# changed the " (N)" suffixes.
: >"$FAKE_CALLS"
setup '1|DELL P2425H (1)|1|true' '2|DELL P2425H (2)|5|false'

got="$(cat "$FAKE_CALLS")"
want="$(printf '%s\n' 'focus-monitor 2' 'workspace 7' 'focus-monitor 1' 'workspace 2')"
if [[ $got == "$want" ]]; then
  echo "ok   the full setup shows its workspaces again after a temporary setup"
else
  echo "FAIL got [$got], want [$want]"
  exit 1
fi

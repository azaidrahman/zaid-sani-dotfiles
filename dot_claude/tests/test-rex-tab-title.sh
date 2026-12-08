#!/usr/bin/env bash
# Tests for the hook rex-tab-title.sh, which gives the Rex tab the title of the
# conversation and keeps a name that a person gave the tab.
#
# The tests start a separate Rex server on a private socket. They never touch
# the live Rex server. Run with bash.
set -u
BASE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HOOK="$BASE/hooks/executable_rex-tab-title.sh"
[ -f "$HOOK" ] || HOOK="$BASE/hooks/rex-tab-title.sh"
fail=0
check() { # label expected actual
	if [ "$2" = "$3" ]; then
		printf 'ok   - %s\n' "$1"
	else
		printf 'FAIL - %s\n      expected: %s\n      actual:   %s\n' "$1" "$2" "$3"
		fail=1
	fi
}

# A Unix socket path must be shorter than 104 bytes, so keep TMP short.
TMP=$(mktemp -d -t rex-title)
SOCK="$TMP/s"
SRV=
cleanup() {
	[ -n "$SRV" ] && kill "$SRV" 2>/dev/null && wait "$SRV" 2>/dev/null
	rm -rf "$TMP"
}
trap cleanup EXIT

# Export REX_SERVER before the server starts. A pane inherits it, and a rex
# call in a pane then reaches the private server.
export REX_SERVER="unix://$SOCK"
: >"$TMP/init.lua"
rex server run --listen "$REX_SERVER" --state-dir "$TMP/state" \
	--restore=false --config "$TMP/init.lua" >"$TMP/server.log" 2>&1 &
SRV=$!
for _ in $(seq 1 50); do
	[ -S "$SOCK" ] && break
	sleep 0.1
done
# Stop if the CLI does not reach the private server. The live server always
# has sessions.
if [ ! -S "$SOCK" ] || [ "$(rex ls --json --autostart=false | jq '[.sessions[]?] | length')" != 0 ]; then
	echo "FAIL - private Rex server not reached, stopping"
	cat "$TMP/server.log"
	exit 1
fi
S=$(rex new t --json | jq -er '.session_id')
W=$(rex window ls -s "$S" --json | jq -er '.windows[0].window_id')
B=$(rex window ls -s "$S" --json | jq -er '.windows[0].layers[0].blocks[0].block_id')

T="$TMP/transcript.jsonl"
add() { # type key value: append one title record to the transcript
	jq -cn --arg t "$1" --arg k "$2" --arg v "$3" '{type: $t, ($k): $v, sessionId: "x"}' >>"$T"
}
label() { rex window inspect -s "$S" "$W" --json | jq -r '.label'; }
hook() {
	jq -cn --arg p "$T" '{transcript_path: $p}' |
		env -u TMUX XDG_STATE_HOME="$TMP/xdg" REX_SESSION="$S" REX_BLOCK="$B" bash "$HOOK"
}

# Each step adds a record, or a person renames the tab, then the hook runs.
# step: action | argument | expected label
while IFS='|' read -r name action arg want; do
	case "$action" in
	ai) add ai-title aiTitle "$arg" ;;
	custom) add custom-title customTitle "$arg" ;;
	rename) rex window rename -s "$S" "$W" "$arg" >/dev/null ;;
	esac
	hook
	check "$name" "$want" "$(label)"
done <<'EOF'
a default label takes the title|ai|first title|first title
a label from the hook takes a new title|ai|second title|second title
a /rename name wins over the generated title|custom|my name|my name
a name from a person stays|rename|by hand|by hand
a name from a person stays after a new title|ai|third title|by hand
a cleared name takes the title again|rename| |my name
a title that starts with a hyphen is not an option|custom|--help me|--help me
EOF

check "the state file is private" "600" "$(stat -f '%Lp' "$TMP/xdg/rex-tab-title/"* 2>/dev/null)"

exit "$fail"

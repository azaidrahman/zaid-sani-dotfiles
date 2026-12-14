#!/usr/bin/env bash
# Tests for the pbcopy of tuicr: dot_config/tuicr/bin/executable_pbcopy.
#
# A stub replaces the real pbcopy (TUICR_PBCOPY), so the tests never change
# the clipboard. The tmux test uses a separate tmux server (tmux -L). The test
# outside tmux runs the script in a pseudo-terminal with the script command.
# Run with bash.
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SHIM="$ROOT/dot_config/tuicr/bin/executable_pbcopy"
fail=0
check() { # label expected actual
	if [ "$2" = "$3" ]; then
		printf 'ok   - %s\n' "$1"
	else
		printf 'FAIL - %s\n      expected: %s\n      actual:   %s\n' "$1" "$2" "$3"
		fail=1
	fi
}

TMP=$(mktemp -d /tmp/tpb.XXXXXX)
SOCK="tpb-$$"
trap 'tmux -L "$SOCK" kill-server 2>/dev/null; rm -rf "$TMP"' EXIT

# The stub keeps the text that it gets, and exits with STUB_STATUS.
cat >"$TMP/stub" <<EOF
#!/usr/bin/env bash
cat >"$TMP/stub.out"
exit \${STUB_STATUS:-0}
EOF
chmod +x "$TMP/stub"
export TUICR_PBCOPY="$TMP/stub"

# The text has two lines and a trailing newline. Each copy must keep all.
printf 'line 1\nline 2\n' >"$TMP/text"
want=$(od -c <"$TMP/text")

# --- outside tmux: OSC 52 goes to /dev/tty ------------------------------------
# The redirect is inside the command: script sends its own stdin through the
# pseudo-terminal, and the end of the file does not get to the shim.
# shellcheck disable=SC2016
outside() { env -u TMUX script -q "$1" bash -c 'bash "$0" <"$1"' "$SHIM" "$TMP/text" >/dev/null </dev/null; }
outside "$TMP/tty.out"
check "outside tmux: the real pbcopy gets the text" "$want" "$(od -c <"$TMP/stub.out")"
osc=$(grep -ao $'\e]52;c;[A-Za-z0-9+/=]*\a' "$TMP/tty.out" | sed $'s/^\e]52;c;//; s/\a$//')
check "outside tmux: the terminal gets OSC 52 with the text" "$want" \
	"$(printf '%s' "$osc" | base64 -d | od -c)"

STUB_STATUS=1 outside /dev/null
check "the exit status is the status of the real pbcopy" "1" "$?"

# --- in tmux: tmux load-buffer -w ----------------------------------------------
tmux -L "$SOCK" -f /dev/null new-session -d -s t \
	"bash '$SHIM' <'$TMP/text'; touch '$TMP/done'; sleep 30"
for _ in $(seq 50); do
	[ -e "$TMP/done" ] && break
	python3 -c 'import time; time.sleep(0.1)'
done
check "in tmux: the tmux buffer gets the text" "$want" \
	"$(tmux -L "$SOCK" show-buffer 2>/dev/null | od -c)"

exit $fail

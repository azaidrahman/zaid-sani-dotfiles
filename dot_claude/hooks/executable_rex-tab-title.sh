#!/usr/bin/env bash
# Claude Code hook: give the Rex tab the title of the conversation.
#
# Claude Code writes its conversation title to the terminal title. Rex shows
# that title on the tab, also after you rename the tab. If Claude Code does
# not write the title, this hook sets the label of the tab. ~/.zshenv does
# not turn the title off, because CLAUDE_CODE_DISABLE_TERMINAL_TITLE also
# stops the program status that Rex shows.
#
# The hook changes the label only when one of these conditions is true:
#
# - The tab has the default label of Rex ("Window" and the last 8 characters
#   of the window ID).
# - The tab has the label that this hook set the last time.
#
# If you rename the tab, the label agrees with neither condition, and the hook
# does not change it again. If you clear the name, Rex sets the default label,
# and the hook names the tab again.
#
# The title is the name that you gave with /rename. If there is no such name,
# the title is the title that Claude Code made from the conversation. Both
# titles are in the transcript.
#
# The hook is connected to Stop. It does nothing outside Rex. It also does
# nothing in tmux, because a tmux server that started in a Rex pane gives the
# REX_* variables of that pane to all of its panes.

# kit: do nothing while this member is off. See ~/.config/kit/README.md.
if "$HOME/.local/bin/kit-is-off" rex-tab-title 2>/dev/null; then exit 0; fi

set -u

# Rex sets REX_BLOCK in each pane. Old versions of Rex also set REX_SESSION.
# The rex CLI accepts a block ID for -s, so REX_BLOCK can take its place.
REX_SESSION=${REX_SESSION:-${REX_BLOCK:-}}
[ -n "$REX_SESSION" ] && [ -n "${REX_BLOCK:-}" ] && [ -z "${TMUX:-}" ] || exit 0
command -v rex >/dev/null 2>&1 && command -v jq >/dev/null 2>&1 || exit 0

INPUT=$(cat 2>/dev/null || true)
TRANSCRIPT=$(printf '%s' "$INPUT" | jq -r '.transcript_path // empty' 2>/dev/null)
[ -n "$TRANSCRIPT" ] && [ -f "$TRANSCRIPT" ] || exit 0

title=$(grep -hE '^\{"type":"(custom-title|ai-title)"' "$TRANSCRIPT" 2>/dev/null |
	jq -rs '(map(select(.type == "custom-title")) | last | .customTitle)
		// (map(select(.type == "ai-title")) | last | .aiTitle) // empty' 2>/dev/null)
# Rex refuses a label with a control character or with more than 128
# characters.
title=$(printf '%s' "$title" | tr -d '[:cntrl:]' | cut -c1-128)
[ -n "$title" ] || exit 0

r() { rex --autostart=false --timeout 3s "$@" 2>/dev/null; }

window=$(r block inspect -s "$REX_SESSION" "$REX_BLOCK" --json | jq -r '.block.window_id // empty')
[ -n "$window" ] || exit 0
label=$(r window inspect -s "$REX_SESSION" "$window" --json | jq -r '.label // empty')

STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/rex-tab-title"
state="$STATE_DIR/$(printf '%s' "$window" | tr -c 'A-Za-z0-9_-' '_')"
last=$(cat "$state" 2>/dev/null || true)

[ "$label" = "$title" ] && exit 0
if [ "$label" != "Window ${window: -8}" ] && [ "$label" != "$last" ]; then
	exit 0 # A person named the tab.
fi

# "--" stops the parse of options, so a title that starts with "-" is a label.
r window rename -s "$REX_SESSION" "$window" -- "$title" >/dev/null || exit 0
# The titles tell what the conversations are about, so only you can read them.
(umask 077 && mkdir -p "$STATE_DIR" && printf '%s' "$title" >"$state") 2>/dev/null

# Remove the records of windows that closed long ago.
find "$STATE_DIR" -maxdepth 1 -type f -mtime +30 -delete 2>/dev/null || true
exit 0

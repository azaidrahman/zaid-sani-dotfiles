#!/usr/bin/env bash
# Tests for prefix+e: the cd of the worktree picker (worktree-picker.sh), the
# tuicr arguments that it gives (--review-args), and the gates of tmux and Rex
# that use them.
#
# A stub tmux replaces tmux, so no tmux server runs. The stub says that zsh
# owns the pane, records each send-keys, and records each popup and message.
# Stubs also replace fzf and tuicr. The fzf stub prints the row of the path in
# FZF_PICK. The tuicr stub records the first PATH entry and its arguments.
# Run with bash.
set -u

# Source-tree names carry the chezmoi `executable_` prefix.
script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PICKER="$script_dir/executable_worktree-picker.sh"
GATE="$script_dir/popups/executable_claude-diff-review.sh"
REX_GATE="$script_dir/../../dot_config/rex/scripts/executable_diff-review.sh"
export WORKTREE_PICKER="$PICKER"

fail=0
check() { # label expected actual
	if [ "$2" = "$3" ]; then
		printf 'ok   - %s\n' "$1"
	else
		printf 'FAIL - %s\n      expected: %s\n      actual:   %s\n' "$1" "$2" "$3"
		fail=1
	fi
}

TMP=$(mktemp -d)
TMP=$(cd "$TMP" && pwd -P)
trap 'rm -rf "$TMP"' EXIT

mkdir -p "$TMP/bin"
cat >"$TMP/bin/tmux" <<EOF
#!/bin/bash
case "\$1" in
display-message) [ "\$2" = -p ] && echo zsh || echo "\$*" >>"$TMP/gate.log" ;;
display-popup) echo "\$*" >>"$TMP/gate.log" ;;
send-keys) echo "\$*" >>"$TMP/send.log" ;;
esac
EOF
cat >"$TMP/bin/fzf" <<'EOF'
#!/bin/bash
awk -F '\t' -v p="$FZF_PICK" '$3 == p'
EOF
# shellcheck disable=SC2016
printf '#!/bin/bash\necho "${PATH%%%%:*} $*" >>"%s/tuicr.log"\n' "$TMP" >"$TMP/bin/tuicr"
chmod +x "$TMP/bin/tmux" "$TMP/bin/fzf" "$TMP/bin/tuicr"
export PATH="$TMP/bin:$PATH"

git init -q "$TMP/repo"
git -C "$TMP/repo" -c user.name=t -c user.email=t@t commit -q --allow-empty -m init
B="$TMP/repo/.worktrees/b"
Q="$TMP/repo/.worktrees/it's"
E="$TMP/repo/.worktrees/café"
git -C "$TMP/repo" worktree add -q -b b "$B"
git -C "$TMP/repo" worktree add -q -b q "$Q"
git -C "$TMP/repo" worktree add -q -b e "$E"

# The cd. Columns: label | fzf pick | expected send-keys calls, joined by ";".
# The é path shows that the guard is an allowlist: the bytes of é are not
# control characters.
while IFS='|' read -r label pick want; do
	: >"$TMP/send.log"
	(cd "$TMP/repo" && FZF_PICK=$pick bash "$PICKER" %1 </dev/null >/dev/null 2>&1)
	check "cd: $label" "$want" "$(paste -sd ';' "$TMP/send.log")"
done <<EOF
a plain path|$B|send-keys -t %1 -l cd -- '$B';send-keys -t %1 C-m
a path with a quote|$Q|
a path with é|$E|
EOF

# --- what tuicr gets: unpushed commits and uncommitted changes ----------------
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
git init -q --bare -b main "$TMP/remote.git"
git init -q -b main "$TMP/seed"
echo a >"$TMP/seed/f"
git -C "$TMP/seed" add f
git -C "$TMP/seed" commit -q -m one
git -C "$TMP/seed" push -q "$TMP/remote.git" main
C="$TMP/clone"
git clone -q "$TMP/remote.git" "$C"
args() { bash "$PICKER" --review-args "$1" | paste -sd ' ' -; }

check "args: no remote and no changes" "" "$(args "$B")"
check "args: pushed and clean" "" "$(args "$C")"
echo b >>"$C/f"
git -C "$C" add f
check "args: a staged change" "-w" "$(args "$C")"
git -C "$C" commit -q -m two
check "args: a commit that is not pushed" "-r origin/main..HEAD" "$(args "$C")"
echo c >>"$C/f"
check "args: commits and changes together" "-r origin/main..HEAD -w" "$(args "$C")"
git -C "$C" switch -q -c topic
check "args: a branch with no upstream uses origin/HEAD" \
	"-r origin/main..HEAD -w" "$(args "$C")"
git -C "$C" checkout -q -- f

# --- the gates give the arguments to tuicr -----------------------------------
: >"$TMP/gate.log"
bash "$GATE" "$C" %1
check "tmux gate: a clean tree with unpushed commits opens the review" \
	"-- bash $PICKER --review $C" "$(grep -o -- '-- bash.*' "$TMP/gate.log")"
# The Rex gate uses the same --review form. tuicr gets the pbcopy of
# ~/.config/tuicr/bin first in its PATH.
: >"$TMP/tuicr.log"
bash "$REX_GATE" "$C" </dev/null >/dev/null 2>&1
check "Rex gate: tuicr opens with the pbcopy for the other Mac" \
	"$HOME/.config/tuicr/bin -r origin/main..HEAD" "$(cat "$TMP/tuicr.log")"
git -C "$C" push -q origin topic:main
: >"$TMP/gate.log"
bash "$GATE" "$C" %1
check "tmux gate: nothing to review shows a message" \
	"display-message prefix+e: no changes and no unpushed commits in clone" \
	"$(cat "$TMP/gate.log")"

exit $fail

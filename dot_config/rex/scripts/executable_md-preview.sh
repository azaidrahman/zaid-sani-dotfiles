#!/usr/bin/env bash
# The markdown picker of tmux prefix+), in a Rex float (md_preview.lua).
#
#   md-preview.sh <pane path> <session id> <block id> [client id]
#   md-preview.sh --list <pane path> <session id> <block id>
#
# The script reads the screen and the scrollback of the pane. It finds each
# path to a .md file that exists. The newest mention is first. Then you pick
# a file in fzf, with a bat render of the file on the right. Enter opens the
# file in a new tab, in `nvim +MarkdownPreview`. Escape closes the float. q
# asks first, as in the tmux picker (~/.tmux/scripts/md-pick.sh).
#
# The client is the Rex app where you pressed the key. nvim gets it in
# REX_MD_CLIENT. markdown-preview.nvim then opens the browser on the Mac of
# that app (open-url.sh), also if this host is not that Mac.
#
# With --list, the script prints the files and exits. A test uses this form.
#
# The script resolves a relative path against the pane path, and then against
# each worktree of the repo. Claude often prints a path that is relative to a
# worktree, while the pane path is the main checkout.
set -euo pipefail

# A message stays this number of seconds, if you do not press a key.
MESSAGE_SECONDS=3

list_only=0
if [[ ${1:-} == --list ]]; then
  list_only=1
  shift
fi

cwd=${1:?pane path required}
session=${2:?session id required}
block=${3:?block id required}
client=${4:-}

# say shows a message, then closes the float.
say() {
  printf '\n  %s\n\n' "$1"
  read -rsn1 -t "$MESSAGE_SECONDS" -p "  Press any key to close." || true
  exit 0
}

# --unwrap joins a long path that the terminal wrapped onto two rows.
text=$(rex capture -s "$session" -b "$block" --unwrap) ||
  say "The pane could not be read."

# Each .md-looking word, the last row first. awk reverses the rows, because
# `tail -r` is not on each system.
hits=$(printf '%s\n' "$text" |
  grep -oE '[[:alnum:]~./_-]+\.md' |
  awk '{ row[NR] = $0 } END { for (i = NR; i > 0; i--) print row[i] }' || true)

roots=("$cwd")
if git -C "$cwd" rev-parse --git-dir >/dev/null 2>&1; then
  while IFS= read -r line; do
    [[ $line == "worktree "* ]] && roots+=("${line#worktree }")
  done < <(git -C "$cwd" worktree list --porcelain 2>/dev/null || true)
fi

# resolve RAW — print the path of the file that RAW names, if it exists.
resolve() {
  local raw=$1 root
  # shellcheck disable=SC2088 # match a literal ~ in the text of the pane
  case "$raw" in
    "~/"*) [[ -f "$HOME/${raw#\~/}" ]] && printf '%s\n' "$HOME/${raw#\~/}" ;;
    /*) [[ -f "$raw" ]] && printf '%s\n' "$raw" ;;
    *)
      for root in "${roots[@]}"; do
        if [[ -f "$root/$raw" ]]; then
          printf '%s\n' "$root/$raw"
          return 0
        fi
      done
      ;;
  esac
  return 0
}

# Keep the first (newest) mention of each file. awk keeps the order.
files=$(while IFS= read -r raw; do
  [[ -n $raw ]] && resolve "$raw"
done <<<"$hits" | awk '!seen[$0]++')

[[ -n $files ]] || say "No .md file path found in this pane."

if ((list_only)); then
  printf '%s\n' "$files"
  exit 0
fi

# short PATH — a label for a row. The float is narrow, so a full path wastes
# the row. If the path goes through a projects/ directory, start the label
# there. If not, replace the home directory with ~.
short() {
  # shellcheck disable=SC2088 # print a literal ~ in the label
  case "$1" in
    */projects/*) printf 'projects/%s\n' "${1#*/projects/}" ;;
    "$HOME"/*) printf '~/%s\n' "${1#"$HOME"/}" ;;
    *) printf '%s\n' "$1" ;;
  esac
}

command -v fzf >/dev/null || say "fzf is not installed on this host."
command -v nvim >/dev/null || say "nvim is not installed on this host."

# q asks before it leaves. The question runs in `execute`, which gives it the
# whole terminal. If you agree, it makes a flag file, and `transform` turns
# the flag into the abort action.
quit_flag=$(mktemp -t md-preview-quit)
rm -f "$quit_flag"
trap 'rm -f "$quit_flag"' EXIT

# Each row is "<label>TAB<full path>". fzf shows field 1, and previews and
# prints field 2.
# shellcheck disable=SC2016 # fzf expands {2} and $(...) in its own shell
sel=$(while IFS= read -r f; do printf '%s\t%s\n' "$(short "$f")" "$f"; done <<<"$files" |
  fzf --reverse --prompt='open md > ' --delimiter='\t' --with-nth=1 \
    --preview='bat --color=always --style=plain {2} 2>/dev/null || cat {2}' \
    --preview-window='right:60%,border-rounded' \
    --bind='focus:transform-preview-label:printf " %s " "$(basename {2})"' \
    --bind="q:execute(printf '\nLeave the markdown picker? [y/N] '; read -r a; [[ \$a == [yY]* ]] && touch '$quit_flag')+transform([[ -f '$quit_flag' ]] && echo abort || echo ignore)") ||
  exit 0
[[ -n $sel ]] || exit 0
file=${sel#*$'\t'}

# Open the file in a new tab of the same session, in the pane path, as tmux
# did. The tab name is md-<file name>.
name=$(basename "$file" .md)
rex window new -s "$session" -c "$cwd" "md-$name" -- \
  env REX_MD_CLIENT="$client" nvim '+MarkdownPreview' "$file" >/dev/null ||
  say "The tab could not be opened."

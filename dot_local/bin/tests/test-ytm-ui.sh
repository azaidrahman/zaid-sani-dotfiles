#!/bin/bash
# Tests for ytm-ui, the script of the Now Playing Alfred UI.
#
# A stub replaces ytm, so no request goes to YouTube Music and nothing plays.
# A second stub replaces ytm-focus, so no focus sound plays.
# Run: bash dot_local/bin/tests/test-ytm-ui.sh
set -uo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
ui="$here/../executable_ytm-ui"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

fails=0
check() {
  if [[ $2 == "$3" ]]; then
    echo "ok   $1"
  else
    echo "FAIL $1: got [$2], want [$3]"
    fails=$((fails + 1))
  fi
}

# The stub logs each call. "json" prints $tmp/state.json, or fails if the file
# does not exist. "thumb" writes a small file.
cat >"$tmp/ytm" <<'EOF'
#!/bin/bash
echo "$* hud=${YTM_HUD:-}" >>"$STUB_LOG"
case "$1" in
  json) [[ -f $STUB_STATE ]] && cat "$STUB_STATE" || { echo "curl: (7) refused" >&2; exit 7; } ;;
  thumb) echo jpg >"$2" ;;
esac
EOF
chmod +x "$tmp/ytm"

# The stub of ytm-focus logs each call. "state" prints $tmp/focus.json, or
# "{}" if the file does not exist.
cat >"$tmp/ytm-focus" <<'EOF'
#!/bin/bash
[[ $1 == state ]] || echo "focus $*" >>"$STUB_LOG"
[[ $1 == state && -f $STUB_FOCUS ]] && cat "$STUB_FOCUS" || echo '{}'
EOF
chmod +x "$tmp/ytm-focus"
export YTM_FOCUS_BIN="$tmp/ytm-focus" STUB_FOCUS="$tmp/focus.json"

export YTM_BIN="$tmp/ytm" YTM_UI_CACHE="$tmp/cache" STUB_LOG="$tmp/log" STUB_STATE="$tmp/state.json"
# Nothing matches this pattern, so the app is "not running".
export YTM_APP_PATTERN="no-such-app-$$"
# This defaults domain does not exist, so the mini player counts as shown.
export YTM_MINI_DOMAIN="com.zaid.ytm-ui-test-$$"

cat >"$STUB_STATE" <<'EOF'
{"track":{"video":{"title":"Midnight City","author":"M83"},"music":{"album":"Hurry Up, We're Dreaming"}},
 "state":{"id":"abc_DEF-123","accent":"#877787","playing":true,"progress":83.6,"duration":244,"liked":true,"disliked":false,"loop":true},
 "volume":64}
EOF

out="$(bash "$ui" pulse)"
get() { jq -r ".update.ids.$1" <<<"$out"; }
check "title" "$(get title.text)" "Midnight City"
check "artist and album" "$(get artist.text) / $(get album.text)" "M83 / Hurry Up, We're Dreaming"
check "times" "$(get pos.text) $(get rem.text)" "1:23 -2:40"
check "progress" "$(get bar.progress | cut -c1-5)" "0.342"
check "playing shows pause" "$(get play.image.src)" "pause.fill"
check "liked" "$(get like.image.src) $(get like.contenttintcolour)" "heart.fill systemRedColor"
check "repeat on" "$(get repeat.opacity)" "1"
check "volume" "$(get vol.progress) $(get volnum.text)" "0.64 64"
check "mini player shown" "$(get mini.image.src) $(get mini.tooltip)" "pip.exit Hide the mini player (M)"
check "album art file" "$(get art.image.src)" "$tmp/cache/abc_DEF-123.jpg"
check "the backdrop is a gradient file for the accent colour" \
  "$(get backdrop.image.src) $(test -s "$tmp/cache/bg-877787.png" && echo made)" \
  "$tmp/cache/bg-877787.png made"
check "no focus sound gives an empty line" "$(get focus.text)" " "

# Hyper+m hides the panel while the pulse runs, and opens it when the mark is old.
check "state while open" "$(bash "$ui" state)" "close"
touch -t 202001010000 "$tmp/cache/panel-open"
check "state when closed" "$(bash "$ui" state)" "open"

# The art of a track is fetched one time only.
bash "$ui" pulse >/dev/null
check "art fetched once" "$(grep -c '^thumb' "$STUB_LOG")" "1"

# "do" runs the command without the HUD, then prints the update.
: >"$STUB_LOG"
out="$(bash "$ui" do vol-up)"
check "do runs the command" "$(head -1 "$STUB_LOG")" "vol-up hud=0"
check "do prints the update" "$(get volnum.text)" "64"

# A focus key goes to ytm-focus. ytm gets only the read of the state.
echo '{"title": "Rain", "mood": "water", "paused": false, "volume": 45}' >"$STUB_FOCUS"
: >"$STUB_LOG"
out="$(bash "$ui" do focus vol up)"
check "a focus key runs ytm-focus, and ytm only reads" "$(tr '\n' '|' <"$STUB_LOG")" "focus vol up|json hud=|"
check "the focus sound shows" "$(get focus.text)" "Rain · 45%"

# If the app does not run, toggle opens it, and the panel says why it is empty.
# The focus sound plays apart from the app, so its line stays.
rm "$STUB_STATE"
: >"$STUB_LOG"
out="$(bash "$ui" do toggle)"
check "toggle opens the app" "$(head -1 "$STUB_LOG")" "tray hud=0"
check "not running" "$(get title.text)" "YouTube Music is not running"
check "the focus sound shows with no app" "$(get focus.text)" "Rain · 45%"

if ((fails > 0)); then
  echo "$fails failed"
  exit 1
fi
echo "all passed"

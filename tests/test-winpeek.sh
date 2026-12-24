#!/usr/bin/env bash
# Tests for winpeek (dot_local/bin/executable_winpeek).
#
# The tests use stubs for aerospace, screencapture, osascript, and magick.
# They do not focus windows, take screenshots, or read app icons.
#
# Run with: bash tests/test-winpeek.sh
set -u
repo_root=$(cd "$(dirname "$0")/.." && pwd)
WINPEEK="$repo_root/dot_local/bin/executable_winpeek"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
fail=0

mkdir -p "$TMP/bin"
export WINPEEK_CACHE="$TMP/cache"
export PANEL_LIB="$repo_root/dot_local/share/alfred-lists/panel.sh"
export PATH="$TMP/bin:/usr/bin:/bin:/usr/sbin:/sbin"

# The stub of aerospace prints $TMP/windows.json, or fails if the file is
# missing. $TMP/focused holds "<window id> <pid>" of the focused window. The
# stub logs each focus.
cat > "$TMP/bin/aerospace" <<EOF
#!/bin/bash
case "\$*" in
  # If there is a file next.json, it is the list for the next call.
  *--all*) cat "$TMP/windows.json" 2>/dev/null || exit 1
    [ -e "$TMP/next.json" ] && mv "$TMP/next.json" "$TMP/windows.json"; exit 0 ;;
  list-monitors*) cat "$TMP/monitors.json" 2>/dev/null ;;
  *--focused*app-pid*) cat "$TMP/focused" 2>/dev/null ;;
  *--focused*) cut -d' ' -f1 "$TMP/focused" 2>/dev/null ;;
  focus*) echo "\$*" >> "$TMP/focus.log" ;;
  # Window 30 closes. The other windows stay, as if the app asks a question.
  close*30) jq -c 'map(select(."window-id" != 30))' "$TMP/windows.json" > "$TMP/w" && mv "$TMP/w" "$TMP/windows.json" ;;
esac
EOF
# The stub of screencapture writes the window ID to the file. It fails for
# the IDs in $TMP/fail.
cat > "$TMP/bin/screencapture" <<EOF
#!/bin/bash
id=\${@: -2:1}; out=\${@: -1}
grep -qx "\$id" "$TMP/fail" 2>/dev/null && exit 1
echo "\$id" > "\$out"
EOF
# The stub of osascript has three modes. With no arguments after the JXA
# script, it prints $TMP/cg.json (the window list of macOS). With arguments,
# it writes an icon "<dir>/<pid>.png" for each pid and logs the pids. Other
# calls go to a log.
cat > "$TMP/bin/osascript" <<EOF
#!/bin/bash
if [ "\${1:-}" = "-l" ]; then
  # The request to quit an app: -l JavaScript -e <script> <pid>
  # The modes of the Vivaldi windows: -l JavaScript -e <script> <bundle ID>
  [ "\$3" = "-e" ] && [ "\$5" = com.vivaldi.Vivaldi ] && { cat "$TMP/modes.json" 2>/dev/null; exit; }
  [ "\$3" = "-e" ] && { kill "\$5"; exit 0; }
  [ \$# -le 3 ] && { cat "$TMP/cg.json" 2>/dev/null; exit 0; }
  shift 3; dir=\$1; shift
  for pid in "\$@"; do echo "icon \$pid" > "\$dir/\$pid.png"; echo "\$pid" >> "$TMP/icons.log"; done
  exit 0
fi
echo "\$*" >> "$TMP/osascript.log"
EOF
# The stub of magick adds the text of the icon (the argument after "(") to
# the text of the screenshot (the first argument). The output is the last
# argument.
cat > "$TMP/bin/magick" <<'EOF'
#!/bin/bash
shot=$1
while [ "$1" != "(" ]; do shift; done
{ cat "$shot"; cat "$2"; } > "${@: -1}"
EOF
# The stub of sips makes the small copy: "sips -Z <size> <file> --out <copy>".
cat > "$TMP/bin/sips" <<'EOF'
#!/bin/bash
cp "$3" "$5"
EOF
chmod +x "$TMP/bin/"*

# The macOS window list. It repeats AeroSpace window 30 and has a Wine window
# (77), a helper window with no title (78), and a small window (79).
cat > "$TMP/cg.json" <<'EOF'
[{"id":30,"pid":3,"owner":"Vivaldi","title":"Docs","w":800,"h":600},
 {"id":77,"pid":500,"owner":"Game.exe","title":"Game","w":960,"h":572},
 {"id":78,"pid":501,"owner":"Helper","title":"","w":800,"h":600},
 {"id":79,"pid":502,"owner":"Tiny","title":"Tip","w":50,"h":20}]
EOF

check() { # name expected actual
  if [ "$2" = "$3" ]; then
    echo "ok   $1"
  else
    echo "FAIL $1"; echo "  expected: $2"; echo "  actual:   $3"; fail=1
  fi
}

win() { # id workspace pid app title [bundle id]
  printf '{"window-id":%s,"workspace":"%s","app-pid":%s,"app-name":"%s","app-bundle-id":"%s","app-bundle-path":"/Applications/%s.app","window-title":"%s"}' \
    "$1" "$2" "$3" "$4" "${6:-com.test.$4}" "$4" "$5"
}

echo "[$(win 30 web 3 Vivaldi Docs),$(win 10 2 1 Slack ''),$(win 20 10 2 Rex shell),$(win 40 1 4 Mail Inbox)]" \
  > "$TMP/windows.json"
echo "40 4 com.test.Mail" > "$TMP/focused"

# A capture writes one screenshot for each window, with the app icon on it.
"$WINPEEK" capture
check "capture writes one file for each window, Wine window too" 5 "$(ls "$WINPEEK_CACHE"/*.jpg | wc -l | tr -d ' ')"
check "capture adds the app icon to the screenshot" "77 icon 500" "$(cat "$WINPEEK_CACHE"/77.*.jpg | tr '\n' ' ' | sed 's/ $//')"

# The next captures add new screenshots. A capture removes a screenshot one
# minute after a newer one replaced it, and keeps the old one of a window that it cannot capture. It
# removes the screenshot of a closed window and the icon of an app that quit.
# It does not read the icons again.
old10=$(ls "$WINPEEK_CACHE"/10.*.jpg)
old20=$(ls "$WINPEEK_CACHE"/20.*.jpg)
echo older > "$WINPEEK_CACHE/10.1.jpg"
touch -t "$(date -v-2M +%Y%m%d%H%M.%S)" "$old10" "$WINPEEK_CACHE/10.1.jpg"
echo 20 > "$TMP/fail"
: > "$TMP/icons.log"
echo "[$(win 30 web 3 Vivaldi Docs),$(win 10 2 1 Slack ''),$(win 20 10 2 Rex shell)]" > "$TMP/windows.json"
"$WINPEEK" capture
check "capture removes a screenshot one minute after its replacement, not before" "2 yes gone 2" \
  "$(ls "$WINPEEK_CACHE"/10.*.jpg | wc -l | tr -d ' ') $([ -e "$old10" ] && echo yes) $([ -e "$WINPEEK_CACHE/10.1.jpg" ] || echo gone) $(ls "$WINPEEK_CACHE"/30.*.jpg | wc -l | tr -d ' ')"
check "a failed capture keeps the old screenshot" "$old20" "$(ls "$WINPEEK_CACHE"/20.*.jpg)"
check "capture removes the screenshot of a closed window" "" "$(ls "$WINPEEK_CACHE"/40.*.jpg 2>/dev/null)"
check "capture reads only new icons, and removes the icon of an app that quit" " 1 2 3 500" \
  "$(cat "$TMP/icons.log") $(cd "$WINPEEK_CACHE/icons" && ls | sed 's/.png//' | sort -n | tr '\n' ' ' | sed 's/ $//')"

# The list, after a recent full capture. Window 10 has no screenshot. Window
# 40 has no screenshot, and its capture fails.
echo 40 > "$TMP/fail"
echo "[$(win 30 web 3 Vivaldi Docs),$(win 10 2 1 Slack ''),$(win 20 10 2 Rex shell),$(win 40 1 4 Mail Inbox)]" \
  > "$TMP/windows.json"
rm -f "$WINPEEK_CACHE"/10.*.jpg
shots30=$(ls "$WINPEEK_CACHE"/30.*.jpg)
touch "$WINPEEK_CACHE/last-capture"
out=$("$WINPEEK" list)
# The Wine window comes after the workspaces and its arg carries its pid. The
# list skips the repeated window, the helper window, and the small window.
check "list: numbered workspaces in number order, named, not tiled, focused last" \
  "10 20 30 77/500 40" "$(jq -r '[.items[].arg] | join(" ")' <<<"$out")"
check "list: a window that AeroSpace does not manage says so" "Not tiled · Game.exe" \
  "$(jq -r '.items[3].subtitle | sub(" · [0-9:]+ [AP]M$"; "")' <<<"$out")"
check "list: an empty title shows the app name" "Slack" "$(jq -r '.items[0].title' <<<"$out")"
new10=$(ls "$WINPEEK_CACHE"/10.*.jpg 2>/dev/null)
check "list: takes a screenshot only of a window that has none" "yes $shots30" \
  "$([ -n "$new10" ] && echo yes) $(ls "$WINPEEK_CACHE"/30.*.jpg)"
check "list: the icon and the Quick Look file are the screenshot" "$new10 $new10" \
  "$(jq -r '.items[0] | "\(.icon.path) \(.quicklookurl)"' <<<"$out")"
check "list: a window with no screenshot shows the app icon" "fileicon /Applications/Mail.app null" \
  "$(jq -r '.items[4] | "\(.icon.type) \(.icon.path) \(.quicklookurl)"' <<<"$out")"
check "list: the focused window says so, and the footer ends with the time" "true" \
  "$(jq -r '.items[4].subtitle | test("^Workspace 1 · Mail · focused · [0-9]{1,2}:[0-9]{2} [AP]M$")' <<<"$out")"

# After an old full capture, the list starts a full capture in the
# background.
rm -f "$TMP/fail" "$WINPEEK_CACHE/last-capture"
"$WINPEEK" list >/dev/null
for _ in 1 2 3 4 5 6 7 8 9 10; do
  [ -e "$WINPEEK_CACHE/last-capture" ] && [ ! -d "$WINPEEK_CACHE/capture.lock" ] && break
  sleep 0.2
done
check "list: an old full capture starts a full capture" "yes" \
  "$([ -e "$WINPEEK_CACHE/last-capture" ] && echo yes)"

# on-focus takes a screenshot of the window that lost the focus. The first
# run only records the focused window.
rm -f "$WINPEEK_CACHE"/40.*.jpg "$WINPEEK_CACHE"/20.*.jpg
"$WINPEEK" on-focus
echo "20 2 com.test.Rex" > "$TMP/focused"
"$WINPEEK" on-focus
check "on-focus takes a screenshot of the window that lost the focus" "1 0" \
  "$(ls "$WINPEEK_CACHE"/40.*.jpg 2>/dev/null | wc -l | tr -d ' ') $(ls "$WINPEEK_CACHE"/20.*.jpg 2>/dev/null | wc -l | tr -d ' ')"

# winpeek takes no screenshot of a 1Password window, from a full capture or
# from on-focus. This includes a window that AeroSpace does not manage (91),
# such as Quick Access. The list removes an old screenshot of such a window,
# and shows the app icon.
echo "[$(win 30 web 3 Vivaldi Docs),$(win 90 1 9 1Password Vault com.1password.1password)]" > "$TMP/windows.json"
mv "$TMP/cg.json" "$TMP/cg.json.all"
echo '[{"id":91,"pid":9,"owner":"1Password","bundle":"com.1password.1password","title":"Quick Access","w":700,"h":400}]' \
  > "$TMP/cg.json"
echo old > "$WINPEEK_CACHE/90.1.jpg"
touch "$WINPEEK_CACHE/last-capture"
out=$("$WINPEEK" list)
rm -f "$WINPEEK_CACHE/last-capture"
"$WINPEEK" capture
echo "90 9 com.1password.1password" > "$TMP/focused"
"$WINPEEK" on-focus
echo "30 3 com.test.Vivaldi" > "$TMP/focused"
"$WINPEEK" on-focus
check "no screenshot of a 1Password window; the list shows the app icon" "0 0 fileicon" \
  "$(ls "$WINPEEK_CACHE"/90.*.jpg 2>/dev/null | wc -l | tr -d ' ') $(ls "$WINPEEK_CACHE"/91.*.jpg 2>/dev/null | wc -l | tr -d ' ') $(jq -r '.items[] | select(.uid == "90") | .icon.type' <<<"$out")"
mv "$TMP/cg.json.all" "$TMP/cg.json"

# A record from an older winpeek has no bundle ID, so it can be a 1Password
# window. on-focus takes no screenshot from it.
rm -f "$WINPEEK_CACHE"/30.*.jpg
echo "30 3" > "$WINPEEK_CACHE/last-focus"
echo "90 9 com.1password.1password" > "$TMP/focused"
"$WINPEEK" on-focus
check "on-focus takes no screenshot from a record with no bundle ID" "0" \
  "$(ls "$WINPEEK_CACHE"/30.*.jpg 2>/dev/null | wc -l | tr -d ' ')"

# The panel. Screen 1 is on the left, but macOS gives it the number 2. Window
# 50 is on screen 2. The Wine window (77) has no workspace, so its position
# gives its screen.
mwin() { win "$1" "$2" "$4" "$5" "$6" | sed "s/^{/{\"monitor-id\":$3,/"; }
echo '[{"monitor-id":2,"monitor-appkit-nsscreen-screens-id":1},{"monitor-id":1,"monitor-appkit-nsscreen-screens-id":2}]' > "$TMP/monitors.json"
echo '[{"id":30,"title":"","w":9,"h":9,"screen":2},{"id":10,"title":"","w":9,"h":9,"screen":2},
 {"id":77,"pid":500,"owner":"Game.exe","title":"Game","w":960,"h":572,"screen":1},
 {"id":50,"title":"","w":9,"h":9,"screen":1}]' > "$TMP/cg.json"
echo "[$(mwin 30 3 1 3 Vivaldi Docs),$(mwin 10 1 1 1 Slack '{file:/x}'),$(mwin 50 5 2 5 Rex shell)]" > "$TMP/windows.json"
echo "10 1 com.test.Slack" > "$TMP/focused"
panel() { "$WINPEEK" panel "$@"; }
rows='[.. | objects | select(.type == "dataview") | "\(.id)=\([.data.src[].uid] | join(","))"] | join(" ")'
rm -f "$WINPEEK_CACHE/state.json"
check "panel: with no state it says so, and the refresh builds the lists" \
  "Reading the windows… screen_1=30,10 screen_2=50,77" \
  "$(panel open | jq -r '.. | .text? // empty') $(panel refresh | jq -r "$rows")"
check "panel: it opens from the state, the first window is the selection" \
  "Left screen,Right screen screen_1 30" \
  "$(panel open | jq -r '"\([.. | objects | select(.region? == null and .font?.weight == "semibold") | .text] | join(",")) \(.variables.active) \(.variables.screen_1_row)"')"
check "panel: a title is not a placeholder of Alfred UI" "{ file:/x}" \
  "$(panel open | jq -r '.. | objects | select(.uid? == "10") | .["row_title.text"]')"
check "panel: the focused window has a border, and the front window of the other screen" "10 77" \
  "$(panel open | jq -r '[.. | objects | select(."cell.border"? and .uid?) | .uid] | join(" ")')"
check "panel: a row uses the small copy of the screenshot" "yes" \
  "$(panel open | jq -r '.. | objects | select(.uid? == "30") | .["row_image.image"].src' | grep -q "/thumbs/30\." && echo yes)"
check "panel: a refresh with no change does nothing" "{}" "$(panel refresh)"
check "panel: right goes to the next screen, and after the last to the first" "screen_2 50 screen_1" \
  "$(panel move right screen_1 | jq -r '"\(.variables.active) \(.variables.screen_2_row)"') $(panel move right screen_2 | jq -r .variables.active)"
check "panel: a search selects the first match, on any screen" "screen_2  50" \
  "$(panel search 'SHELL rex' | jq -r '"\(.variables.active) \([.update.ids.screen_1.data.src[].uid] | join(",")) \(.update.ids.screen_2.select)"')"
check "panel: with one screen that has a match, right does nothing" "{}" "$(panel move right screen_2)"
echo "[$(mwin 30 3 1 3 Vivaldi News),$(mwin 50 5 2 5 Rex shell)]" > "$TMP/windows.json"
check "panel: a refresh keeps the search and the selected row" "0 1 {var:screen_2_row}" \
  "$(panel refresh | jq -r '.update.ids | "\(.screen_1.data.src | length) \(.screen_2.data.src | length) \(.screen_2.select)"')"
# A new screenshot comes before the new state. The panel can open, or stay open,
# between the two, so the old file must stay.
age() { touch -t "$(date -v-2M +%Y%m%d%H%M.%S)" "$@"; }
used=$(jq -r '.rows[] | select(.uid == "30") | .image.src' "$WINPEEK_CACHE/state.json")
age "$WINPEEK_CACHE"/*.jpg "$WINPEEK_CACHE"/thumbs/*.jpg
"$WINPEEK" capture-one 2000000000000 30 3
age "$WINPEEK_CACHE"/*.jpg "$WINPEEK_CACHE"/thumbs/*.jpg
"$WINPEEK" capture-one 2000000000001 30 3
check "a new screenshot keeps the file that the panel shows" "yes" "$([ -e "$used" ] && echo yes)"
check "panel: Enter uses the list that has a selection, or does nothing" "77/500 {}" \
  "$(panel pick null '' 77/500 '' | jq -r .finish.args) $(panel pick '' null)"

# Two windows of one app, which is a real process that the test can quit.
sleep 60 & app=$!
disown "$app"
echo "[$(mwin 30 3 1 3 Vivaldi News),$(mwin 31 3 1 $app Notes A),$(mwin 32 3 1 4 Mail Inbox),$(mwin 33 3 1 $app Notes B)]" > "$TMP/windows.json"
"$WINPEEK" capture; panel open >/dev/null
left='"\(.variables.screen_1_row) \([.update.ids.screen_1.data.src[]?.uid] | join(",")) \(.finish.args)"'
check "panel: close removes the row when the window is gone" "31 31,32,33 null" "$(panel close 30 '' | jq -r "$left")"
check "panel: if the window stays, the panel closes and focuses it" "null  32" "$(panel close 32 | jq -r "$left")"
check "panel: quit removes all the windows of the app" "32 32 null" "$(panel quit 31 | jq -r "$left")"
check "panel: close does not take a window that AeroSpace does not manage" "77/500" "$(panel close 77/500 | jq -r .finish.args)"

# The private windows of Vivaldi. 62 and 63 have the same title, so the pair is
# not sure. on-focus does not ask Vivaldi, so it does not know the new window 64.
viv() { mwin "$1" 3 1 9 Vivaldi "$2 - Vivaldi" | sed 's/com.test.Vivaldi/com.vivaldi.Vivaldi/'; }
ids() { jq -r '[.rows[].uid] - ["77"] | sort | join(",")' "$WINPEEK_CACHE/state.json"; }
echo '[{"mode":"normal","title":"Docs"},{"mode":"incognito","title":"Secret"},{"mode":"normal","title":"Same"},{"mode":"incognito","title":"Same"}]' > "$TMP/modes.json"
echo "[$(viv 60 Docs),$(viv 61 Secret),$(viv 62 Same),$(viv 63 Same),$(mwin 50 5 1 5 Rex shell)]" > "$TMP/windows.json"
panel refresh >/dev/null
check "private: leave out the private windows, and the windows that are not sure" "50,60 0" \
  "$(ids) $(ls "$WINPEEK_CACHE"/6[123].*.jpg 2>/dev/null | wc -l | tr -d ' ')"
# Window 65 is private. Its title was "Docs 2" before Vivaldi answered.
echo '[{"mode":"normal","title":"Docs 2"},{"mode":"incognito","title":"Secret"}]' > "$TMP/modes.json"
echo "[$(viv 65 'Docs 2')]" > "$TMP/windows.json"; echo "[$(viv 65 Secret)]" > "$TMP/next.json"
panel refresh >/dev/null
check "private: leave out a window if its title changes during the read" "" "$(ids)"
echo "9/60 normal" > "$WINPEEK_CACHE/vivaldi-windows"
echo '[{"mode":"normal","title":"Docs"},{"mode":"normal","title":"New"}]' > "$TMP/modes.json"
echo "[$(viv 60 'Other title'),$(viv 64 New)]" > "$TMP/windows.json"
echo "64 9 com.vivaldi.Vivaldi" > "$WINPEEK_CACHE/last-focus"; echo "60 9 com.vivaldi.Vivaldi" > "$TMP/focused"
"$WINPEEK" on-focus
check "private: on-focus knows a window by its id, and takes no screenshot of a new one" "60 0" \
  "$(ids) $(ls "$WINPEEK_CACHE"/64.*.jpg 2>/dev/null | wc -l | tr -d ' ')"
rm "$TMP/modes.json"; panel refresh >/dev/null
check "private: if Vivaldi does not answer, a new window stays out" "60" "$(ids)"
echo '[{"mode":"normal","title":"A"},{"mode":"normal","title":"B"}]' > "$TMP/modes.json"; panel refresh >/dev/null
check "private: with no private window, a new title is not a problem" "60,64" "$(ids)"

rm -f "$TMP/windows.json"
check "list: one item if AeroSpace does not answer" "AeroSpace does not answer" \
  "$("$WINPEEK" list | jq -r '.items[0].title')"

"$WINPEEK" focus 30
check "focus asks AeroSpace to focus the window" "focus --window-id 30" "$(cat "$TMP/focus.log")"

"$WINPEEK" focus 77/500
check "focus brings the app of a Wine window to the front" "yes" \
  "$(grep -q 'unix id is 500) to true' "$TMP/osascript.log" && echo yes)"
"$WINPEEK" focus '77/1 or true' 2>/dev/null
check "focus refuses a pid that is not a number" "1" "$(wc -l < "$TMP/osascript.log" | tr -d ' ')"

exit $fail

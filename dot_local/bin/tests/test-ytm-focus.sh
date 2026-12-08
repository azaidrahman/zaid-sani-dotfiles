#!/bin/bash
# Tests for ytm-focus, the player of the focus sounds.
#
# Stubs replace mpv, nc, yt-dlp, and tailscale. Thus nothing plays, nothing
# downloads, and the tailnet does not change.
# Run: bash dot_local/bin/tests/test-ytm-focus.sh
set -uo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
focus="$here/../executable_ytm-focus"
tmp="$(mktemp -d)"
trap 'pkill -f "$tmp/bin/mpv" 2>/dev/null; rm -rf "$tmp"' EXIT

fails=0
check() {
  if [[ $2 == "$3" ]]; then
    echo "ok   $1"
  else
    echo "FAIL $1: got [$2], want [$3]"
    fails=$((fails + 1))
  fi
}

mkdir -p "$tmp/bin" "$tmp/sounds"
# The mpv stub logs its arguments and stays alive, as a player does.
cat >"$tmp/bin/mpv" <<'EOF'
#!/bin/bash
echo "mpv $*" >>"$STUB_LOG"
exec sleep 30
EOF
# The nc stub logs the command that ytm-focus sends to mpv.
cat >"$tmp/bin/nc" <<'EOF'
#!/bin/bash
echo "nc $(cat)" >>"$STUB_LOG"
EOF
# The yt-dlp stub makes the file of the --output option.
cat >"$tmp/bin/yt-dlp" <<'EOF'
#!/bin/bash
while [ $# -gt 0 ]; do
  [ "$1" = "--output" ] && out="${2/\%(ext)s/m4a}"
  last="$1"
  shift
done
echo "yt-dlp $last" >>"$STUB_LOG"
: >"$out"
EOF
cat >"$tmp/bin/tailscale" <<'EOF'
#!/bin/bash
echo "tailscale $*" >>"$STUB_LOG"
[ "$1" = "status" ] && echo '{"MagicDNSSuffix": "example.ts.net"}'
exit 0
EOF
chmod +x "$tmp/bin/"*

printf '%s\t%s\t%s\t%s\n' \
  rain water idRAIN "Rain" \
  fire-one fire idFIRE "Fire One" >"$tmp/tracks.tsv"

export PATH="$tmp/bin:$PATH" STUB_LOG="$tmp/log"
export FOCUS_DIR="$tmp/sounds" FOCUS_TRACKS="$tmp/tracks.tsv" FOCUS_STATE="$tmp/focus.json"
unset FOCUS_URL FOCUS_HOST

state() { jq -r "$1" "$tmp/focus.json" 2>/dev/null; }
last() { tail -1 "$tmp/log"; }
# mpv starts in the background. Wait until its stub writes the log.
play() {
  local lines
  lines="$(grep -c '^mpv' "$tmp/log")"
  bash "$focus" play "$1" >/dev/null
  for _ in $(seq 1 50); do
    [ "$(grep -c '^mpv' "$tmp/log")" -gt "$lines" ] && return
    sleep 0.1
  done
}

# fetch gets only the sounds that the folder does not have.
: >"$tmp/sounds/rain.m4a"
bash "$focus" fetch >/dev/null
check "fetch gets only the missing sound" "$(grep -c yt-dlp "$tmp/log")" "1"
check "fetch uses the video ID of the sound" "$(last)" "yt-dlp https://music.youtube.com/watch?v=idFIRE"

# play by key uses the local file and writes the state.
play rain
check "play uses the local file" "$(last | grep -c -- "-- $tmp/sounds/rain.m4a")" "1"
check "play starts at a low volume" "$(last | grep -c -- "--volume=40 ")" "1"
check "play leaves the media keys to YouTube Music" \
  "$(last | grep -c -- "--input-media-keys=no --media-controls=no")" "1"
check "list --tsv gives the key, the mood, and the title" \
  "$(bash "$focus" list --tsv | head -1 | tr '\t' '|')" "rain|water|Rain"
check "play writes the state" "$(state '[.key, .mood, .paused] | join(" ")')" "rain water false"
check "state shows the sound while mpv runs" "$(bash "$focus" state | jq -r .title)" "Rain"

# toggle and vol send the command to mpv and keep the state in step.
bash "$focus" toggle
check "toggle pauses" "$(last) $(state .paused)" 'nc {"command": ["set_property", "pause", true]} true'
bash "$focus" toggle
check "toggle continues" "$(last) $(state .paused)" 'nc {"command": ["set_property", "pause", false]} false'
bash "$focus" vol up >/dev/null
check "vol up adds 5" "$(last) $(state .volume)" 'nc {"command": ["set_property", "volume", 45]} 45'
bash "$focus" vol 250 >/dev/null
check "vol has a limit of 100" "$(state .volume)" "100"

# A mood plays a sound of that mood. The new sound keeps the volume.
first_pid="$(state .pid)"
rm "$tmp/sounds/fire-one.m4a"
# The first "tailscale" command on the PATH does not start. The second one
# gives the name of the tailnet.
mkdir "$tmp/old"
printf '#!/bin/sh\n/no/such/app/tailscale "$@"\n' >"$tmp/old/tailscale"
chmod +x "$tmp/old/tailscale"
PATH="$tmp/old:$PATH" play fire
check "a mood plays a sound of the mood" "$(state .key)" "fire-one"
check "a sound that is not local comes from the tailnet" \
  "$(last | grep -c -- "-- https://aqua.example.ts.net/focus/fire-one.m4a")" "1"
check "the new sound keeps the volume" "$(state .volume)" "100"
check "play stops the sound before" "$(kill -0 "$first_pid" 2>/dev/null && echo alive || echo stopped)" "stopped"

# stop ends mpv and removes the state.
pid="$(state .pid)"
bash "$focus" stop
check "stop ends mpv" "$(kill -0 "$pid" 2>/dev/null && echo alive || echo stopped)" "stopped"
check "stop removes the state" "$(bash "$focus" state)" "{}"

# A state file of a dead mpv counts as no sound.
echo '{"key": "rain", "title": "Rain", "paused": false, "volume": 40, "pid": 999999}' >"$tmp/focus.json"
check "a dead mpv is no sound" "$(bash "$focus" state)" "{}"
check "toggle fails with no sound" "$(bash "$focus" toggle 2>&1)" "ytm-focus: no sound plays"
check "an unknown word fails" "$(bash "$focus" play nope 2>&1 | grep -c 'no sound and no mood')" "1"

bash "$focus" serve
check "serve shares the folder at /focus" "$(last)" "tailscale serve --bg --set-path /focus $tmp/sounds"

echo
if [[ $fails -eq 0 ]]; then echo "all tests passed"; else echo "$fails test(s) failed"; exit 1; fi

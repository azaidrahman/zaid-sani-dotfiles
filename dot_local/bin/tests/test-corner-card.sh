#!/bin/bash
# Tests for corner-card, the floating card for punch and YouTube Music.
#
# The command "corner-card decide" prints how the punch section looks for a
# state file, a time, and an idle time. It opens no window and reads no file
# of the home directory. This script compiles the source and checks that
# command. It also checks "corner-card focus", which prints the focus sound
# of a state file. It does not test the drawing.
#
# Run: bash dot_local/bin/tests/test-corner-card.sh
set -uo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
src="$here/../../../dot_config/private_karabiner/src/corner-card.swift"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

if ! swiftc "$src" -o "$tmp/corner-card" 2>"$tmp/build.log"; then
  echo "FAIL the source does not compile:"
  cat "$tmp/build.log"
  exit 1
fi

fails=0
# check <name> <want> <decide arguments...>
# The fields of a line are: kind, title, detail, clock, progress, outline.
check() {
  local name="$1" want="$2" got
  shift 2
  got="$("$tmp/corner-card" decide "$@" | tr '\t' '|')"
  if [[ $got == "$want" ]]; then
    echo "ok   $name"
  else
    echo "FAIL $name: got [$got], want [$want]"
    fails=$((fails + 1))
  fi
}

# state <file> [<JSON members>]: write a session from 10:00 to 10:50, with
# these members changed. Print the path of the file.
state() {
  local file="$tmp/$1"
  python3 - "$file" "{${2:-}}" <<'PY'
import json, sys
session = {"topic": "Work", "focus": "fix login",
           "start": "2026-12-07T10:00:00", "planned_end": "2026-12-07T10:50:00",
           "minutes": 50, "pauses": [], "paused_at": None, "score_due": None}
session.update(json.loads(sys.argv[2]))
with open(sys.argv[1], "w") as f:
    json.dump(session, f)
PY
  echo "$file"
}

# 2026-12-07 is a Monday.
MON="2026-12-07"
NONE="none||||0.00|none"
IDLE="idle|No punch running|Hold ⌥ to start||0.00|red"

s="$(state run.json)"
check "a start time with a fraction of a second" "running|fix login|until 10:50|30:00|0.40|none" \
  --state "$(state frac.json '"start": "2026-12-07T10:00:00.250000"')" --now "${MON}T10:20:00" --idle 0
check "a session with no focus shows the topic" "running|Work|until 10:50|30:00|0.40|none" \
  --state "$(state topic.json '"focus": ""')" --now "${MON}T10:20:00" --idle 0
check "a closed pause is not work time" "running|fix login|until 11:00|40:00|0.20|none" \
  --state "$(state closed.json '"planned_end": "2026-12-07T11:00:00", "pauses": [{"from": "2026-12-07T10:05:00", "to": "2026-12-07T10:15:00"}]')" \
  --now "${MON}T10:20:00" --idle 0
check "an open pause" "paused|fix login|paused since 10:15|paused|0.30|none" \
  --state "$(state pause.json '"paused_at": "2026-12-07T10:15:00"')" --now "${MON}T10:20:00" --idle 400
check "a pause wins over the end of the timebox" "paused|fix login|paused since 10:45|paused|0.90|none" \
  --state "$(state pauseover.json '"paused_at": "2026-12-07T10:45:00"')" --now "${MON}T11:00:00" --idle 400
check "the time past the end has a plus sign" "over|fix login|ended 10:50|+0:42|1.00|none" \
  --state "$s" --now "${MON}T10:50:42" --idle 0
check "a score that is due is past the end" "over|fix login|ended 10:50|+0:00|1.00|none" \
  --state "$(state due.json '"score_due": "2026-12-07T10:53:00"')" --now "${MON}T10:50:00" --idle 0
check "a hidden session does not show" "$NONE" \
  --state "$s" --now "${MON}T10:20:00" --idle 0 --hidden

check "the hide flag does not hide the red look" "$IDLE" --state none --now "${MON}T10:20:00" --idle 10 --hidden
check "work starts at 08:00" "$IDLE" --state none --now "${MON}T08:00:00" --idle 10
check "before 08:00 nothing shows" "$NONE" --state none --now "${MON}T07:59:59" --idle 10
check "the last second of work is Friday 16:59:59" "$IDLE" --state none --now "2026-12-11T16:59:59" --idle 10
check "at 17:00 nothing shows" "$NONE" --state none --now "${MON}T17:00:00" --idle 10
check "on Saturday nothing shows" "$NONE" --state none --now "2026-12-12T10:20:00" --idle 10
check "on Sunday nothing shows" "$NONE" --state none --now "2026-12-13T10:20:00" --idle 10
check "a Mac with input 299 seconds ago is in use" "$IDLE" --state none --now "${MON}T10:20:00" --idle 299
check "a Mac with no input for 300 seconds is not in use" "$NONE" --state none --now "${MON}T10:20:00" --idle 300
check "off for today" "$NONE" --state none --now "${MON}T10:20:00" --idle 10 --off "$MON"
check "off for yesterday does not count today" "$IDLE" --state none --now "${MON}T10:20:00" --idle 10 --off "2026-12-06"

echo "{not json" >"$tmp/bad.json"
check "a state file that does not parse is no session" "$IDLE" --state "$tmp/bad.json" --now "${MON}T10:20:00" --idle 10
echo '{"topic": "Work"}' >"$tmp/short.json"
check "a state file with no times is no session" "$IDLE" --state "$tmp/short.json" --now "${MON}T10:20:00" --idle 10

# presses <name> <want> <press>...
# A press is a letter, an @ sign, and the time in seconds after the buttons
# showed. The letter d is the Discard button, and p is each other button.
presses() {
  local name="$1" want="$2" got
  shift 2
  got="$("$tmp/corner-card" presses "$@")"
  if [[ $got == "$want" ]]; then
    echo "ok   $name"
  else
    echo "FAIL $name: got [$got], want [$want]"
    fails=$((fails + 1))
  fi
}

presses "a double-click on Discard does not discard" "arm ignore" d@5 d@5.2
presses "the second press on Discard discards" "arm fire" d@5 d@6
presses "the question of Discard ends after 3 seconds" "arm arm" d@5 d@8.5
presses "a press soon after a command does nothing" "run ignore run" p@5 p@6 p@7.5
presses "new buttons take no press in the first second" "ignore run" p@0.5 p@1

# buttons <name> <want> <kind>
# A button is its word, an = sign, and the command that it runs. "panel"
# opens the panel of punch. Each other command is a command of punch.py.
buttons() {
  local name="$1" want="$2" got
  got="$("$tmp/corner-card" buttons "$3")"
  if [[ $got == "$want" ]]; then
    echo "ok   $name"
  else
    echo "FAIL $name: got [$got], want [$want]"
    fails=$((fails + 1))
  fi
}

buttons "a session that runs can pause" "End=end Pause=pause Discard=discard Open=panel" running
buttons "a session in a pause can resume" "End=end Resume=resume Discard=discard Open=panel" paused
buttons "a session past its end can get a score" "Score=panel Discard=discard" over
buttons "no session can start one" "Start=panel Off for today=off-today" idle

# The command "corner-card focus" prints the focus sound of a state file. The
# process ID of this script is a process that runs.
# sound <name> <want> <process ID> <paused>
sound() {
  local name="$1" want="$2" got
  printf '{"title": "Rain", "mood": "water", "paused": %s, "volume": 40, "pid": %s}' "$4" "$3" >"$tmp/focus.json"
  got="$("$tmp/corner-card" focus "$tmp/focus.json" | tr '\t' '|')"
  if [[ $got == "$want" ]]; then
    echo "ok   $name"
  else
    echo "FAIL $name: got [$got], want [$want]"
    fails=$((fails + 1))
  fi
}

sound "a sound that plays shows the mood and the volume" "Rain|water · 40%" $$ false
sound "a sound in a pause shows the pause" "Rain|paused" $$ true
sound "a state file of a player that does not run shows no sound" "none" 999999 false

if ((fails)); then
  echo "$fails failed"
  exit 1
fi
echo "all passed"

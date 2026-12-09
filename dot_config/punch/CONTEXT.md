# Punch

Punch records blocks of focused work. Each block has a topic, a start, and an
end. The tool adds a row to the sessions CSV in the Polaris vault and an event
in Calendar.app. The CSV holds every session and its hours.

## Language

**Session**:
One block of focused work. A session has a topic, a start, and an end.
_Avoid_: study session, block, entry, task

**Topic**:
The subject of a session. The user picks it from `Topics.md`.
_Avoid_: project, category, tag, label

**Focus**:
The short text that says what the user will work on in a session. It is
optional. A session with no focus shows its topic instead.
_Avoid_: title, goal, intent, description

**Timebox**:
The planned length of a session. The user picks it before the session starts.
Every session has one.
_Avoid_: duration, length, budget

**Live session**:
A session that punch tracks while it runs. The keeper proves that the
session happened.
_Avoid_: real session, tracked session, active session

**Retro session**:
A session that the user records after it ended. No keeper tracks it. The user
asserts the times.
_Avoid_: backfill, manual entry, past session

**Source**:
The field that separates a live session from a retro session. The value is
`live` or `retro`. A row with an empty `source` is live.
_Avoid_: kind, type, origin

**Distraction**:
A score from 1 to 10 for a finished session. A score of 1 means no
interruptions. A score of 10 means never more than 15 clear minutes.
_Avoid_: focus score, quality, rating

**Status**:
How a session ended. The value is `completed` or `cancelled`.
_Avoid_: state, result, outcome

**Resync**:
The job that brings the machine back to the chezmoi source. It clears
the script state, so every chezmoi hook runs again. Control+R on the
topic screen of the panel starts it. It is not a session.
_Avoid_: reset, sync, update, repair

**Panel**:
The Alfred UI window that shows every prompt: the start of a session, the
open session, and the score. The punch key opens it on the screen that fits
the state. The user never needs the mouse.
_Avoid_: dialog, popup, overlay, prompt window

**HUD**:
The Swift program that shows the toast. It showed every prompt before the
panel did, and it showed the pill before the card did.
_Avoid_: dialog, popup, overlay, panel

**Keeper**:
The process that keeps the time of one open session. It checks the session at
a short interval. It starts and ends a pause, it rings at the end of the
timebox, and it closes a session that nobody scored. launchd starts a keeper
again if the keeper stopped.
_Avoid_: timer, daemon, watcher, checker

**Pause**:
A span of an open session that does not count as work. A pause moves the end
of the timebox later. The keeper starts a pause after 5 minutes with no
input, and the next input ends it. Time that the keeper did not see, for
example a sleep, is also a pause. A pause of 30 minutes ends the session at
the start of the pause.
_Avoid_: break, idle time, gap, suspension

**Manual pause**:
A pause that the user starts, with the P key or the return key of the panel,
or with the Pause button of the card. Input does not end it. Only the user
ends it, with the same keys or with the Resume button. A manual pause of 2
hours ends the session at the start of the pause.
_Avoid_: hold, break, stop, freeze

**Event**:
A message that punch sends when a session changes. The events are `started`,
`paused`, `resumed`, `timebox_ended`, `completed`, `cancelled`, and
`discarded`.
_Avoid_: notification, signal, hook, message

**Channel**:
A program that receives each event and tells the user. A channel is an
executable file in `~/.config/punch/channels/`. The `mac` channel shows a
toast, and it starts the alarm when a timebox ends.
_Avoid_: notifier, plugin, handler, integration

**Alarm**:
A sound that rings when a timebox ends. It stops when the user gives the
score or presses a key on the score screen, and after 10 seconds at the
latest. It does not ring while a video plays or a microphone is in use. The
`alarm-fetch` command gets the sound file.

**Card**:
The small floating window in a corner of the second monitor. The Swift
program `corner-card` shows it. The card has the punch section above the
mini player for YouTube Music. A section shows only when it has content.
While the user holds Option, each section shows its buttons.
_Avoid_: widget, overlay, mini player, timer window

**Punch section**:
The part of the card that shows the open session: the focus of the session,
or the topic, the end time, the time left in the timebox, and a bar. A pause
is amber. After the end of the timebox, the section shows the time past the
end. The user hides it or shows it with the H key of the panel while a
session is open. A new session always shows it again.
_Avoid_: badge, timer, punch widget

**Red look**:
The look of the card when no session is open: the text "No punch running"
and a red outline. It shows only from Monday to Friday, from 08:00 to 17:00,
and only when the Mac had input in the last 5 minutes. The H key does not
hide it.
_Avoid_: alarm, warning, nag

**Off for today**:
A button of the red look. It stops the red look until the next day. Punch
keeps the date in `~/.local/state/punch-off-day`. The panel also has it: on
the first start screen, push ⌃O. The panel then closes. Push ⌃O again to
show the red look again.
_Avoid_: snooze, mute, dismiss

**Pill**:
The small form of the punch section, for a Mac with one monitor. It shows
on each side of the notch: the focus or the topic and the time left, or "No
punch" in red.
_Avoid_: badge, widget, overlay, timer window

## Notes on the model

- Punch keeps the time of a live session itself. An earlier design used a
  Clock.app timer. See ADR 0001 for why the timer was never the identity of a
  session, and ADR 0004 for why the timer is gone.
- A retro session is still a session. The `source` column keeps the data honest,
  so a report can leave retro sessions out of a completion rate.
- Punch tracks focused work of any kind. Study and work are topics. The
  calendar is `Task Punch`. An older name, `Study`, is from the first design.

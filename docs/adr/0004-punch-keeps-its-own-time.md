# Punch keeps its own time

Punch used a Clock.app timer to track a live session. A Shortcut started the
timer. Punch found the timer in the plist of the timer daemon. A script
stopped the timer with a click in the window of Clock.app, because Clock.app
has no other interface.

Each of the three steps failed in normal use. On 2026-10-08 five starts failed
because no timer showed in the plist. The stop script passed its limit of 30
seconds four times, on three days. A start took 3 to 10 seconds when it
worked. After two months the sessions CSV had 22 rows. The user said that the
tool was too fragile to use each day.

ADR 0001 already said that the timer does not define a session. It kept the
timer as one way to track a live session. We now remove the timer. Punch keeps
the time itself: a keeper process checks the open session each 5 seconds. The
keeper starts and ends a pause, rings at the end of the timebox, and closes a
session that nobody scored.

The proof that a live session happened changes with this. It was a timer that
rang near the planned end. It is now a keeper that saw the session run. Time
that the keeper did not see, for example a sleep, is a pause and does not
count as work.

## Considered options

- **Only the launchd check, one time each minute.** Rejected: an end can be
  one minute late, and a resume shows late on the screen.
- **The floating card keeps the time.** Rejected: a session must end correctly
  when the card does not run.
- **Keep Clock.app and make the calls more tolerant.** Rejected: the failures
  are in an application that punch cannot script. More retries only make a
  failed start slower.

## Consequences

- A start and an end wait for no other application.
- The alarm of Clock.app is gone. The `mac` channel plays a sound at the end
  of the timebox.
- A keeper must run while a session is open. A start launches one, and the
  launchd agent starts one again within 60 seconds if it stopped.
- A tool that holds the display awake all day stops each pause, because punch
  reads that flag to find a video or a call.

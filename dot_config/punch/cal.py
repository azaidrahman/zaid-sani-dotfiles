"""Write the session to Calendar.app.

Calendar.app syncs to Google and Dot.app reads the same store, so this needs no
API credentials.
"""
import json
import logging
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path

log = logging.getLogger("punch")

CALENDAR = "Task Punch"
# The seconds that one call to Calendar.app can take.
OSA_LIMIT = 60
# The create call leaves the UID of its event in a file in this directory.
# The close call reads it. Thus a Calendar process never writes the state
# file of the session.
EVENTS = Path.home() / ".local/state"
# The seconds that a close waits for the create of the same session.
EVENT_WAIT = 90

_UPDATE = '''
on run argv
  set u to item 1 of argv
  set suffix to item 2 of argv
  set e to current date
  -- Set the day to 1 first. If not, a month with fewer days rolls over.
  set day of e to 1
  set year of e to (item 3 of argv) as integer
  set month of e to (item 4 of argv) as integer
  set day of e to (item 5 of argv) as integer
  set hours of e to (item 6 of argv) as integer
  set minutes of e to (item 7 of argv) as integer
  set seconds of e to 0
  tell application "Calendar" to tell calendar "%s"
    set matches to (every event whose uid is u)
    if matches is {} then return "missing"
    set ev to item 1 of matches
    if suffix is not "" then set summary of ev to (summary of ev) & suffix
    set end date of ev to e
    return "ok"
  end tell
end run
''' % CALENDAR

_CREATE = '''
on run argv
  set t to item 1 of argv
  set s to current date
  set year of s to (item 2 of argv) as integer
  set month of s to (item 3 of argv) as integer
  set day of s to (item 4 of argv) as integer
  set hours of s to (item 5 of argv) as integer
  set minutes of s to (item 6 of argv) as integer
  set seconds of s to 0
  set e to s + ((item 7 of argv) as integer) * minutes
  tell application "Calendar" to tell calendar "%s"
    set ev to make new event with properties {summary:t, start date:s, end date:e}
    return uid of ev
  end tell
end run
''' % CALENDAR


def _osascript(script: str, *args: str) -> str:
    try:
        r = subprocess.run(["osascript", "-", *args], input=script,
                           capture_output=True, text=True, timeout=OSA_LIMIT)
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            f"osascript passed the limit of {OSA_LIMIT} seconds") from None
    if r.returncode != 0:
        # osascript writes the reason to stderr. Keep it, or the caller
        # sees an exit code and no cause.
        raise RuntimeError(
            f"osascript failed with status {r.returncode}: "
            f"{r.stderr.strip() or 'no output'}")
    return r.stdout.strip()


def create_event(topic: str, start: datetime, end: datetime) -> str:
    """Make the event and return its UID.

    The date is built from components, because AppleScript parses a date
    string with the locale of the machine.
    """
    dur = round((end - start).total_seconds() / 60)
    return _osascript(_CREATE, topic, str(start.year), str(start.month),
                      str(start.day), str(start.hour), str(start.minute),
                      str(dur))


def update_event(uid: str, end: datetime, suffix: str) -> str:
    """Set the end of the event, and add the suffix to its title.

    Return ok or missing. An empty suffix leaves the title as it is. The
    event is never deleted, so a cancelled session stays countable.
    """
    return _osascript(_UPDATE, uid, suffix, str(end.year), str(end.month),
                      str(end.day), str(end.hour), str(end.minute))


def event_file(start: datetime) -> Path:
    """Return the file that holds the event UID of the session of `start`.

    Each session has its own file. Thus two sessions that close and start
    near the same time cannot take the UID of each other.
    """
    return EVENTS / f"punch-event-{start:%Y%m%dT%H%M%S}.json"


def _event_uid(start: datetime):
    """Return the UID that the create call of this session left, or None."""
    try:
        return json.loads(event_file(start).read_text()).get("uid")
    except (FileNotFoundError, ValueError, AttributeError):
        return None


def run_create(topic: str, start: datetime, end: datetime) -> None:
    """Make the event and leave its UID for the close call. Never raise.

    This runs in its own process, so a slow Calendar.app holds up nothing.
    """
    try:
        uid = create_event(topic, start, end)
        file = event_file(start)
        tmp = file.with_name(file.name + ".tmp")
        tmp.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps({"uid": uid}))
        os.replace(tmp, file)
    except Exception as e:
        log.warning("the calendar event of %s was not made: %s", topic, e)


def run_close(start: datetime, end: datetime, suffix: str,
              wait: float = EVENT_WAIT, sleep=time.sleep) -> None:
    """Set the real end of the event of one session. Never raise.

    The create call can still run when the session closes. Thus this call
    looks for the UID one time each second, for `wait` seconds at most.
    """
    try:
        uid = _event_uid(start)
        waited = 0
        while uid is None and waited < wait:
            sleep(1)
            waited += 1
            uid = _event_uid(start)
        if uid is None:
            log.warning("no calendar event for the session of %s",
                        start.isoformat())
            return
        if update_event(uid, end, suffix) == "missing":
            log.warning("calendar event %s not found", uid)
        event_file(start).unlink(missing_ok=True)
    except Exception as e:
        log.warning("the calendar event was not closed: %s", e)

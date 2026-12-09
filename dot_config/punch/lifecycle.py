"""Open and close a session.

No function here waits for another application. The Calendar calls and the
keeper run as their own processes, and the channels get each event.
"""
import logging
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import alarm
import events
import mac_channel
import sessions
import state

log = logging.getLogger("punch")

PUNCH = Path(__file__).with_name("punch.py")


class SessionOpen(Exception):
    """A start found a session that is already open."""


def spawn(*args: str) -> None:
    """Run one punch command as its own process. Never raise."""
    try:
        subprocess.Popen([sys.executable, str(PUNCH), *args],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except Exception as e:
        log.warning("the command %s did not start: %s", args[0], e)


def paused_time(s: dict) -> timedelta:
    """Return the sum of the closed pauses of the session."""
    return sum((datetime.fromisoformat(p["to"]) - datetime.fromisoformat(p["from"])
                for p in s.get("pauses", [])), timedelta(0))


def open_session(topic: str, minutes: int, start_at: datetime,
                 focus: str = "", now: datetime | None = None) -> dict:
    """Open a live session. Raise SessionOpen if one is already open."""
    now = now or datetime.now()
    planned_end = start_at + timedelta(minutes=minutes)
    s = {
        "topic": topic,
        "focus": focus,
        "start": start_at.isoformat(),
        "planned_end": planned_end.isoformat(),
        "minutes": minutes,
        "source": "live",
        "pauses": [],
        "paused_at": None,
        "score_due": None,
        "seen": now.isoformat(),
    }
    if not state.create(s):
        raise SessionOpen("A session is already open.")
    log.info("session started: topic=%r minutes=%d start=%s",
             topic, minutes, s["start"])
    spawn("cal-create", "--topic", topic, "--start", s["start"],
          "--end", s["planned_end"])
    spawn("keep")
    events.emit("started", s)
    return s


def finish(s: dict, status: str, end_at: datetime, distraction) -> None:
    """Write the row, send the event, and close the Calendar event.

    The row comes first, because it is the record. A failure of the save
    is reported, and the other steps still run.
    """
    alarm.stop()
    start_at = datetime.fromisoformat(s["start"])
    row = sessions.build_row(s["topic"], start_at, end_at, status, distraction,
                             s.get("source", "live"), s.get("focus", ""),
                             paused=paused_time(s))
    try:
        sessions.append(row)
    except Exception as e:
        log.warning("failed to save session: %s", e)
        mac_channel.toast(f"{s['topic']} not saved — see the punch log")
    log.info("session %s: topic=%r hours=%s", status, s["topic"], row["hours"])
    events.emit(status, s, row["hours"])
    suffix = " (cancelled)" if status == "cancelled" else ""
    spawn("cal-close", "--start", s["start"], "--end", end_at.isoformat(),
          "--suffix", suffix)


def start_pause(s: dict, at: datetime, manual: bool) -> None:
    """Start a pause of the session at this time, and tell the channels.

    The keeper starts a pause when the user is away, and input ends it.
    The user starts a manual pause, and only a resume ends it. The caller
    holds the lock of the state file and saves the session.
    """
    s["paused_at"] = at.isoformat()
    s["manual_pause"] = manual
    log.info("session paused at %s%s", s["paused_at"],
             " by the user" if manual else "")
    events.emit("paused", s)


def end_pause(s: dict, at: datetime) -> None:
    """End the open pause at this time, and tell the channels.

    The pause does not count as work, so the planned end moves later by
    the length of the pause. The caller holds the lock of the state file
    and saves the session.
    """
    paused_at = datetime.fromisoformat(s["paused_at"])
    s["pauses"].append({"from": s["paused_at"], "to": at.isoformat()})
    planned_end = datetime.fromisoformat(s["planned_end"]) + (at - paused_at)
    s["planned_end"] = planned_end.isoformat()
    s["paused_at"] = None
    s["manual_pause"] = False
    log.info("session on again, ends %s", s["planned_end"])
    events.emit("resumed", s)


def _change(fits, fn):
    """Change the open session with fn(s) if fits(s). Return it, or None."""
    with state.locked():
        s = state.load()
        if s is None or not fits(s):
            return None
        fn(s)
        state.save(s)
        return s


def pause(now: datetime | None = None):
    """Start a manual pause on the request of the user. Return the session.

    Return None, and change nothing, if no session is open, if the session
    is already in a pause, or if its timebox ended.
    """
    now = now or datetime.now()
    return _change(
        lambda s: not s.get("paused_at") and not s.get("score_due"),
        lambda s: start_pause(s, now, manual=True))


def resume(now: datetime | None = None):
    """End the open pause on the request of the user. Return the session.

    Return None, and change nothing, if no session is in a pause.
    """
    now = now or datetime.now()
    return _change(lambda s: bool(s.get("paused_at")),
                   lambda s: end_pause(s, now))


def end(now: datetime | None = None):
    """End the open session on the request of the user. Return it, or None.

    Before the end of the timebox, the session is cancelled. In a pause,
    the end is the start of the pause. The end never goes past the planned
    end. After the end of the timebox, the session is completed, and it
    has no score.
    """
    s = state.close()
    if s is None:
        return None
    now = now or datetime.now()
    if s.get("score_due"):
        finish(s, "completed", datetime.fromisoformat(s["planned_end"]), None)
        return s
    if s.get("paused_at"):
        end_at = datetime.fromisoformat(s["paused_at"])
    else:
        end_at = min(now, datetime.fromisoformat(s["planned_end"]))
    finish(s, "cancelled", end_at, None)
    return s


def discard(now: datetime | None = None):
    """Close the open session and write no row. Return it, or None."""
    s = state.close()
    if s is None:
        return None
    now = now or datetime.now()
    alarm.stop()
    log.info("session discarded: topic=%r", s["topic"])
    events.emit("discarded", s)
    spawn("cal-close", "--start", s["start"], "--end", now.isoformat(),
          "--suffix", " (discarded)")
    return s


def score(n: int):
    """Give the score of a session whose timebox ended. Return it, or None.

    A session whose timebox still runs has no score, so it stays open.
    """
    s = state.close(lambda s: s.get("score_due") is not None)
    if s is None:
        return None
    finish(s, "completed", datetime.fromisoformat(s["planned_end"]), n)
    return s


def log_retro(topic: str, minutes: int, start_at: datetime,
              focus: str, distraction) -> None:
    """Record a session that already ended. It has no state file."""
    end_at = start_at + timedelta(minutes=minutes)
    spawn("cal-create", "--topic", topic, "--start", start_at.isoformat(),
          "--end", end_at.isoformat())
    s = {"topic": topic, "focus": focus, "start": start_at.isoformat(),
         "planned_end": end_at.isoformat(), "minutes": minutes,
         "source": "retro"}
    finish(s, "completed", end_at, distraction)

"""Open and close a session.

No function here waits for another application. The Calendar calls and the
keeper run as their own processes, and the channels get each event.
"""
import logging
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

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

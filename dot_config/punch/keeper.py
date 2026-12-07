"""Keep the time of the open session.

One keeper runs for one open session. It checks the session at a short
interval: it starts and ends a pause, it rings at the end of the timebox,
and it closes a session that nobody scored. launchd starts a keeper again
if the keeper stopped.
"""
import fcntl
import logging
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path

import activity
import events
import lifecycle
import outcome
import state

log = logging.getLogger("punch")

# A keeper holds this lock while it runs, so a second keeper ends at once.
LOCK = Path.home() / ".local/state/punch-keeper.lock"
# The seconds between two checks.
TICK = 5
# The command that opens the panel of Alfred.
PANEL = Path.home() / ".local/bin/punch-panel"


def open_score(s: dict) -> None:
    """Open the panel. It shows the score screen, because the score is due.

    A panel that does not open is not a failure of the session: the toast
    and the sound of the Mac channel tell the user, and the session takes
    the default score when the wait ends.
    """
    try:
        subprocess.Popen([str(PANEL)], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception as e:
        log.warning("the panel did not open: %s", e)


def _apply(s: dict, action: str, at: datetime, now: datetime) -> bool:
    """Do one action on the session. Return False if the session closed.

    The caller holds the lock of the state file.
    """
    if action == "pause":
        s["paused_at"] = at.isoformat()
        log.info("session paused at %s", s["paused_at"])
        events.emit("paused", s)
    elif action == "resume":
        paused_at = datetime.fromisoformat(s["paused_at"])
        s["pauses"].append({"from": s["paused_at"], "to": at.isoformat()})
        planned_end = datetime.fromisoformat(s["planned_end"]) + (at - paused_at)
        s["planned_end"] = planned_end.isoformat()
        s["paused_at"] = None
        log.info("session on again, ends %s", s["planned_end"])
        events.emit("resumed", s)
    elif action == "ring":
        s["score_due"] = (now + timedelta(seconds=outcome.SCORE_WAIT)).isoformat()
        log.info("timebox ended, score due %s", s["score_due"])
        events.emit("timebox_ended", s)
        open_score(s)
    elif action == "cancel":
        state.remove()
        lifecycle.finish(s, "cancelled", at, None)
        return False
    elif action == "default_score":
        state.remove()
        lifecycle.finish(s, "completed",
                         datetime.fromisoformat(s["planned_end"]),
                         outcome.DEFAULT_SCORE)
        return False
    return True


def tick(now: datetime | None = None) -> bool:
    """Check the open session one time. Return False if no session is open."""
    now = now or datetime.now()
    if not state.STATE.exists():
        return False
    # Read the Mac before the lock. A slow read must not hold up a command
    # of the user. The display flag costs a process, so read it only when
    # it can change the decision.
    idle = activity.idle_seconds()
    awake = idle >= outcome.IDLE_LIMIT and activity.display_awake()
    with state.locked():
        s = state.load()
        if s is None:
            return False
        # One check can need more than one action: a long sleep is a
        # pause first, and then a cancel.
        for _ in range(4):
            action, at = outcome.decide(s, now, idle, awake)
            if action == "none":
                break
            if not _apply(s, action, at, now):
                return False
        s["seen"] = now.isoformat()
        state.save(s)
        return True


def run(sleep=time.sleep) -> None:
    """Keep the open session until it closes. Only one keeper runs."""
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with LOCK.open("w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        try:
            while tick():
                sleep(TICK)
        except Exception:
            # A keeper that a start made has no terminal. The log is the
            # only record of the failure.
            log.exception("the keeper stopped")
            raise

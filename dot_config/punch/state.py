"""Keep the state of the open session in one file, under one lock.

The keeper, the prompts, and the commands all change the open session. Each
change holds the lock. Thus a close and a write cannot cross, and a closed
session cannot come back.
"""
import fcntl
import json
import logging
import os
from contextlib import contextmanager
from pathlib import Path

import mac_channel

log = logging.getLogger("punch")

STATE = Path.home() / ".local/state/punch.json"
LOCK = Path.home() / ".local/state/punch.lock"
# A state file that does not parse goes here, so that punch can start again.
BAD = Path.home() / ".local/state/punch.json.bad"
# The keys that each session has.
KEYS = {"topic", "start", "planned_end"}


@contextmanager
def locked():
    """Hold the lock of the state file. The lock is not reentrant."""
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with LOCK.open("w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def load():
    """Return the open session, or None. The caller holds the lock.

    A file that does not parse, or that is not a session, is moved to BAD.
    It reads as no session, because a damaged file must not block each
    later start. A toast tells the user.
    """
    try:
        text = STATE.read_text()
    except FileNotFoundError:
        return None
    try:
        s = json.loads(text)
    except ValueError:
        s = None
    if not isinstance(s, dict) or not KEYS <= s.keys():
        log.error("the state file is damaged; moved it to %s", BAD)
        os.replace(STATE, BAD)
        mac_channel.toast("Punch lost the open session — see the punch log")
        return None
    # A session of the old punch has no pause list.
    s.setdefault("pauses", [])
    return s


def save(s: dict) -> None:
    """Write the session. The caller holds the lock.

    The write goes to a temporary file first, so a reader never gets half
    a file.
    """
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_name(STATE.name + ".tmp")
    tmp.write_text(json.dumps(s, indent=2))
    os.replace(tmp, STATE)


def remove() -> None:
    """Remove the state file. The caller holds the lock."""
    STATE.unlink(missing_ok=True)


def create(s: dict) -> bool:
    """Open a session. Return False if a session is already open."""
    with locked():
        if load() is not None:
            return False
        save(s)
        return True


def update(fn):
    """Change the open session with fn(s). Return the session, or None.

    With no open session, fn does not run and nothing is written.
    """
    with locked():
        s = load()
        if s is None:
            return None
        fn(s)
        save(s)
        return s


def close(when=None):
    """Close the open session and return it. Return None if none closed.

    If `when` is given, the session closes only when when(s) is true.
    """
    with locked():
        s = load()
        if s is None or (when is not None and not when(s)):
            return None
        remove()
        return s

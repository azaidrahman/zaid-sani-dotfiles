from datetime import datetime, timedelta

import pytest

from outcome import decide


def at(hour: int, minute: int, second: int = 0) -> datetime:
    return datetime(2026, 12, 7, hour, minute, second)


def session(now: datetime, **change) -> dict:
    """Return a session from 10:00 to 10:50 that the keeper saw 5 seconds ago."""
    s = {
        "start": at(10, 0).isoformat(),
        "planned_end": at(10, 50).isoformat(),
        "pauses": [],
        "paused_at": None,
        "score_due": None,
        "seen": (now - timedelta(seconds=5)).isoformat(),
    }
    s.update({k: v.isoformat() if isinstance(v, datetime) else v
              for k, v in change.items()})
    return s


CASES = [
    # name, change, now, idle, display awake, action, time of the action
    ("a session that runs",
     {}, at(10, 20), 10, False, "none", None),
    ("five idle minutes pause, back-dated",
     {}, at(10, 20), 300, False, "pause", at(10, 15)),
    ("four idle minutes and 59 seconds do not pause",
     {}, at(10, 20), 299, False, "none", None),
    ("a video keeps the session on",
     {}, at(10, 20), 900, True, "none", None),
    ("input after the pause resumes",
     {"paused_at": at(10, 15)}, at(10, 22), 2, False, "resume", at(10, 22)),
    ("no input keeps the pause",
     {"paused_at": at(10, 15)}, at(10, 22), 420, False, "none", None),
    ("an idle time that reads a little short keeps the pause",
     {"paused_at": at(10, 15)}, at(10, 22), 419.9, False, "none", None),
    ("a wake with no input keeps the pause",
     {"paused_at": at(10, 15), "seen": at(10, 16)},
     at(10, 40), 400, False, "none", None),
    ("a pause of 30 minutes cancels at its start",
     {"paused_at": at(10, 15)}, at(10, 45), 1800, False, "cancel", at(10, 15)),
    ("a return after 30 minutes still cancels",
     {"paused_at": at(10, 15)}, at(10, 50), 1, False, "cancel", at(10, 15)),
    ("input does not end a pause that the user started",
     {"paused_at": at(10, 15), "manual_pause": True},
     at(10, 22), 2, False, "none", None),
    ("a pause that the user started can last more than 30 minutes",
     {"paused_at": at(10, 15), "manual_pause": True},
     at(10, 45), 1800, False, "none", None),
    ("a pause that the user started cancels after 2 hours, at its start",
     {"paused_at": at(10, 15), "manual_pause": True},
     at(12, 15), 1, False, "cancel", at(10, 15)),
    ("the planned end rings",
     {}, at(10, 50), 10, False, "ring", at(10, 50)),
    ("a pause does not ring",
     {"paused_at": at(10, 45)}, at(10, 52), 420, False, "none", None),
    ("a sleep of 5 minutes is a pause from the last check",
     {"seen": at(10, 20)}, at(10, 26), 1, False, "pause", at(10, 20)),
    ("a short gap is work",
     {"seen": at(10, 20)}, at(10, 24), 1, False, "none", None),
    ("a clock that went back changes nothing",
     {"seen": at(10, 40)}, at(10, 20), 1, False, "none", None),
    ("the default score comes when the score is due",
     {"score_due": at(10, 53)}, at(10, 53), 1, False, "default_score", None),
    ("before the score is due nothing happens, also when idle",
     {"score_due": at(10, 53)}, at(10, 52), 600, False, "none", None),
    ("a pause does not start before the session",
     {"start": at(10, 18)}, at(10, 20), 400, False, "pause", at(10, 18)),
]


@pytest.mark.parametrize("name,change,now,idle,awake,action,when", CASES,
                         ids=[c[0] for c in CASES])
def test_decide(name, change, now, idle, awake, action, when):
    got, got_when = decide(session(now, **change), now, idle, awake)
    assert got == action
    if when is not None:
        assert got_when == when

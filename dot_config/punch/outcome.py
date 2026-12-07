"""Decide what the keeper does with the open session."""
from datetime import datetime, timedelta

# The user must be idle this long before the session pauses.
IDLE_LIMIT = 300
# A pause this long closes the session.
PAUSE_LIMIT = 1800
# A pause that the user started can be longer, for a meal or a meeting.
MANUAL_PAUSE_LIMIT = 7200
# The seconds that a finished timebox waits for its score.
SCORE_WAIT = 180
# The score of a session that nobody scored.
DEFAULT_SCORE = 5


def _time(text):
    return None if text is None else datetime.fromisoformat(text)


def decide(s: dict, now: datetime, idle: float, display_awake: bool):
    """Return the action for the open session and the time it applies to.

    The actions are none, pause, resume, cancel, ring, and default_score.
    The function reads the state and changes nothing. The first rule that
    applies gives the action.
    """
    score_due = _time(s.get("score_due"))
    if score_due is not None:
        # The timebox ended. Only the score is left.
        return ("default_score", now) if now >= score_due else ("none", now)

    paused_at = _time(s.get("paused_at"))
    if paused_at is not None:
        manual = bool(s.get("manual_pause"))
        limit = MANUAL_PAUSE_LIMIT if manual else PAUSE_LIMIT
        if (now - paused_at).total_seconds() >= limit:
            return "cancel", paused_at
        if manual:
            # The user started this pause, so only the user ends it. Input
            # does not end it: the user can be at the Mac for other work.
            return "none", now
        # Input since the last check means that the user is back. The idle
        # time is not compared with the start of the pause: the two come
        # from different clocks. A long gap is a sleep, and the idle time
        # after a sleep can be short with no input.
        seen = _time(s.get("seen"))
        gap = -1 if seen is None else (now - seen).total_seconds()
        if 0 <= gap < IDLE_LIMIT and idle < gap:
            return "resume", now
        return "none", now

    # Time that the keeper did not see is not work: a sleep, a restart, or
    # a keeper that stopped. A clock that went back gives a negative gap,
    # and that is not a pause.
    seen = _time(s.get("seen"))
    if seen is not None and (now - seen).total_seconds() >= IDLE_LIMIT:
        return "pause", seen

    planned_end = datetime.fromisoformat(s["planned_end"])
    if idle >= IDLE_LIMIT and not display_awake:
        # The pause starts at the last input. It cannot start before the
        # session or inside an earlier pause.
        floor = [datetime.fromisoformat(s["start"])]
        floor += [datetime.fromisoformat(p["to"]) for p in s.get("pauses", [])]
        pause_start = max(now - timedelta(seconds=idle), *floor)
        if pause_start < planned_end:
            return "pause", pause_start

    if now >= planned_end:
        return "ring", planned_end
    return "none", now

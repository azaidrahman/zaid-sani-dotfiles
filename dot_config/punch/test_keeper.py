import fcntl
import logging
from datetime import datetime, timedelta

import pytest

import activity
import keeper
import lifecycle
import sessions
import state


def at(hour: int, minute: int) -> datetime:
    return datetime(2026, 12, 7, hour, minute)


def test_a_pause_and_a_resume_move_the_planned_end(env):
    env.start("Work", 50, at(10, 0))
    env.idle = 300
    env.tick(at(10, 20))                           # pause from 10:15
    env.idle = 1
    env.tick(at(10, 27))                           # resume, 12 minutes later
    s = state.load()
    assert s["planned_end"] == at(11, 2).isoformat() and s["paused_at"] is None
    assert [e[0] for e in env.emitted] == ["started", "paused", "resumed"]


def test_the_end_of_the_timebox_rings_then_takes_the_default_score(env):
    env.start("Work", 50, at(10, 0))
    assert env.tick(at(10, 50)) is True
    assert state.load()["score_due"] == at(10, 53).isoformat()
    assert env.spawned[-1][0] == "score-prompt"
    assert env.tick(at(10, 53)) is False
    row = sessions.read()[-1]
    assert (row["status"], row["end"], row["distraction"]) == \
           ("completed", "10:50", "5")


def test_a_long_sleep_cancels_at_the_last_check(env):
    env.start("Work", 50, at(10, 0))
    state.update(lambda s: s.update(seen=at(10, 20).isoformat()))
    assert keeper.tick(now=at(13, 20)) is False
    row = sessions.read()[-1]
    assert (row["status"], row["end"], row["hours"]) == \
           ("cancelled", "10:20", "0.33")


def test_the_display_flag_is_read_only_after_five_idle_minutes(env):
    env.start("Work", 50, at(10, 0))
    env.idle = 10
    env.tick(at(10, 5))
    assert env.display_reads == 0


def test_a_tick_after_the_user_ended_the_session_does_nothing(env):
    env.start("Work", 50, at(10, 0))
    lifecycle.end(now=at(10, 30))
    assert keeper.tick(now=at(10, 31)) is False
    assert len(sessions.read()) == 1 and state.load() is None


def test_a_second_keeper_does_not_run(env, monkeypatch):
    ticks = []

    def fail_if_called(seconds):
        raise AssertionError("the second keeper must not wait")

    env.start("Work", 50, at(10, 0))
    monkeypatch.setattr(keeper, "tick",
                        lambda now=None: ticks.append(1) or False)
    with open(keeper.LOCK, "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        keeper.run(sleep=fail_if_called)
    assert ticks == []


def test_a_sleep_and_a_return_make_one_pause(env):
    env.start("Work", 50, at(10, 0))
    state.update(lambda s: s.update(seen=at(10, 20).isoformat()))
    env.idle = 1
    keeper.tick(now=at(10, 30))                    # the Mac wakes up
    keeper.tick(now=at(10, 30) + timedelta(seconds=5))
    s = state.load()
    assert len(s["pauses"]) == 1 and s["paused_at"] is None
    assert s["planned_end"] == (at(11, 0) + timedelta(seconds=5)).isoformat()
    assert [e[0] for e in env.emitted] == ["started", "paused", "resumed"]


def test_a_slow_read_of_the_mac_does_not_hold_the_lock(env, monkeypatch):
    def idle():
        # This raises if the keeper holds the lock of the state file.
        with open(state.LOCK, "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return 1.0

    env.start("Work", 50, at(10, 0))
    monkeypatch.setattr(activity, "idle_seconds", idle)
    assert env.tick(at(10, 5)) is True


def test_a_keeper_that_fails_logs_the_error(env, monkeypatch, caplog):
    def fail(now=None):
        raise ValueError("bad state")

    monkeypatch.setattr(keeper, "tick", fail)
    with caplog.at_level(logging.ERROR), pytest.raises(ValueError):
        keeper.run(sleep=lambda seconds: None)
    assert "the keeper stopped" in caplog.text

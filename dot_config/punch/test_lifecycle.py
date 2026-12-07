from datetime import datetime

import pytest

import lifecycle
import sessions
import state


def at(hour: int, minute: int) -> datetime:
    return datetime(2026, 12, 7, hour, minute)


def test_a_start_opens_the_session_and_waits_for_nothing(env):
    env.start("Work", 50, at(10, 0), "fix login")
    assert state.load()["planned_end"] == at(10, 50).isoformat()
    assert [c[0] for c in env.spawned] == ["cal-create", "keep"]
    assert env.emitted == [("started", None)]


def test_a_second_start_is_refused(env):
    env.start("Work", 50, at(10, 0))
    with pytest.raises(lifecycle.SessionOpen):
        env.start("Go", 25, at(10, 5))
    assert state.load()["topic"] == "Work"


def test_an_early_end_logs_a_cancelled_row_and_marks_the_event(env):
    env.start("Work", 50, at(10, 0))
    lifecycle.end(now=at(10, 30))
    row = sessions.read()[-1]
    assert (row["status"], row["end"], row["hours"], row["distraction"]) == \
           ("cancelled", "10:30", "0.5", "")
    assert env.spawned[-1][0] == "cal-close" and " (cancelled)" in env.spawned[-1]


def test_an_end_in_a_pause_stops_at_the_start_of_the_pause(env):
    env.start("Work", 50, at(10, 0))
    state.update(lambda s: s.update(paused_at=at(10, 20).isoformat()))
    lifecycle.end(now=at(10, 40))
    assert sessions.read()[-1]["end"] == "10:20"


def test_an_end_after_the_timebox_logs_a_completed_row_with_no_score(env):
    # The timebox ran in full, so the session is not cancelled. The user
    # gave no score, so the row has none.
    env.start("Work", 50, at(10, 0))
    state.update(lambda s: s.update(score_due=at(10, 53).isoformat()))
    lifecycle.end(now=at(10, 51))
    row = sessions.read()[-1]
    assert (row["status"], row["end"], row["distraction"]) == \
           ("completed", "10:50", "")


def test_a_discard_writes_no_row_and_marks_the_event(env):
    env.start("Work", 50, at(10, 0))
    lifecycle.discard(now=at(10, 10))
    assert sessions.read() == [] and state.load() is None
    assert " (discarded)" in env.spawned[-1]


def test_a_score_before_the_timebox_ended_is_refused(env):
    env.start("Work", 50, at(10, 0))
    assert lifecycle.score(3) is None and state.load() is not None


def test_a_row_that_cannot_be_saved_still_sends_the_event(env, monkeypatch):
    def refuse(row, path=None):
        raise OSError("the vault is gone")
    monkeypatch.setattr(sessions, "append", refuse)
    env.start("Work", 50, at(10, 0))
    lifecycle.end(now=at(10, 30))
    assert env.emitted[-1][0] == "cancelled" and "not saved" in env.toasts[-1]


def test_a_pause_of_the_user_starts_now_and_tells_the_channels(env):
    env.start("Work", 50, at(10, 0))
    s = lifecycle.pause(now=at(10, 20))
    assert s == state.load()
    assert (s["paused_at"], s["manual_pause"]) == (at(10, 20).isoformat(), True)
    assert env.emitted[-1][0] == "paused"


def test_a_resume_moves_the_end_by_the_length_of_the_pause(env):
    env.start("Work", 50, at(10, 0))
    state.update(lambda s: s.update(paused_at=at(10, 20).isoformat(),
                                    manual_pause=True))
    s = lifecycle.resume(now=at(10, 35))
    assert s["pauses"] == [{"from": at(10, 20).isoformat(),
                            "to": at(10, 35).isoformat()}]
    assert s["planned_end"] == at(11, 5).isoformat()
    assert s["paused_at"] is None and not s["manual_pause"]
    assert env.emitted[-1][0] == "resumed"


@pytest.mark.parametrize("command,change", [
    (lifecycle.pause, {"score_due": at(10, 53).isoformat()}),
    (lifecycle.pause, {"paused_at": at(10, 15).isoformat()}),
    (lifecycle.resume, {}),
], ids=["a pause after the timebox", "a pause in a pause",
        "a resume with no pause"])
def test_a_command_that_does_not_fit_the_session_changes_nothing(
        env, command, change):
    env.start("Work", 50, at(10, 0))
    before = state.update(lambda s: s.update(change))
    assert command(now=at(10, 20)) is None
    assert state.load() == before and env.emitted[-1][0] == "started"

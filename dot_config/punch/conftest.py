"""The shared fixture of the lifecycle tests and the keeper tests."""
from datetime import timedelta
from types import SimpleNamespace

import pytest

import activity
import alarm
import events
import keeper
import lifecycle
import mac_channel
import sessions
import state


@pytest.fixture(autouse=True)
def no_real_alarm(tmp_path, monkeypatch):
    """Keep each test away from the alarm of the user."""
    monkeypatch.setattr(alarm, "PID", tmp_path / "punch-alarm.pid")


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Point each path at tmp_path, and record each side effect.

    No process starts, no toast shows, no panel opens, and the idle time
    is the value that the test sets.
    """
    e = SimpleNamespace(spawned=[], emitted=[], toasts=[], panels=[],
                        idle=1.0, display=False, display_reads=0)
    monkeypatch.setattr(state, "STATE", tmp_path / "punch.json")
    monkeypatch.setattr(state, "LOCK", tmp_path / "punch.lock")
    monkeypatch.setattr(state, "BAD", tmp_path / "punch.json.bad")
    monkeypatch.setattr(sessions, "FILE", tmp_path / "sessions.csv")
    monkeypatch.setattr(keeper, "LOCK", tmp_path / "punch-keeper.lock")
    monkeypatch.setattr(lifecycle, "spawn",
                        lambda *args: e.spawned.append(args))
    monkeypatch.setattr(events, "emit",
                        lambda name, s, hours=None: e.emitted.append((name, hours)))
    monkeypatch.setattr(mac_channel, "toast", e.toasts.append)
    monkeypatch.setattr(keeper, "open_score",
                        lambda s: e.panels.append(s["topic"]))
    monkeypatch.setattr(activity, "idle_seconds", lambda: e.idle)

    def display_awake():
        e.display_reads += 1
        return e.display
    monkeypatch.setattr(activity, "display_awake", display_awake)

    def start(topic, minutes, at, focus=""):
        return lifecycle.open_session(topic, minutes, at, focus, now=at)

    def tick(t):
        # The keeper saw the session 5 seconds ago. Without this, a test
        # with few checks looks like a sleep.
        state.update(lambda s: s.update(
            seen=(t - timedelta(seconds=5)).isoformat()))
        return keeper.tick(now=t)

    e.start, e.tick = start, tick
    return e

from datetime import datetime

import pytest

import events
import mac_channel

SESSION = {
    "topic": "Work",
    "focus": "fix login",
    "start": "2026-12-07T10:00:00",
    "planned_end": "2026-12-07T10:50:00",
    "minutes": 50,
    "source": "live",
    "pauses": [],
    "seen": "2026-12-07T10:20:00",
}


def channel(folder, name: str, body: str) -> None:
    path = folder / name
    path.write_text("#!/bin/sh\n" + body + "\n")
    path.chmod(0o755)


def test_the_payload_names_the_event_and_the_session():
    p = events.payload("completed", SESSION, datetime(2026, 12, 7, 10, 50), 0.83)
    assert p["event"] == "completed" and p["hours"] == 0.83
    assert p["time"] == "2026-12-07T10:50:00"
    assert p["session"]["topic"] == "Work"
    assert set(p["session"]) == {"topic", "focus", "start", "planned_end",
                                 "minutes", "source"}


def test_a_channel_that_hangs_gives_a_warning_and_the_next_one_still_runs(tmp_path):
    channel(tmp_path, "a-slow", "exec sleep 30")
    channel(tmp_path, "b-ok", 'cat > "$(dirname "$0")/out.txt"')
    warnings = events.run_channels('{"event": "started"}', tmp_path, limit=0.5)
    assert len(warnings) == 1 and "a-slow" in warnings[0]
    assert (tmp_path / "out.txt").read_text() == '{"event": "started"}'


def test_a_missing_channel_directory_is_not_an_error(tmp_path):
    assert events.run_channels("{}", tmp_path / "none", limit=1) == []


def test_emit_returns_when_the_runner_cannot_start(monkeypatch):
    def refuse(*args, **kwargs):
        raise OSError("no process")
    monkeypatch.setattr(events.subprocess, "Popen", refuse)
    events.emit("started", SESSION)


@pytest.mark.parametrize("event,hours,text", [
    ("started", None, "Work — running, ends 10:50"),
    ("paused", None, "Work — paused"),
    ("resumed", None, "Work — on again, ends 10:50"),
    ("timebox_ended", None, "Work — timebox ended"),
    ("completed", 0.83, "Work completed — 0.83 h logged"),
    ("cancelled", 0.83, "Work cancelled — 0.83 h logged"),
    ("discarded", None, "Work discarded — nothing logged"),
    ("unknown", None, None),
])
def test_the_toast_text_of_each_event(event, hours, text):
    p = events.payload(event, SESSION, datetime(2026, 12, 7, 10, 20), hours)
    assert mac_channel.text_for(p) == text

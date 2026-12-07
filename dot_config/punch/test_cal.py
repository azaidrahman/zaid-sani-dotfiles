import json
import logging
from datetime import datetime

import pytest

import cal

START = datetime(2026, 12, 7, 10, 0)
END = datetime(2026, 12, 7, 10, 50)
REAL_END = datetime(2026, 12, 7, 10, 30)


class FakeOsa:
    """Stand in for osascript. Record each call, and return or raise."""

    def __init__(self):
        self.calls = []
        self.returns = "ok"
        self.raises = None

    def __call__(self, script, *args):
        self.calls.append((script, *args))
        if self.raises is not None:
            raise self.raises
        return self.returns


@pytest.fixture
def fake_osa(tmp_path, monkeypatch):
    fake = FakeOsa()
    monkeypatch.setattr(cal, "_osascript", fake)
    monkeypatch.setattr(cal, "EVENTS", tmp_path)
    return fake


def test_the_create_leaves_the_uid_for_the_close(fake_osa):
    fake_osa.returns = "UID-1"
    cal.run_create("Work", START, END)
    assert json.loads(cal.event_file(START).read_text()) == {"uid": "UID-1"}


def test_the_close_waits_for_the_create(fake_osa):
    naps = []

    def fake_sleep(seconds):
        naps.append(seconds)
        if len(naps) == 3:
            cal.event_file(START).write_text(json.dumps({"uid": "UID-1"}))

    cal.run_close(START, REAL_END, " (cancelled)", wait=10, sleep=fake_sleep)
    assert fake_osa.calls[-1][1:3] == ("UID-1", " (cancelled)")
    assert not cal.event_file(START).exists()


def test_the_close_leaves_the_event_of_another_session(fake_osa, caplog):
    other = cal.event_file(END)
    other.write_text(json.dumps({"uid": "OTHER"}))
    with caplog.at_level(logging.WARNING):
        cal.run_close(START, REAL_END, "", wait=3, sleep=lambda s: None)
    assert fake_osa.calls == []
    assert "no calendar event" in caplog.text
    assert other.exists()


def test_a_calendar_that_fails_only_logs(fake_osa, caplog):
    fake_osa.raises = RuntimeError("AppleEvent timed out")
    with caplog.at_level(logging.WARNING):
        cal.run_create("Work", START, END)
    assert "timed out" in caplog.text
    assert not cal.event_file(START).exists()

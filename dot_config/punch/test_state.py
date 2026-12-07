import json
import logging

import pytest

import mac_channel
import state


@pytest.fixture
def toasts(tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(state, "STATE", tmp_path / "punch.json")
    monkeypatch.setattr(state, "LOCK", tmp_path / "punch.lock")
    monkeypatch.setattr(state, "BAD", tmp_path / "punch.json.bad")
    monkeypatch.setattr(mac_channel, "toast", shown.append)
    return shown


def session(topic: str, **more) -> dict:
    return {"topic": topic, "start": "2026-12-07T10:00:00",
            "planned_end": "2026-12-07T10:50:00", "pauses": [], **more}


def test_a_second_create_does_not_replace_the_open_session(toasts):
    assert state.create(session("Work")) is True
    assert state.create(session("Go")) is False
    assert state.load()["topic"] == "Work"


def test_an_update_after_a_close_does_not_bring_the_session_back(toasts):
    state.create(session("Work"))
    assert state.close()["topic"] == "Work"
    assert state.update(lambda s: s.update(seen="x")) is None
    assert state.close() is None
    assert not state.STATE.exists()


def test_a_close_with_a_false_condition_keeps_the_session(toasts):
    state.create(session("Work", score_due=None))
    assert state.close(lambda s: s["score_due"] is not None) is None
    assert state.load()["topic"] == "Work"


@pytest.mark.parametrize("text", ['{"topic": "Wo', "{}", "[1]"],
                         ids=["half a file", "no session keys", "a list"])
def test_a_damaged_file_is_moved_away_and_the_user_is_told(text, toasts, caplog):
    state.STATE.write_text(text)
    with caplog.at_level(logging.ERROR):
        assert state.load() is None
    assert state.BAD.read_text() == text
    assert not state.STATE.exists()
    assert "damaged" in caplog.text
    assert len(toasts) == 1 and "punch log" in toasts[0]
    assert state.create(session("Go")) is True


def test_a_session_of_the_old_punch_gets_an_empty_pause_list(toasts):
    old = session("Work")
    del old["pauses"]
    state.STATE.write_text(json.dumps(old))
    assert state.load()["pauses"] == []

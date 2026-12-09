import json
from datetime import date, datetime

import pytest

import punch
import sessions
import state


def row(uid: str) -> str:
    """Return the value that Alfred gives for the selected row of a list."""
    return json.dumps({"uid": uid, "row.text": uid})


@pytest.fixture
def ui(env, tmp_path, monkeypatch):
    """Point the files of the panel at tmp_path. Return the shared fixture."""
    topics = tmp_path / "Topics.md"
    topics.write_text("---\ntags: workbook\n---\nGo\nWork\n")
    monkeypatch.setattr(punch, "TOPICS", topics)
    monkeypatch.setattr(punch, "DRAFT", tmp_path / "punch-panel.json")
    monkeypatch.setattr(punch, "DRAFT_LOCK", tmp_path / "punch-panel.lock")
    monkeypatch.setattr(punch, "SECTION_FLAG", tmp_path / "punch-pill.hidden")
    return env


def test_day_notes_gives_the_sessions_of_the_day_in_start_order(tmp_path, monkeypatch):
    from sessions import append, build_row
    monkeypatch.setattr(punch.sessions, "FILE", tmp_path / "sessions.csv")
    append(build_row("Go", datetime(2026, 8, 7, 14, 30), datetime(2026, 8, 7, 15, 0),
                     "completed", 3))
    append(build_row("Kubernetes", datetime(2026, 8, 7, 9, 0), datetime(2026, 8, 7, 10, 0),
                     "completed", 3))
    append(build_row("Terraform", datetime(2026, 8, 8, 9, 0), datetime(2026, 8, 8, 10, 0),
                     "completed", 3))
    assert punch.day_notes(date(2026, 8, 7)) == [
        ("Kubernetes", datetime(2026, 8, 7, 9, 0), datetime(2026, 8, 7, 10, 0)),
        ("Go", datetime(2026, 8, 7, 14, 30), datetime(2026, 8, 7, 15, 0)),
    ]


def test_last_topic_is_the_session_that_starts_last(tmp_path, monkeypatch):
    # A retro session is written after the live one, but it started earlier.
    from sessions import append, build_row
    monkeypatch.setattr(punch.sessions, "FILE", tmp_path / "sessions.csv")
    append(build_row("Go", datetime(2026, 8, 7, 14, 30), datetime(2026, 8, 7, 15, 0),
                     "completed", 3))
    append(build_row("Kubernetes", datetime(2026, 8, 7, 9, 0), datetime(2026, 8, 7, 10, 0),
                     "completed", 3, source="retro"))
    assert punch.last_topic() == "Go"


def test_a_damaged_row_of_the_csv_is_left_out(tmp_path, monkeypatch):
    # The panel reads the CSV for each command. One row that a person
    # changed by hand must not stop the panel.
    from sessions import append, build_row
    monkeypatch.setattr(punch.sessions, "FILE", tmp_path / "sessions.csv")
    append(build_row("Go", datetime(2026, 8, 7, 9, 0), datetime(2026, 8, 7, 10, 0),
                     "completed", 3))
    append(build_row("Work", datetime(2026, 8, 7, 14, 30), datetime(2026, 8, 7, 15, 0),
                     "completed", 3))
    text = punch.sessions.FILE.read_text()
    punch.sessions.FILE.write_text(text.replace("14:30", "soon"))
    assert punch.last_topic() == "Go"
    assert punch.day_notes(date(2026, 8, 7)) == [
        ("Go", datetime(2026, 8, 7, 9, 0), datetime(2026, 8, 7, 10, 0))]


def test_a_new_topic_goes_on_its_own_line_at_the_end(tmp_path, monkeypatch):
    topics = tmp_path / "Topics.md"
    topics.write_text("Go\nWork")
    monkeypatch.setattr(punch, "TOPICS", topics)
    punch.add_topic("Research")
    assert topics.read_text() == "Go\nWork\nResearch\n"


def test_a_live_start_opens_the_session_and_shows_the_section_again(
        monkeypatch, tmp_path):
    # The user hid the punch section in the last session. A new session
    # must show.
    opened = []
    flag = tmp_path / "punch-pill.hidden"
    flag.touch()
    monkeypatch.setattr(punch, "SECTION_FLAG", flag)
    monkeypatch.setattr(
        punch.lifecycle, "open_session",
        lambda topic, minutes, start_at, focus="": opened.append(
            (topic, minutes, focus)))
    assert punch.start_live("Work", 50, datetime.now(), "fix login") is True
    assert opened == [("Work", 50, "fix login")] and not flag.exists()


def test_a_start_on_an_open_session_is_refused(monkeypatch, tmp_path):
    def refuse(*a, **k):
        raise punch.lifecycle.SessionOpen("A session is already open.")

    monkeypatch.setattr(punch, "SECTION_FLAG", tmp_path / "punch-pill.hidden")
    monkeypatch.setattr(punch.lifecycle, "open_session", refuse)
    assert punch.start_live("Work", 50, datetime.now()) is False


def test_the_section_flag_flips(monkeypatch, tmp_path):
    monkeypatch.setattr(punch, "SECTION_FLAG", tmp_path / "punch-pill.hidden")
    assert punch.toggle_section() is True and punch.SECTION_FLAG.exists()
    assert punch.toggle_section() is False and not punch.SECTION_FLAG.exists()


def test_off_for_today_flips_and_ends_with_the_day(monkeypatch, tmp_path):
    # The card reads this date. The red look stays off until the next day.
    monkeypatch.setattr(punch, "OFF_DAY", tmp_path / "punch-off-day")
    mon, tue = datetime(2026, 12, 7, 9, 30), datetime(2026, 12, 8, 9, 30)
    assert punch.toggle_off_today(mon) is True
    assert punch.OFF_DAY.read_text().strip() == "2026-12-07"
    assert punch.is_off_today(mon) and not punch.is_off_today(tue)
    # The date of an earlier day does not count. The key turns it off again.
    assert punch.toggle_off_today(tue) is True and punch.is_off_today(tue)
    assert punch.toggle_off_today(tue) is False and not punch.is_off_today(tue)


def test_the_keys_of_the_panel_start_a_session(ui):
    punch.ui("open", [])
    punch.ui("do", ["next", "", row("Go")])
    punch.ui("do", ["next", "fix the parser"])
    punch.ui("do", ["next", "", row("25")])
    punch.ui("do", ["next", "", row("now")])
    action = punch.ui("do", ["confirm"])
    s = state.load()
    assert (s["topic"], s["focus"], s["minutes"]) == ("Go", "fix the parser", 25)
    assert "finish" in action


def test_the_end_key_of_the_panel_writes_the_row(ui):
    ui.start("Work", 50, datetime.now())
    punch.ui("open", [])
    action = punch.ui("do", ["end"])
    assert [r["status"] for r in sessions.read()] == ["cancelled"]
    assert "finish" in action


def test_the_engine_gives_each_key_to_its_lifecycle_function(monkeypatch):
    calls = []
    monkeypatch.setattr(punch.lifecycle, "score",
                        lambda n: calls.append(("score", n)))
    monkeypatch.setattr(punch.lifecycle, "discard",
                        lambda: calls.append(("discard",)))
    monkeypatch.setattr(punch.lifecycle, "pause",
                        lambda: calls.append(("pause",)))
    monkeypatch.setattr(punch.lifecycle, "resume",
                        lambda: calls.append(("resume",)))
    engine = punch.Engine()
    engine.score(7)
    engine.discard()
    engine.pause()
    engine.resume()
    assert calls == [("score", 7), ("discard",), ("pause",), ("resume",)]


@pytest.mark.parametrize("word", ["end", "discard", "pause", "resume"])
def test_a_command_word_of_the_card_runs_its_lifecycle_function(monkeypatch, word):
    # The corner card runs these words. See buttonPlan in corner-card.swift.
    calls = []
    monkeypatch.setattr(punch.lifecycle, word, lambda: calls.append(word))
    punch.command([word])
    assert calls == [word]


def test_an_open_starts_from_a_new_draft(ui):
    # The draft file stays after the panel closes. The next open must not
    # show the answers of the last time.
    punch.ui("open", [])
    punch.ui("do", ["next", "", row("Go")])
    punch.ui("open", [])
    draft = punch.load_draft()
    assert (draft["screen"], draft["topic"]) == ("topic", None)


def test_the_focus_command_shows_the_screen_again(ui):
    punch.ui("open", [])
    assert "replace" in punch.ui("focus", [])
    assert punch.ui("pulse", []) == {}


def test_a_draft_file_that_does_not_parse_gives_a_new_draft(ui):
    punch.DRAFT.write_text("{not json")
    assert punch.load_draft() == punch.panel.new_draft()


def test_a_ui_command_that_fails_shows_a_hint(ui, monkeypatch):
    def fail(cmd, args):
        raise ValueError("bad draft")

    monkeypatch.setattr(punch, "ui", fail)
    action = json.loads(punch.ui_json(["open"]))
    assert "punch.log" in action["update"]["ids"]["hint"]["text"]

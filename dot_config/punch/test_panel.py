import json
from pathlib import Path
from datetime import datetime

import pytest

import panel
from panel import Context

TOPICS = ["Deep work", "Email", "Planning"]


def at(hour: int, minute: int, second: int = 0) -> datetime:
    return datetime(2026, 12, 7, hour, minute, second)


class Engine:
    """Stand in for the engine. Record each call."""

    def __init__(self):
        self.calls = []
        self.hidden = False
        self.off = False

    def start_live(self, *args):
        self.calls.append(("start_live", *args))
        return True

    def log_retro(self, *args):
        self.calls.append(("log_retro", *args))

    def end(self):
        self.calls.append(("end",))

    def discard(self):
        self.calls.append(("discard",))

    def score(self, n):
        self.calls.append(("score", n))

    def pause(self):
        self.calls.append(("pause",))
        return session(paused_at=at(10, 20), manual_pause=True)

    def resume(self):
        self.calls.append(("resume",))
        return session(planned_end=at(11, 0))

    def toggle_section(self):
        self.calls.append(("pill",))
        self.hidden = not self.hidden
        return self.hidden

    def toggle_off_today(self, now):
        self.calls.append(("off_today",))
        self.off = not self.off
        return self.off

    def play_sound(self, word):
        self.calls.append(("play_sound", word))

    def start_resync(self):
        self.calls.append(("start_resync",))

    def add_topic(self, name):
        self.calls.append(("add_topic", name))


def ctx(now=at(10, 0), **more) -> Context:
    return Context(now=now, topics=TOPICS, **more)


def row(uid: str) -> str:
    """Return the value that Alfred gives for the selected row of a list.

    Alfred 6.0.4 gives one row as one object, not as an array.
    """
    return json.dumps({"uid": uid, "row.text": uid})


def session(**change) -> dict:
    """Return a live session from 10:00 to 10:50."""
    s = {"topic": "Email", "focus": "", "start": at(10, 0).isoformat(),
         "planned_end": at(10, 50).isoformat(), "minutes": 50,
         "pauses": [], "paused_at": None, "score_due": None}
    s.update({k: v.isoformat() if isinstance(v, datetime) else v
              for k, v in change.items()})
    return s


def find(view: dict, ident: str):
    """Return the component with this id in a view, or None."""
    if view.get("id") == ident:
        return view
    for child in view.get("components", []):
        found = find(child, ident)
        if found is not None:
            return found
    return None


def screen_of(action: dict) -> dict:
    return action["replace"]["ids"]["screen"]


def texts_of(view: dict) -> list:
    """Return the text of each label in a view."""
    own = [view["text"]] if view.get("type") == "label" else []
    return own + [text for child in view.get("components", [])
                  for text in texts_of(child)]


def walk(keys, s=None, c=None, engine=None):
    """Open the panel and press each key. Return the draft and the last action."""
    c = c or ctx()
    engine = engine or Engine()
    draft, action = panel.open_panel(s, c)
    for key, *values in keys:
        draft, action = panel.handle(key, values, draft, s, c, engine)
    return draft, action, engine


TO_SUMMARY = [("next", "", row("Email")), ("next", "write it"),
              ("next", "", row("50")), ("next", "", row("now"))]


@pytest.mark.parametrize("s,screen", [
    (None, "topic"),
    (session(), "live"),
    (session(score_due=at(10, 53)), "score"),
], ids=["no session", "a session runs", "the timebox ended"])
def test_the_panel_opens_on_the_screen_of_the_state(s, screen):
    draft, action = panel.open_panel(s, ctx())
    assert draft["screen"] == screen
    assert "replace" in action


def test_the_topic_screen_selects_the_last_topic():
    _, action = panel.open_panel(None, ctx(last_topic="Planning"))
    assert find(screen_of(action), "list")["select"] == "Planning"


def test_the_way_back_keeps_each_answer():
    draft, action, _ = walk(TO_SUMMARY + [("back",), ("back",)])
    assert draft["screen"] == "timebox"
    assert (draft["topic"], draft["focus"], draft["minutes"]) == \
           ("Email", "write it", 50)
    assert find(screen_of(action), "list")["select"] == "50"


def test_the_new_topic_key_uses_the_text_and_not_the_selected_row():
    draft, _, _ = walk([("new", "Design", row("Email"))])
    assert (draft["topic"], draft["new_topic"]) == ("Design", True)


def test_a_step_with_no_topic_stays_and_tells_why():
    draft, action, _ = walk([("next", "", "")])
    assert draft["screen"] == "topic"
    assert "topic" in action["update"]["ids"]["hint"]["text"]


def test_a_start_that_the_engine_refuses_keeps_the_panel_open():
    engine = Engine()
    engine.start_live = lambda *args: False
    _, action, _ = walk(TO_SUMMARY + [("confirm",)], engine=engine)
    assert "already open" in action["update"]["ids"]["hint"]["text"]


def test_a_new_topic_is_added_when_the_session_starts():
    keys = [("next", "Research", ""), ("next", ""), ("next", "", row("25")),
            ("next", "", row("now"))]
    draft, _, engine = walk(keys)
    assert draft["new_topic"] is True and engine.calls == []
    panel.handle("confirm", [], draft, None, ctx(), engine)
    assert engine.calls == [("add_topic", "Research"),
                            ("start_live", "Research", 25, at(10, 0), "")]


SOUNDS = [("rain", "water", "Rain"), ("fireplace", "fire", "Fireplace")]


@pytest.mark.parametrize("uid,played,line", [
    ("rain", [("play_sound", "rain")], "Rain · water plays"),
    ("fire", [("play_sound", "fire")], "Any fire sound plays"),
    ("none", [], "No sound"),
], ids=["a sound", "a mood", "no sound"])
def test_the_sound_of_the_list_plays_when_the_session_starts(uid, played, line):
    c = ctx(sounds=SOUNDS)
    draft, action, engine = walk(
        TO_SUMMARY + [("sound",), ("next", "", row(uid))], c=c)
    assert draft["screen"] == "summary"
    assert any(t.startswith(line) for t in texts_of(screen_of(action)))
    panel.handle("confirm", [], draft, None, c, engine)
    assert engine.calls[1:] == played and engine.calls[0][0] == "start_live"


def test_the_sound_screen_lists_no_sound_then_each_mood_then_each_sound():
    assert [uid for uid, _ in panel.sound_rows(SOUNDS)] == [
        "none", "water", "fire", "rain", "fireplace"]


def test_the_way_back_from_the_sound_screen_keeps_the_sound():
    draft, _, _ = walk(TO_SUMMARY + [("sound",), ("next", "", row("rain")),
                                     ("sound",), ("back",)],
                       c=ctx(sounds=SOUNDS))
    assert (draft["screen"], draft["sound"]) == ("summary", "rain")


def test_a_refused_start_plays_no_sound():
    engine = Engine()
    engine.start_live = lambda *a: False
    c = ctx(sounds=SOUNDS)
    draft, _, _ = walk(TO_SUMMARY + [("sound",), ("next", "", row("rain"))],
                       c=c, engine=engine)
    panel.handle("confirm", [], draft, None, c, engine)
    assert engine.calls == []


@pytest.mark.parametrize("text,minutes,screen", [
    ("45", 45, "start"), ("4x", None, "timebox"), ("0", None, "timebox"),
], ids=["a typed number wins over the list", "a word stays", "zero stays"])
def test_the_timebox_takes_a_typed_number(text, minutes, screen):
    draft, action, _ = walk(TO_SUMMARY[:2] + [("next", text, row("25"))])
    assert (draft["minutes"], draft["screen"]) == (minutes, screen)
    if minutes is None:
        assert text in action["update"]["ids"]["hint"]["text"]


@pytest.mark.parametrize("text,want", [
    ("9", at(9, 0)), ("930", at(9, 30)), ("9:30", at(9, 30)),
    ("14:05", at(14, 5)), ("2pm", at(14, 0)), ("2:15pm", at(14, 15)),
    ("12am", at(0, 0)), ("930pm", at(21, 30)),
    ("25", None), ("9:75", None), ("soon", None),
    # A minus sign gives a time before now.
    ("-50m", at(9, 10)), ("-50", at(9, 10)), ("-1h", at(9, 0)),
    ("-1h30m", at(8, 30)), ("-1h 30", at(8, 30)),
    ("-m", None), ("-24h", None), ("-0", None),
])
def test_parse_time(text, want):
    assert panel.parse_time(text, at(10, 0, 30)) == want


@pytest.mark.parametrize("text,selected,start,screen,hint", [
    ("", "now", None, "summary", None),
    ("", "last", at(9, 0).isoformat(), "summary", None),
    ("9:30", "now", at(9, 30).isoformat(), "summary", None),
    # The hint shows the time that the panel read from the text.
    ("930pm", "now", None, "start", "21:30"),
    ("soon", "now", None, "start", "soon"),
], ids=["now", "the end of the last session", "a typed time wins",
        "a time in the future stays", "a word stays"])
def test_the_start_screen(text, selected, start, screen, hint):
    c = ctx(day=[("Email", at(8, 0), at(9, 0))])
    draft, action, _ = walk(TO_SUMMARY[:3] + [("next", text, row(selected))],
                            c=c)
    assert (draft["start"], draft["screen"]) == (start, screen)
    if hint:
        assert hint in action["update"]["ids"]["hint"]["text"]


@pytest.mark.parametrize("text,want", [
    ("-20m", "✓ 09:40 to 10:30"),
    ("-11h", "✓ yesterday 23:00 to 23:50"),
    ("930pm", "✗ 21:30 is in the future"),
    ("soon", "✗ Not a time"),
    ("", " "),
], ids=["a time that the panel can use", "a time of the day before",
        "a time in the future", "a word",
        "no text"])
def test_the_start_screen_shows_how_it_reads_the_text(text, want):
    draft, action, _ = walk(TO_SUMMARY[:3] + [("preview", text)])
    assert draft["screen"] == "start"
    assert action["update"]["ids"]["preview"]["text"] == want


def test_the_start_screen_opens_with_the_preview_of_its_time():
    keys = TO_SUMMARY[:3] + [("next", "9:30", row("now")), ("back",)]
    view = screen_of(walk(keys)[1])
    assert find(view, "preview")["text"] == "✓ 09:30 to 10:20"
    # Each change of the text asks for a new preview.
    assert [e["action"]["args"][1] for e in find(view, "q")["events"]
            if e["triggers"] == "changed"] == ["preview"]


RETRO = [("next", "", row("Email")), ("next", ""), ("next", "", row("25")),
         ("next", "8:00", "")]


def test_a_retro_session_writes_its_row_with_the_score():
    draft, _, engine = walk(RETRO + [("confirm",)])
    assert draft["screen"] == "retro_score" and engine.calls == []
    draft, _ = panel.handle("score", ["3"], draft, None, ctx(), engine)
    later = ctx(now=at(10, 0, 1))
    _, action = panel.handle("confirm", [], draft, None, later, engine)
    assert engine.calls == [("log_retro", "Email", 25, at(8, 0), "", 3)]
    assert "finish" in action


def test_a_second_return_at_once_does_not_log_the_retro_session():
    # One press of the return key can arrive two times. The second one
    # must not log a score that the user did not see.
    draft, action, engine = walk(RETRO + [("confirm",), ("confirm",)])
    assert (draft["screen"], action, engine.calls) == ("retro_score", {}, [])


def test_the_right_arrow_does_not_start_a_live_session():
    # Only the return key starts a session. The Right arrow goes from step
    # to step, and a hand that holds it must not start a session.
    view = screen_of(walk(TO_SUMMARY)[1])
    assert "→" not in [k["shortcut"] for k in view["shortcuts"]]


def test_a_new_topic_of_a_retro_session_is_added_with_the_row():
    keys = [("next", "Research", ""), ("next", ""), ("next", "", row("25")),
            ("next", "8:00", ""), ("confirm",)]
    draft, _, engine = walk(keys)
    assert engine.calls == []
    panel.handle("confirm", [], draft, None, ctx(now=at(10, 0, 1)), engine)
    assert engine.calls[0] == ("add_topic", "Research")


def test_the_retro_summary_warns_of_an_overlap():
    c = ctx(day=[("Email", at(8, 0), at(9, 0))])
    view = screen_of(walk(RETRO, c=c)[1])
    assert "It overlaps 08:00 Email." in texts_of(view)


def test_the_way_back_from_the_retro_score_writes_nothing():
    draft, _, engine = walk(RETRO + [("confirm",), ("back",)])
    assert draft["screen"] == "summary" and engine.calls == []


@pytest.mark.parametrize("change,left,progress", [
    ({}, "30:00 left", 0.4),
    ({"paused_at": at(10, 15)}, "paused since 10:15", 0.3),
    ({"pauses": [{"from": at(10, 5).isoformat(), "to": at(10, 15).isoformat()}],
      "planned_end": at(11, 0)}, "40:00 left", 0.2),
], ids=["a session that runs", "an open pause", "a closed pause"])
def test_the_live_texts(change, left, progress):
    texts = panel.live_texts(session(**change), at(10, 20))
    assert texts["left"] == left
    assert texts["progress"] == pytest.approx(progress)


def test_a_pulse_leaves_a_start_screen_alone():
    draft, _, _ = walk(TO_SUMMARY[:1])
    assert panel.pulse(draft, None, ctx()) == (draft, {})


def test_the_panel_takes_the_focus_one_time_after_it_opens():
    # A screen that comes before the window shows does not get the focus.
    draft, _ = panel.open_panel(None, ctx(now=at(10, 0, 0)))
    draft, action = panel.pulse(draft, None, ctx(now=at(10, 0, 0)))
    assert action == {}
    draft, action = panel.pulse(draft, None, ctx(now=at(10, 0, 1)))
    assert "replace" in action
    assert panel.pulse(draft, None, ctx(now=at(10, 0, 2)))[1] == {}


def test_a_key_shows_that_the_panel_has_the_focus():
    # After a key, the pulse must not show the screen again. That would
    # remove the text that the user types.
    draft, _ = panel.open_panel(None, ctx(now=at(10, 0, 0)))
    draft, _ = panel.handle("next", ["", row("Email")], draft, None,
                            ctx(now=at(10, 0, 0)), Engine())
    assert panel.pulse(draft, None, ctx(now=at(10, 0, 1)))[1] == {}


def test_the_focus_command_leaves_nothing_for_the_pulse():
    draft, _ = panel.open_panel(None, ctx(now=at(10, 0, 0)))
    draft, action = panel.refocus(draft, None, ctx(now=at(10, 0, 0)))
    assert "replace" in action
    assert panel.pulse(draft, None, ctx(now=at(10, 0, 1)))[1] == {}


def test_a_pulse_updates_the_time_left():
    draft, _ = panel.open_panel(session(), ctx())
    draft, _ = panel.refocus(draft, session(), ctx())
    _, action = panel.pulse(draft, session(), ctx(now=at(10, 20)))
    assert set(action["update"]["ids"]) == {"sub", "left", "bar", "hint"}


@pytest.mark.parametrize("s,call,left,word", [
    (session(), "pause", "paused since 10:20", "resume"),
    (session(paused_at=at(10, 15)), "resume", "40:00 left", "pause"),
], ids=["a session that runs", "a session in a pause"])
def test_the_pause_key_pauses_or_resumes_and_shows_the_result(s, call, left, word):
    draft, action, engine = walk([("pause",)], s=s, c=ctx(now=at(10, 20)))
    assert engine.calls == [(call,)]
    ids = action["update"]["ids"]
    assert ids["left"]["text"] == left and f"P/↩ {word}" in ids["hint"]["text"]


def test_the_p_key_and_the_return_key_are_the_pause_keys():
    view = screen_of(panel.open_panel(session(), ctx())[1])
    pause = [k["shortcut"] for k in view["shortcuts"]
             if k["action"] == panel._do("pause")]
    assert sorted(pause) == ["p", "↩"]


def test_a_pulse_shows_a_pause_that_started_outside_the_panel():
    draft, _ = panel.open_panel(session(), ctx())
    draft, _ = panel.refocus(draft, session(), ctx())
    _, action = panel.pulse(draft, session(paused_at=at(10, 15)),
                            ctx(now=at(10, 20)))
    assert "P/↩ resume" in action["update"]["ids"]["hint"]["text"]


def test_a_pulse_keeps_the_question_of_the_discard():
    draft, _, _ = walk([("discard",)], s=session())
    _, action = panel.pulse(draft, session(), ctx(now=at(10, 20)))
    assert action["update"]["ids"]["hint"]["text"] == panel.DISCARD_HINT


def test_a_pulse_moves_the_live_screen_to_the_score():
    draft, _ = panel.open_panel(session(), ctx())
    draft, action = panel.pulse(draft, session(score_due=at(10, 53)), ctx())
    assert draft["screen"] == "score" and "replace" in action


def test_a_key_for_a_screen_that_is_gone_shows_the_correct_screen():
    engine = Engine()
    draft, _ = panel.open_panel(session(), ctx())
    draft, action = panel.handle("end", [], draft, None, ctx(), engine)
    assert engine.calls == [] and draft["screen"] == "topic"
    assert "replace" in action


def test_a_discard_needs_two_presses_in_a_row():
    keys = [("discard",), ("pill",), ("discard",)]
    _, action, engine = walk(keys, s=session())
    assert engine.calls == [("pill",)]
    assert "again" in action["update"]["ids"]["hint"]["text"]
    _, action, engine = walk(keys + [("discard",)], s=session())
    assert engine.calls == [("pill",), ("discard",)] and "finish" in action


def test_the_score_keys_set_the_score():
    s = session(score_due=at(10, 53))
    keys = [("score", "9"), ("up",), ("up",), ("confirm",)]
    _, action, engine = walk(keys, s=s)
    assert engine.calls == [("score", 10)] and "finish" in action
    _, _, engine = walk([("score", "0"), ("down",), ("confirm",)], s=s)
    assert engine.calls == [("score", 9)]


def test_a_resync_asks_first():
    draft, _, engine = walk([("resync",)])
    assert draft["screen"] == "resync" and engine.calls == []
    _, action = panel.handle("confirm", [], draft, None, ctx(), engine)
    assert engine.calls == [("start_resync",)] and "finish" in action


def test_the_off_key_hides_the_red_card_and_closes_or_shows_it_again():
    _, action, engine = walk([("off",)])
    assert engine.calls == [("off_today",)] and "finish" in action
    # The red card is off already. The key shows it again, and the panel
    # stays open for a start.
    c = ctx(off_today=True)
    assert "show the red card" in panel.show(panel.new_draft(), None, c)[
        "update"]["ids"]["hint"]["text"]
    engine = Engine()
    engine.off = True
    draft, action, _ = walk([("off",)], c=c, engine=engine)
    assert draft["screen"] == "topic" and "finish" not in action
    assert "hide the red card" in action["update"]["ids"]["hint"]["text"]


def test_the_window_file_agrees_with_the_panel():
    # ui.json has the fixed parts of the window. panel.py fills them by id.
    here = Path(__file__).resolve()
    package = next(p for p in (
        here.parents[2] / "dot_local/share/punch/punch.alfredui",
        Path.home() / ".local/share/punch/punch.alfredui") if p.exists())
    root = json.loads((package / "ui.json").read_text())["window"]["root"]
    assert {find(root, i)["type"] for i in ("screen", "trail", "hint")} == {
        "view", "label"}
    assert find(root, "screen")["constraints"]["size"]["height"] == panel.HEIGHT
    assert {e["action"]["src"] for e in root["events"]} == {panel.SCRIPT}

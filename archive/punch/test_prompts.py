from datetime import date, datetime

from punch import (parse_distraction, parse_score,
                   parse_pick, advance, step_label,
                   AWAY_DISTRACTION, BACK, STEPS)

OPTIONS = ["Kubernetes", "Terraform", "Go"]


def test_the_picked_item_is_read_by_its_index():
    assert parse_pick("0\n", OPTIONS) == "Kubernetes"
    assert parse_pick("2\n", OPTIONS) == "Go"

def test_a_cancelled_pick_gives_nothing():
    assert parse_pick("skip\n", OPTIONS) is None

def test_a_pick_that_timed_out_gives_nothing():
    # Nobody is at the desk, so no session must start.
    assert parse_pick("timeout\n", OPTIONS) is None

def test_an_index_past_the_list_gives_nothing():
    assert parse_pick("9\n", OPTIONS) is None

def test_a_negative_index_gives_nothing():
    assert parse_pick("-1\n", OPTIONS) is None

def test_an_empty_pick_gives_nothing():
    assert parse_pick("", OPTIONS) is None

def test_the_p_key_asks_for_the_step_before():
    assert parse_pick("back\n", OPTIONS) is BACK


def test_a_step_forward_takes_the_next_number():
    assert advance(1, "Kubernetes") == 2
    assert advance(2, "50") == 3

def test_a_step_back_takes_the_number_before():
    assert advance(3, BACK) == 2
    assert advance(2, BACK) == 1

def test_the_first_step_has_no_step_before_it():
    assert advance(1, BACK) == 1


def test_the_label_names_the_step():
    assert step_label(1, []) == f"Step 1 of {STEPS}"

def test_the_label_shows_what_the_user_picked():
    assert step_label(3, ["Kubernetes", "50 min"]) == (
        f"Step 3 of {STEPS} · Kubernetes · 50 min")

def test_the_label_leaves_out_an_empty_answer():
    assert step_label(2, ["Kubernetes", ""]) == f"Step 2 of {STEPS} · Kubernetes"


def test_the_hud_score_is_read():
    assert parse_score("5\n") == 5

def test_the_hud_key_zero_means_ten():
    # The HUD maps the 0 key to ten, so it prints 10 and not 0.
    assert parse_score("10\n") == 10

def test_a_hud_that_timed_out_takes_the_default_score():
    assert parse_score("timeout\n") == AWAY_DISTRACTION

def test_a_skipped_hud_gives_no_score():
    assert parse_score("skip\n") is None

def test_an_empty_hud_answer_gives_no_score():
    assert parse_score("") is None

def test_a_hud_score_out_of_range_gives_no_score():
    assert parse_score("11\n") is None


def test_a_score_is_read_from_the_dialog():
    assert parse_distraction("button returned:OK, text returned:4") == 4

def test_a_score_is_read_when_the_dialog_reports_no_timeout():
    out = "button returned:OK, text returned:4, gave up:false"
    assert parse_distraction(out) == 4

def test_a_dialog_that_timed_out_takes_the_default_score():
    out = "button returned:, text returned:, gave up:true"
    assert parse_distraction(out) == AWAY_DISTRACTION

def test_an_empty_answer_gives_no_score():
    assert parse_distraction("button returned:OK, text returned:") is None

def test_a_score_out_of_range_gives_no_score():
    assert parse_distraction("button returned:OK, text returned:11") is None

def test_a_word_gives_no_score():
    assert parse_distraction("button returned:OK, text returned:lots") is None


def test_day_notes_gives_the_sessions_of_the_day_in_start_order(tmp_path, monkeypatch):
    import punch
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
    import punch
    from sessions import append, build_row
    monkeypatch.setattr(punch.sessions, "FILE", tmp_path / "sessions.csv")
    append(build_row("Go", datetime(2026, 8, 7, 14, 30), datetime(2026, 8, 7, 15, 0),
                     "completed", 3))
    append(build_row("Kubernetes", datetime(2026, 8, 7, 9, 0), datetime(2026, 8, 7, 10, 0),
                     "completed", 3, source="retro"))
    assert punch.last_topic() == "Go"


if __name__ == "__main__":
    import traceback
    tests = [
        test_the_picked_item_is_read_by_its_index,
        test_a_cancelled_pick_gives_nothing,
        test_a_pick_that_timed_out_gives_nothing,
        test_an_index_past_the_list_gives_nothing,
        test_a_negative_index_gives_nothing,
        test_an_empty_pick_gives_nothing,
        test_the_p_key_asks_for_the_step_before,
        test_a_step_forward_takes_the_next_number,
        test_a_step_back_takes_the_number_before,
        test_the_first_step_has_no_step_before_it,
        test_the_label_names_the_step,
        test_the_label_shows_what_the_user_picked,
        test_the_label_leaves_out_an_empty_answer,
        test_the_hud_score_is_read,
        test_the_hud_key_zero_means_ten,
        test_a_hud_that_timed_out_takes_the_default_score,
        test_a_skipped_hud_gives_no_score,
        test_an_empty_hud_answer_gives_no_score,
        test_a_hud_score_out_of_range_gives_no_score,
        test_a_score_is_read_from_the_dialog,
        test_a_score_is_read_when_the_dialog_reports_no_timeout,
        test_a_dialog_that_timed_out_takes_the_default_score,
        test_an_empty_answer_gives_no_score,
        test_a_score_out_of_range_gives_no_score,
        test_a_word_gives_no_score,
    ]
    passed = 0
    failed = 0
    for test in tests:
        try:
            test()
            print(f"✓ {test.__name__}")
            passed += 1
        except Exception as e:
            print(f"✗ {test.__name__}: {e}")
            traceback.print_exc()
            failed += 1
    print(f"\n{passed} passed, {failed} failed")
    exit(0 if failed == 0 else 1)


# --- the resync key of step 1 ---

def _topic_flow(monkeypatch, picks, started=True):
    """Drive ask_topic with canned picks. Return the answer and the starts."""
    import punch
    picks, starts = list(picks), []
    monkeypatch.setattr(punch, "read_topics", lambda: list(OPTIONS))
    monkeypatch.setattr(punch, "last_topic", lambda: None)
    monkeypatch.setattr(punch, "choose", lambda *a, **k: picks.pop(0))
    monkeypatch.setattr(punch, "start_resync",
                        lambda: (starts.append(True), started)[1])
    return punch.ask_topic(), starts


def test_the_resync_token_reads_as_the_resync_answer():
    from punch import RESYNC
    assert parse_pick("resync\n", OPTIONS) is RESYNC


def test_the_resync_row_is_gone_from_the_list(monkeypatch):
    import punch
    seen = []
    monkeypatch.setattr(punch, "read_topics", lambda: list(OPTIONS))
    monkeypatch.setattr(punch, "last_topic", lambda: None)

    def spy(prompt, options, *a, **k):
        seen.append(list(options))
        return options[0]

    monkeypatch.setattr(punch, "choose", spy)
    punch.ask_topic()
    assert seen[0] == OPTIONS + [punch.OTHER]


def test_the_resync_key_ends_the_flow_when_it_starts(monkeypatch):
    from punch import RESYNC
    answer, starts = _topic_flow(monkeypatch, [RESYNC], started=True)
    assert starts == [True]
    assert answer is None


def test_a_refused_resync_brings_back_the_list_of_topics(monkeypatch):
    # A resync that the user refuses must not end the punch.
    from punch import RESYNC
    answer, starts = _topic_flow(monkeypatch, [RESYNC, "Go"], started=False)
    assert starts == [True]
    assert answer == "Go"


def test_a_topic_never_starts_a_resync(monkeypatch):
    answer, starts = _topic_flow(monkeypatch, ["Terraform"])
    assert starts == []
    assert answer == "Terraform"


def test_a_resync_that_cannot_start_does_not_end_the_flow(monkeypatch):
    import punch
    monkeypatch.setattr(punch, "choose", lambda *a, **k: "yes")
    monkeypatch.setattr(punch, "notify", lambda text: None)

    def boom(*a, **k):
        raise OSError("no interpreter")

    monkeypatch.setattr(punch.subprocess, "Popen", boom)
    assert punch.start_resync() is False


def _moodist_flow(monkeypatch, choice, fail=False):
    import punch
    opened = []
    monkeypatch.setattr(punch, "choose", lambda *a, **k: choice)

    def fake_run(args, **k):
        if fail:
            raise OSError("no open")
        opened.append(args)

    monkeypatch.setattr(punch.subprocess, "run", fake_run)
    punch.offer_moodist()
    return opened


def test_the_return_key_opens_moodist(monkeypatch):
    import punch
    assert _moodist_flow(monkeypatch, punch.MOODIST_OPEN) == [
        ["open", punch.MOODIST_URL]]

def test_a_skipped_prompt_does_not_open_moodist(monkeypatch):
    assert _moodist_flow(monkeypatch, "Skip") == []

def test_a_closed_prompt_does_not_open_moodist(monkeypatch):
    # Escape and a timeout give no choice.
    assert _moodist_flow(monkeypatch, None) == []

def test_a_failed_open_does_not_stop_the_session(monkeypatch):
    import punch
    assert _moodist_flow(monkeypatch, punch.MOODIST_OPEN, fail=True) == []

def test_the_moodist_prompt_comes_before_the_start(monkeypatch):
    # The session runs from the start. A prompt after it takes time from
    # the timebox.
    import punch
    from datetime import datetime
    calls = []
    answers = iter(["Go", "25", datetime.now()])
    monkeypatch.setattr(punch, "open_state", lambda: None)
    monkeypatch.setattr(punch, "ask_topic", lambda *a: next(answers))
    monkeypatch.setattr(punch, "ask_focus", lambda *a: "")
    monkeypatch.setattr(punch, "ask_minutes", lambda *a: next(answers))
    monkeypatch.setattr(punch, "ask_start", lambda *a: next(answers))
    monkeypatch.setattr(punch, "offer_moodist", lambda: calls.append("moodist"))
    monkeypatch.setattr(punch, "start_live", lambda *a: calls.append("start"))
    punch.start_interactive()
    assert calls == ["moodist", "start"]


def test_the_focus_reaches_the_live_start(monkeypatch):
    import punch
    from datetime import datetime
    seen = []
    answers = iter(["Go", "Fix the parser", "25", datetime.now()])
    monkeypatch.setattr(punch, "open_state", lambda: None)
    monkeypatch.setattr(punch, "ask_topic", lambda *a: next(answers))
    monkeypatch.setattr(punch, "ask_focus", lambda *a: next(answers))
    monkeypatch.setattr(punch, "ask_minutes", lambda *a: next(answers))
    monkeypatch.setattr(punch, "ask_start", lambda *a: next(answers))
    monkeypatch.setattr(punch, "offer_moodist", lambda: None)
    monkeypatch.setattr(punch, "start_live",
                        lambda topic, m, start_at, focus: seen.append(focus))
    punch.start_interactive()
    assert seen == ["Fix the parser"]


def test_the_focus_step_has_its_own_number():
    assert step_label(2, ["Go"]) == f"Step 2 of {STEPS} · Go"


def test_the_pill_toggle_is_the_option_for_the_open_session(monkeypatch, tmp_path):
    import punch
    shown = []

    def fake_choose(prompt, options, *a, **k):
        shown.append(options)
        return punch.PILL_HIDE

    monkeypatch.setattr(punch, "PILL_FLAG", tmp_path / "punch-pill.hidden")
    monkeypatch.setattr(punch, "choose", fake_choose)
    s = {"topic": "Go", "start": "2026-08-07T14:30:00", "minutes": 25}
    assert punch.ask_open_session(s) == "pill"
    assert shown[0][-1] == punch.PILL_HIDE


def test_the_pill_toggle_keeps_the_session_open(monkeypatch):
    import punch
    toggled = []
    monkeypatch.setattr(punch, "open_state",
                        lambda: {"topic": "Go", "start": "2026-08-07T14:30:00",
                                 "minutes": 25})
    monkeypatch.setattr(punch, "ask_open_session", lambda s: "pill")
    monkeypatch.setattr(punch, "toggle_pill", lambda: toggled.append(True))
    assert punch.reset() == "keep"
    assert toggled == [True]


# --- the start and the close go through the lifecycle ---

def test_a_live_start_shows_the_pill_and_opens_the_session(monkeypatch, tmp_path):
    import punch
    from datetime import datetime
    opened, pill_started = [], []
    monkeypatch.setattr(punch, "PILL_FLAG", tmp_path / "punch-pill.hidden")
    monkeypatch.setattr(
        punch.lifecycle, "open_session",
        lambda topic, minutes, start_at, focus="": opened.append(
            (topic, minutes, focus)))
    monkeypatch.setattr(punch, "start_pill", lambda: pill_started.append(True))
    punch.start_live("Work", 50, datetime.now(), "fix login")
    assert opened == [("Work", 50, "fix login")] and pill_started == [True]


def test_a_start_on_an_open_session_tells_the_user(monkeypatch, tmp_path):
    import punch
    import pytest
    from datetime import datetime

    def refuse(*a, **k):
        raise punch.lifecycle.SessionOpen("A session is already open.")

    monkeypatch.setattr(punch, "PILL_FLAG", tmp_path / "punch-pill.hidden")
    monkeypatch.setattr(punch.lifecycle, "open_session", refuse)
    monkeypatch.setattr(punch, "start_pill", lambda: None)
    with pytest.raises(SystemExit, match="already open"):
        punch.start_live("Work", 50, datetime.now())


def test_a_skipped_score_prompt_leaves_the_score_due(monkeypatch):
    import punch
    scored = []
    monkeypatch.setattr(punch, "open_state", lambda: {"topic": "Go"})
    monkeypatch.setattr(punch, "ask_distraction", lambda topic: None)
    monkeypatch.setattr(punch.lifecycle, "score", scored.append)
    punch.score_prompt()
    assert scored == []


def test_the_reset_prompt_ends_the_session_through_the_lifecycle(monkeypatch):
    import punch
    ended = []
    monkeypatch.setattr(punch, "open_state",
                        lambda: {"topic": "Go", "start": "2026-08-07T14:30:00",
                                 "minutes": 25})
    monkeypatch.setattr(punch, "ask_open_session", lambda s: "end")
    monkeypatch.setattr(punch.lifecycle, "end", lambda: ended.append(True))
    assert punch.reset() == "end" and ended == [True]



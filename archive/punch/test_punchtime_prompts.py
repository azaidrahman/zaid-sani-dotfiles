from datetime import datetime

from punchtime_prompts import round_down_quarter, to_12h


def test_a_quarter_hour_rounds_to_itself():
    assert round_down_quarter(datetime(2026, 8, 20, 9, 30)) \
        == datetime(2026, 8, 20, 9, 30)

def test_the_round_goes_down_never_up():
    assert round_down_quarter(datetime(2026, 8, 20, 9, 44, 59)) \
        == datetime(2026, 8, 20, 9, 30)

def test_the_round_clears_the_seconds():
    assert round_down_quarter(datetime(2026, 8, 20, 9, 15, 42)) \
        == datetime(2026, 8, 20, 9, 15)


def test_a_morning_time_reads_as_am():
    assert to_12h(datetime(2026, 8, 20, 9, 30)) == (9, 30, "am")

def test_an_afternoon_time_reads_as_pm():
    assert to_12h(datetime(2026, 8, 20, 14, 5)) == (2, 5, "pm")

def test_noon_is_twelve_pm():
    assert to_12h(datetime(2026, 8, 20, 12, 0)) == (12, 0, "pm")

def test_midnight_is_twelve_am():
    assert to_12h(datetime(2026, 8, 20, 0, 15)) == (12, 15, "am")

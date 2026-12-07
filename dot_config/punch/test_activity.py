import subprocess

import pytest

import activity
from activity import parse_display_awake


@pytest.mark.parametrize("text,awake", [
    ("Assertion status system-wide:\n"
     "   PreventUserIdleDisplaySleep    1\n", True),
    ("Assertion status system-wide:\n"
     "   PreventUserIdleDisplaySleep    0\n", False),
    ("   PreventUserIdleSystemSleep     1\n", False),
    ("", False),
], ids=["a held display is awake", "a free display is not awake",
        "a held system is not a held display", "no output is not awake"])
def test_parse_display_awake(text, awake):
    assert parse_display_awake(text) is awake


def test_an_ioreg_that_hangs_reads_as_no_idle_time(monkeypatch):
    def hang(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(activity.subprocess, "run", hang)
    assert activity.idle_seconds() == 0.0

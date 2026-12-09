"""Tests for the alarm. No test plays a sound."""
import subprocess
from types import SimpleNamespace

import pytest

import activity
import alarm


@pytest.fixture
def player(tmp_path, monkeypatch):
    """Replace the player with a process that makes no sound."""
    started = []

    def popen(argv, **kwargs):
        started.append(argv)
        return SimpleNamespace(pid=4242)
    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setattr(alarm, "_pause_focus_sound", lambda: started.append("pause"))
    monkeypatch.setattr(alarm, "SOUND", tmp_path / "alarm.m4a")
    return started


@pytest.mark.parametrize("mic, video", [(True, False), (False, True)])
def test_the_alarm_stays_quiet_in_a_meeting_and_in_a_video(
        monkeypatch, player, mic, video):
    monkeypatch.setattr(alarm, "mic_in_use", lambda: mic)
    monkeypatch.setattr(activity, "display_awake", lambda: video)
    assert alarm.ring() is False
    assert player == []


def test_the_alarm_pauses_the_focus_sound_and_rings_to_the_limit(
        monkeypatch, player):
    monkeypatch.setattr(alarm, "quiet", lambda: False)
    alarm.SOUND.write_text("sound")
    assert alarm.ring() is True
    assert player == ["pause", [alarm.PLAYER, "-v", alarm.VOLUME, "-t",
                                str(alarm.LIMIT), str(alarm.SOUND)]]
    assert alarm.PID.read_text() == "4242"


def test_stop_ends_only_the_player(monkeypatch):
    killed = []
    monkeypatch.setattr(alarm.os, "kill", lambda pid, sig: killed.append(pid))
    names = {"11": "/usr/bin/afplay", "22": "/usr/bin/vim"}
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: SimpleNamespace(
        stdout=names[argv[-1]] + "\n"))
    for pid in ("11", "22"):
        alarm.PID.write_text(pid)
        alarm.stop()
        assert not alarm.PID.exists()
    assert killed == [11]

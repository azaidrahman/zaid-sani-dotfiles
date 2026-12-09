"""The alarm of punch: a sound that rings when a timebox ends.

The alarm rings until the user gives the score or presses a key on the
score screen. It never rings longer than the wait for the score. The alarm
does not ring while a video plays or while a microphone is in use, because
the user is then in a film or in a meeting. The toast still shows.

To remove the alarm, delete this file and its test, and remove each line
that has the word "alarm" in mac_channel.py, lifecycle.py, punch.py, and
conftest.py. Delete also the sound file.
"""
import ctypes
import logging
import os
import signal
import subprocess
from pathlib import Path

import activity
import outcome

log = logging.getLogger("punch")

# The sound of the alarm. The "alarm-fetch" command makes this file. The
# file is not in the repository.
SOUND = Path.home() / ".local/share/punch/alarm.m4a"
# The video that gives the sound.
VIDEO = "https://www.youtube.com/watch?v=1E4MECiNSfE"
# With no sound file, the alarm is this sound of the system, one time.
SPARE = Path("/System/Library/Sounds/Glass.aiff")
# The alarm stops after this many seconds. The session takes its default
# score at the same time.
LIMIT = outcome.SCORE_WAIT
# The process ID of the player while the alarm rings.
PID = Path.home() / ".local/state/punch-alarm.pid"
PLAYER = "/usr/bin/afplay"
# The volume of the player, where 1 is the full level of the file. The file
# is much louder than a sound of the system. At 0.2, its peaks are as loud
# as the peaks of the Glass sound. Do not use a value above 1.
VOLUME = "0.2"
FOCUS = Path.home() / ".local/bin/ytm-focus"
TOOLS = "/opt/homebrew/bin"


def _code(text: str) -> int:
    """Return the number of a four-letter code of Core Audio."""
    return int.from_bytes(text.encode(), "big")


class _Address(ctypes.Structure):
    _fields_ = [("selector", ctypes.c_uint32), ("scope", ctypes.c_uint32),
                ("element", ctypes.c_uint32)]


def mic_in_use() -> bool:
    """Return True if a program records from an input device.

    Core Audio tells for each device whether a program uses it. Only a
    device that has an input counts, so music on the speakers is not a
    microphone in use. A failure gives False, and then the alarm rings.
    """
    try:
        audio = ctypes.CDLL(
            "/System/Library/Frameworks/CoreAudio.framework/CoreAudio")

        def size(obj, selector, scope):
            n = ctypes.c_uint32(0)
            address = _Address(_code(selector), _code(scope), 0)
            status = audio.AudioObjectGetPropertyDataSize(
                ctypes.c_uint32(obj), ctypes.byref(address), 0, None,
                ctypes.byref(n))
            return n.value if status == 0 else 0

        def read(obj, selector, scope, count):
            data = (ctypes.c_uint32 * count)()
            n = ctypes.c_uint32(ctypes.sizeof(data))
            address = _Address(_code(selector), _code(scope), 0)
            status = audio.AudioObjectGetPropertyData(
                ctypes.c_uint32(obj), ctypes.byref(address), 0, None,
                ctypes.byref(n), data)
            return list(data) if status == 0 else []

        # Object 1 is the audio system. "dev#" lists its devices.
        count = size(1, "dev#", "glob") // 4
        for device in read(1, "dev#", "glob", count):
            has_input = size(device, "stm#", "inpt") > 0
            # "gone" is the flag "a program uses this device".
            if has_input and read(device, "gone", "glob", 1) == [1]:
                return True
    except Exception as e:
        log.warning("the microphone did not read: %s", e)
    return False


def quiet() -> bool:
    """Return True if the alarm must not ring."""
    return mic_in_use() or activity.display_awake()


def _pause_focus_sound() -> None:
    """Pause the focus sound, so that the user hears the alarm."""
    try:
        out = subprocess.run([str(FOCUS), "state"], capture_output=True,
                             text=True, timeout=5).stdout
        if '"title"' in out and '"paused": false' in out:
            subprocess.run([str(FOCUS), "toggle"], timeout=5,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        log.warning("the focus sound did not pause: %s", e)


def ring() -> bool:
    """Start the alarm. Return False if the alarm stays quiet."""
    if quiet():
        log.info("the alarm stays quiet: a video plays or a microphone is in use")
        return False
    stop()
    _pause_focus_sound()
    sound = SOUND if SOUND.exists() else SPARE
    try:
        # The player stops by itself at the limit. Thus the alarm ends
        # also when no keeper runs.
        p = subprocess.Popen([PLAYER, "-v", VOLUME, "-t", str(LIMIT), str(sound)],
                             stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        PID.parent.mkdir(parents=True, exist_ok=True)
        PID.write_text(str(p.pid))
    except Exception as e:
        log.warning("the alarm did not start: %s", e)
        return False
    return True


def stop() -> None:
    """Stop the alarm. With no alarm, do nothing. Never raise."""
    try:
        pid = int(PID.read_text())
    except (OSError, ValueError):
        return
    try:
        # An old file can hold the ID of a different program.
        name = subprocess.run(["ps", "-o", "comm=", "-p", str(pid)],
                              capture_output=True, text=True, timeout=5).stdout
        if name.strip().endswith(Path(PLAYER).name):
            os.kill(pid, signal.SIGTERM)
    except Exception as e:
        log.warning("the alarm did not stop: %s", e)
    PID.unlink(missing_ok=True)


def fetch() -> None:
    """Get the sound of the alarm from the video. Keep only the limit."""
    SOUND.parent.mkdir(parents=True, exist_ok=True)
    full = SOUND.with_name("alarm-full.m4a")
    subprocess.run([f"{TOOLS}/yt-dlp", "--no-warnings", "--no-playlist",
                    "-f", "bestaudio[ext=m4a]/bestaudio", "-x",
                    "--audio-format", "m4a", "-o", str(full), VIDEO],
                   check=True)
    subprocess.run([f"{TOOLS}/ffmpeg", "-loglevel", "error", "-y", "-i",
                    str(full), "-t", str(LIMIT), "-c", "copy", str(SOUND)],
                   check=True)
    full.unlink()
    print(SOUND)

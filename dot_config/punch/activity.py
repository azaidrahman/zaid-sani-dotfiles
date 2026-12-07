"""Read from the Mac whether the user is at work on it."""
import subprocess


def idle_seconds() -> float:
    """Return the seconds since the last key press or mouse move.

    A failure gives 0, so a Mac that does not answer never pauses a
    session.
    """
    try:
        out = subprocess.run(["ioreg", "-c", "IOHIDSystem"],
                             capture_output=True, text=True, timeout=5).stdout
        for line in out.splitlines():
            if "HIDIdleTime" in line:
                return int(line.split("=")[-1].strip()) / 1_000_000_000
    except Exception:
        pass
    return 0.0


def parse_display_awake(text: str) -> bool:
    """Return True if the pmset output shows that a program holds the display awake.

    A video player and a call application hold the display awake. The
    summary of pmset shows the count of these programs.
    """
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == "PreventUserIdleDisplaySleep":
            return parts[1].isdigit() and int(parts[1]) > 0
    return False


def display_awake() -> bool:
    """Return True if a program holds the display awake. A failure gives False."""
    try:
        r = subprocess.run(["pmset", "-g", "assertions"],
                           capture_output=True, text=True, timeout=5)
    except Exception:
        return False
    return parse_display_awake(r.stdout)

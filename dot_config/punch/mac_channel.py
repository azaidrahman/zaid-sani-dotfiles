# /// script
# requires-python = "==3.13.*"
# dependencies = []
# ///
"""The channel for the Mac: a toast for each event, and a sound at the end
of the timebox."""
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

# The HUD binary shows the toast.
HUD = Path.home() / ".config/karabiner/scripts/timer-hud"
SOUND = "/System/Library/Sounds/Glass.aiff"


def toast(text: str) -> None:
    """Show a small overlay through the karabiner HUD binary.

    Notification Center drops both the osascript and the Keyboard
    Maestro notifications on this machine, so the HUD shows a toast
    instead. Failures never block the session.
    """
    try:
        subprocess.Popen([str(HUD), "toast", text],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


def text_for(p: dict):
    """Return the toast text of one event, or None for an unknown event."""
    s = p["session"]
    topic = s["topic"]
    end = ""
    if s.get("planned_end"):
        end = f"{datetime.fromisoformat(s['planned_end']):%H:%M}"
    return {
        "started": f"{topic} — running, ends {end}",
        "paused": f"{topic} — paused",
        "resumed": f"{topic} — on again, ends {end}",
        "timebox_ended": f"{topic} — timebox ended",
        "completed": f"{topic} completed — {p.get('hours')} h logged",
        "cancelled": f"{topic} cancelled — {p.get('hours')} h logged",
        "discarded": f"{topic} discarded — nothing logged",
    }.get(p["event"])


def main() -> None:
    p = json.loads(sys.stdin.read())
    text = text_for(p)
    if text is not None:
        toast(text)
    if p["event"] == "timebox_ended":
        try:
            subprocess.Popen(["afplay", SOUND], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        except Exception:
            pass


if __name__ == "__main__":
    main()

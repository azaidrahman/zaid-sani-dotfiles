# /// script
# requires-python = "==3.13.*"
# dependencies = []
# ///
"""Send an event to each channel when a session changes.

A channel is an executable file in the channels directory. It gets one
JSON object on standard input. The engine does not wait for a channel:
emit starts one runner process and returns. The runner gives each channel
a time limit.
"""
import json
import logging
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

log = logging.getLogger("punch")

CHANNELS = Path.home() / ".config/punch/channels"
LOG_PATH = Path.home() / ".local/state/punch.log"
# The seconds that one channel can run.
CHANNEL_LIMIT = 20
NAMES = ("started", "paused", "resumed", "timebox_ended",
         "completed", "cancelled", "discarded")
# The fields of the session that a channel gets.
SESSION_FIELDS = ("topic", "focus", "start", "planned_end", "minutes", "source")


def payload(name: str, s: dict, now: datetime, hours=None) -> dict:
    """Return the object that each channel gets for one event."""
    return {
        "event": name,
        "time": now.isoformat(),
        "hours": hours,
        "session": {k: s.get(k, "") for k in SESSION_FIELDS},
    }


def emit(name: str, s: dict, hours=None) -> None:
    """Send the event to the channels. Return at once, and never raise."""
    try:
        text = json.dumps(payload(name, s, datetime.now(), hours))
        p = subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "run"],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, text=True, start_new_session=True)
        p.stdin.write(text)
        p.stdin.close()
    except Exception as e:
        log.warning("the event %s did not reach the channels: %s", name, e)


def run_channels(text: str, channels: Path, limit: float) -> list[str]:
    """Run each channel with the text on standard input. Return the warnings.

    The channels run in name order. A channel that fails or passes the
    limit gives one warning, and the next channel still runs.
    """
    if not channels.is_dir():
        return []
    warnings = []
    for path in sorted(channels.iterdir()):
        if (path.name.startswith(".") or not path.is_file()
                or not os.access(path, os.X_OK)):
            continue
        try:
            r = subprocess.run([str(path)], input=text, text=True,
                               capture_output=True, timeout=limit)
            if r.returncode != 0:
                warnings.append(f"the channel {path.name} failed with status "
                                f"{r.returncode}: {r.stderr.strip()}")
        except subprocess.TimeoutExpired:
            warnings.append(f"the channel {path.name} passed the limit of "
                            f"{limit} seconds")
        except Exception as e:
            warnings.append(f"the channel {path.name} did not start: {e}")
    return warnings


if __name__ == "__main__":
    if sys.argv[1:] != ["run"]:
        sys.exit("usage: events.py run")
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=LOG_PATH, level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    for warning in run_channels(sys.stdin.read(), CHANNELS, CHANNEL_LIMIT):
        log.warning(warning)

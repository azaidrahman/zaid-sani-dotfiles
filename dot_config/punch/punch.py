# /// script
# requires-python = "==3.13.*"
# dependencies = []
# ///
"""The commands of punch.

The panel of Alfred shows each prompt. The `ui` command gives the panel its
screens and does its keys. The lifecycle module opens and closes a session,
and the keeper module keeps its time.
"""
import argparse
import fcntl
import json
import logging
import os
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import cal
import keeper
import lifecycle
import mac_channel
import panel
import sessions
import state

log = logging.getLogger("punch")

LOG_PATH = Path.home() / ".local/state/punch.log"
TOPICS = Path.home() / "vaults/Polaris/5-Workbook/Topics.md"

# The HUD binary shows the toast and the pill.
HUD = Path.home() / ".config/karabiner/scripts/timer-hud"
# The resync runs as its own process, because it takes minutes.
RESYNC_SCRIPT = Path(__file__).with_name("resync.py")

# A live session can open the Moodist ambient sound page. The page cannot
# start the sound itself, because the browser blocks audio that no click
# starts. The user presses play or shuffle on the page.
MOODIST_URL = "https://moodist.mvze.net/"

# The pill is a small floating HUD that shows the title and the time left
# of the open session. Its flag file hides it. The pill reads the flag on
# each tick, so the toggle needs no restart.
PILL_FLAG = Path.home() / ".local/state/punch-pill.hidden"

# The draft of the panel: the screen that shows, and the answers so far.
DRAFT = Path.home() / ".local/state/punch-panel.json"
DRAFT_LOCK = Path.home() / ".local/state/punch-panel.lock"
# The panel shows this when a command fails.
FAILED_HINT = "Punch failed. See ~/.local/state/punch.log."


def open_state():
    """Return the open session, or None."""
    with state.locked():
        return state.load()


# The toast of the Mac channel also shows the other messages of punch.
notify = mac_channel.toast


def _spans() -> list:
    """Return (row, start, end) for each row of the CSV with good times.

    A person can change the CSV by hand. The panel reads the CSV for each
    command, also for the end and for the score. Thus a row with a damaged
    date or time is left out, and it does not stop the panel.
    """
    spans = []
    for row in sessions.read():
        try:
            spans.append((row, *sessions.span(row)))
        except (ValueError, TypeError, KeyError):
            continue
    return spans


def day_notes(day) -> list:
    """Return (topic, start, end) for each session of the day, in start order."""
    rows = [x for x in _spans() if x[0]["date"] == f"{day:%Y-%m-%d}"]
    rows.sort(key=lambda x: x[1])
    return [(r["topic"], start, end) for r, start, end in rows]


def last_topic():
    """Return the topic of the session that starts last, or None."""
    rows = _spans()
    if not rows:
        return None
    return max(rows, key=lambda x: x[1])[0]["topic"]


def read_topics() -> list[str]:
    """Return the topics, with the frontmatter and blank lines removed."""
    lines = TOPICS.read_text().splitlines()
    out, fences = [], 0
    for line in lines:
        if line.strip() == "---" and fences < 2:
            fences += 1
            continue
        if fences < 2 or not line.strip():
            continue
        out.append(line.strip())
    return out


def add_topic(name: str) -> None:
    """Add a topic at the end of the topics file, on its own line."""
    with TOPICS.open("a") as f:
        if TOPICS.read_bytes()[-1:] not in (b"\n", b""):
            f.write("\n")
        f.write(name + "\n")


def start_live(topic: str, minutes: int, start_at: datetime,
               focus: str = "") -> bool:
    """Open a live session and show its pill.

    The start waits for nothing. The started event shows the toast. Return
    False if a session is already open.
    """
    try:
        lifecycle.open_session(topic, minutes, start_at, focus)
    except lifecycle.SessionOpen:
        return False
    # A new session always shows its pill, even when the last one was hidden.
    PILL_FLAG.unlink(missing_ok=True)
    start_pill()
    return True


def start_pill() -> None:
    """Start the pill for the open session. A pill that runs is replaced.

    The pill quits by itself when the session closes, so there is no
    stop call. A machine with no HUD binary has no pill.
    """
    if not HUD.exists():
        return
    subprocess.run(["pkill", "-f", "timer-hud pill"], capture_output=True)
    try:
        subprocess.Popen([str(HUD), "pill"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except Exception as e:
        log.warning("the pill failed to start: %s", e)


def pill_runs() -> bool:
    """Return True if the pill process runs."""
    r = subprocess.run(["pgrep", "-f", "timer-hud pill"], capture_output=True)
    return r.returncode == 0


def toggle_pill() -> bool:
    """Hide the pill, or show it. Return True if the pill is now hidden.

    A show starts the pill again if it has quit.
    """
    if PILL_FLAG.exists():
        PILL_FLAG.unlink()
        log.info("pill shown")
        if not pill_runs():
            start_pill()
        return False
    PILL_FLAG.parent.mkdir(parents=True, exist_ok=True)
    PILL_FLAG.touch()
    log.info("pill hidden")
    return True


def start_resync() -> None:
    """Start a resync as its own process.

    A resync takes minutes, so punch never waits for it. The new process
    shows a toast when it ends.
    """
    try:
        subprocess.Popen([sys.executable, str(RESYNC_SCRIPT)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        log.info("resync started")
    except Exception as e:
        log.warning("the resync failed to start: %s", e)
        notify("resync failed to start")


def open_moodist() -> None:
    """Open the Moodist page. A failure is logged, and the session starts."""
    try:
        subprocess.run(["open", MOODIST_URL], check=True)
    except Exception as e:
        log.warning("failed to open Moodist: %s", e)


class Engine:
    """The work that a key of the panel can start."""

    start_live = staticmethod(start_live)
    log_retro = staticmethod(lifecycle.log_retro)
    toggle_pill = staticmethod(toggle_pill)
    open_moodist = staticmethod(open_moodist)
    start_resync = staticmethod(start_resync)
    add_topic = staticmethod(add_topic)

    # The lifecycle functions can take a time. A key of the panel always
    # means now, so these methods give no time.
    def end(self):
        return lifecycle.end()

    def discard(self):
        return lifecycle.discard()

    def score(self, n: int):
        return lifecycle.score(n)


@contextmanager
def draft_locked():
    """Hold the lock of the draft of the panel.

    The pulse of the panel and a key can run at the same time. The lock
    keeps one of them from writing an old draft over a new one.
    """
    DRAFT_LOCK.parent.mkdir(parents=True, exist_ok=True)
    with DRAFT_LOCK.open("w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def load_draft() -> dict:
    """Return the draft of the panel. A file that does not parse gives a new one."""
    try:
        return {**panel.new_draft(), **json.loads(DRAFT.read_text())}
    except (OSError, ValueError, TypeError):
        return panel.new_draft()


def save_draft(draft: dict) -> None:
    tmp = DRAFT.with_name(DRAFT.name + ".tmp")
    tmp.write_text(json.dumps(draft))
    os.replace(tmp, DRAFT)


def panel_context(now: datetime) -> panel.Context:
    """Read the facts that the screens of the panel show."""
    try:
        topics = read_topics()
    except OSError as e:
        log.warning("the topics file did not read: %s", e)
        topics = []
    return panel.Context(now=now, topics=topics, last_topic=last_topic(),
                         day=day_notes(now.date()),
                         pill_hidden=PILL_FLAG.exists())


def ui(cmd: str, args: list) -> dict:
    """Do one command of the panel. Return the JSON action for Alfred UI.

    The commands are open, focus, pulse, and do. A do has the key and its
    values. Alfred UI runs open before the window shows, and focus when the
    window is there.
    """
    with draft_locked():
        s = open_state()
        ctx = panel_context(datetime.now())
        before = None if cmd == "open" else load_draft()
        if cmd == "open":
            draft, action = panel.open_panel(s, ctx)
        elif cmd == "pulse":
            draft, action = panel.pulse(dict(before), s, ctx)
        elif cmd == "focus":
            draft, action = panel.refocus(dict(before), s, ctx)
        else:
            draft, action = panel.handle(args[0], args[1:], dict(before), s,
                                         ctx, Engine())
        # The pulse runs each second. Write only a draft that changed.
        if draft != before:
            save_draft(draft)
        return action


def ui_json(argv: list) -> str:
    """Return the text that the script of the panel prints. Never raise."""
    try:
        return json.dumps(ui(argv[0], argv[1:]))
    except Exception:
        log.exception("the panel command %s failed", argv[:2])
        return json.dumps({"update": {"ids": {"hint": {"text": FAILED_HINT}}}})


if __name__ == "__main__":
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=LOG_PATH, level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")

    # The values of a panel key are free text. They can start with a dash,
    # so argparse does not read them.
    if sys.argv[1:2] == ["ui"] and len(sys.argv) > 2:
        print(ui_json(sys.argv[2:]))
        sys.exit(0)

    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start")
    s.add_argument("--topic", required=True)
    s.add_argument("--minutes", type=int, required=True)
    sub.add_parser("keep")
    sub.add_parser("end")
    sub.add_parser("discard")
    s = sub.add_parser("score")
    s.add_argument("n", type=int, choices=range(1, 11))
    s = sub.add_parser("cal-create")
    s.add_argument("--topic", required=True)
    s.add_argument("--start", required=True, type=datetime.fromisoformat)
    s.add_argument("--end", required=True, type=datetime.fromisoformat)
    s = sub.add_parser("cal-close")
    s.add_argument("--start", required=True, type=datetime.fromisoformat)
    s.add_argument("--end", required=True, type=datetime.fromisoformat)
    s.add_argument("--suffix", default="")
    a = p.parse_args()
    if a.cmd == "start":
        if not start_live(a.topic, a.minutes, datetime.now()):
            raise SystemExit("A session is already open. "
                             "Run 'punch end' or 'punch discard' first.")
    elif a.cmd == "keep":
        keeper.run()
    elif a.cmd == "end":
        lifecycle.end()
    elif a.cmd == "discard":
        lifecycle.discard()
    elif a.cmd == "score":
        lifecycle.score(a.n)
    elif a.cmd == "cal-create":
        cal.run_create(a.topic, a.start, a.end)
    elif a.cmd == "cal-close":
        cal.run_close(a.start, a.end, a.suffix)

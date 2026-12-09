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

import alarm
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

# The resync runs as its own process, because it takes minutes.
RESYNC_SCRIPT = Path(__file__).with_name("resync.py")

# A live session can start a focus sound. This command lists the sounds and
# plays one of them. The sound plays apart from YouTube Music.
SOUND_COMMAND = Path.home() / ".local/bin/ytm-focus"

# The card program (corner-card) shows the open session: in the punch
# section of the card, or in the notch pill when one monitor is connected.
# This flag file hides the session there. The card reads the flag one time
# each second, so the toggle needs no restart. The file keeps the name that
# it had when only the pill read it.
SECTION_FLAG = Path.home() / ".local/state/punch-pill.hidden"

# The card shows a red outline in work hours when no session is open. This
# file holds one date. On that date the card shows no red outline.
OFF_DAY = Path.home() / ".local/state/punch-off-day"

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
    """Open a live session and show it on the card.

    The start waits for nothing. The started event shows the toast. Return
    False if a session is already open.
    """
    try:
        lifecycle.open_session(topic, minutes, start_at, focus)
    except lifecycle.SessionOpen:
        return False
    # A new session always shows, also when the user hid the last one.
    SECTION_FLAG.unlink(missing_ok=True)
    return True


def toggle_section() -> bool:
    """Hide the session on the card, or show it. Return True if it is hidden."""
    if SECTION_FLAG.exists():
        SECTION_FLAG.unlink()
        log.info("punch section shown")
        return False
    SECTION_FLAG.parent.mkdir(parents=True, exist_ok=True)
    SECTION_FLAG.touch()
    log.info("punch section hidden")
    return True


def off_today(now: datetime) -> None:
    """Keep the red outline of the card off until the next day."""
    OFF_DAY.parent.mkdir(parents=True, exist_ok=True)
    OFF_DAY.write_text(f"{now:%Y-%m-%d}\n")
    log.info("the red outline is off for today")


def is_off_today(now: datetime) -> bool:
    """Return True if the red outline of the card is off for this day."""
    try:
        return OFF_DAY.read_text().strip() == f"{now:%Y-%m-%d}"
    except OSError:
        return False


def toggle_off_today(now: datetime) -> bool:
    """Turn the red outline off for today, or on again. Return True if off."""
    if is_off_today(now):
        OFF_DAY.unlink(missing_ok=True)
        log.info("the red outline is on again")
        return False
    off_today(now)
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


def read_sounds() -> list:
    """Return the focus sounds: (key, mood, title) for each one.

    A failure is logged and gives no sounds. Then the panel offers no sound.
    """
    try:
        out = subprocess.run([SOUND_COMMAND, "list", "--tsv"], check=True,
                             capture_output=True, text=True, timeout=5).stdout
    except Exception as e:
        log.warning("the list of the focus sounds did not read: %s", e)
        return []
    rows = [line.split("\t") for line in out.splitlines()]
    return [tuple(row) for row in rows if len(row) == 3]


def play_sound(word: str) -> None:
    """Play a focus sound: a key or a mood. A failure is logged."""
    try:
        subprocess.run([SOUND_COMMAND, "play", word], check=True,
                       capture_output=True, timeout=10)
    except Exception as e:
        log.warning("the focus sound %s failed to start: %s", word, e)


class Engine:
    """The work that a key of the panel can start."""

    start_live = staticmethod(start_live)
    log_retro = staticmethod(lifecycle.log_retro)
    toggle_section = staticmethod(toggle_section)
    toggle_off_today = staticmethod(toggle_off_today)
    play_sound = staticmethod(play_sound)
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

    def pause(self):
        return lifecycle.pause()

    def resume(self):
        return lifecycle.resume()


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


def panel_context(now: datetime, sounds: bool = False) -> panel.Context:
    """Read the facts that the screens of the panel show.

    The list of the sounds comes from a command, so it is read only when
    the caller asks for it.
    """
    try:
        topics = read_topics()
    except OSError as e:
        log.warning("the topics file did not read: %s", e)
        topics = []
    return panel.Context(now=now, topics=topics, last_topic=last_topic(),
                         day=day_notes(now.date()),
                         section_hidden=SECTION_FLAG.exists(),
                         off_today=is_off_today(now),
                         sounds=read_sounds() if sounds else [])


def ui(cmd: str, args: list) -> dict:
    """Do one command of the panel. Return the JSON action for Alfred UI.

    The commands are open, focus, pulse, and do. A do has the key and its
    values. Alfred UI runs open before the window shows, and focus when the
    window is there.
    """
    with draft_locked():
        s = open_state()
        # Only a key can show the sound screen. The open and the pulse,
        # which runs each second, do not start the command of the sounds.
        ctx = panel_context(datetime.now(),
                            sounds=cmd not in ("open", "pulse"))
        before = None if cmd == "open" else load_draft()
        if cmd == "open":
            draft, action = panel.open_panel(s, ctx)
        elif cmd == "pulse":
            draft, action = panel.pulse(dict(before), s, ctx)
        elif cmd == "focus":
            draft, action = panel.refocus(dict(before), s, ctx)
        else:
            # A key on the score screen shows that the user saw the end of
            # the timebox, so the alarm stops.
            if s and s.get("score_due"):
                alarm.stop()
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


def command(argv: list) -> None:
    """Run one command of punch. The corner card and launchd run these."""
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start")
    s.add_argument("--topic", required=True)
    s.add_argument("--minutes", type=int, required=True)
    sub.add_parser("keep")
    sub.add_parser("end")
    sub.add_parser("discard")
    sub.add_parser("pause")
    sub.add_parser("resume")
    sub.add_parser("off-today")
    sub.add_parser("alarm-fetch")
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
    a = p.parse_args(argv)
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
    elif a.cmd == "pause":
        lifecycle.pause()
    elif a.cmd == "resume":
        lifecycle.resume()
    elif a.cmd == "off-today":
        off_today(datetime.now())
    elif a.cmd == "alarm-fetch":
        alarm.fetch()
    elif a.cmd == "score":
        lifecycle.score(a.n)
    elif a.cmd == "cal-create":
        cal.run_create(a.topic, a.start, a.end)
    elif a.cmd == "cal-close":
        cal.run_close(a.start, a.end, a.suffix)


if __name__ == "__main__":
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=LOG_PATH, level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")

    # The values of a panel key are free text. They can start with a dash,
    # so argparse does not read them.
    if sys.argv[1:2] == ["ui"] and len(sys.argv) > 2:
        print(ui_json(sys.argv[2:]))
        sys.exit(0)
    command(sys.argv[1:])

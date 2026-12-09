"""Build the screens of the punch panel, and handle its keys.

The panel is an Alfred UI window. This module makes the JSON that Alfred UI
shows, and it decides what each key does. It reads no file and starts no
process: the caller gives the open session, the draft of the panel, a
context, and an engine that does the work.

Each screen is one view with the id `screen`. A script puts a new view in
its place. The shortcuts are on the view of the screen, so a letter key
never takes a letter from a text field of another screen.
"""
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import punchtime

# Each screen has this height. If not, the header moves when the screen
# changes, because the window keeps its height.
HEIGHT = 270
# The count of the start screens.
STEPS = 5
PRESETS = ["25", "50", "60", "90"]
# The longest timebox that the panel accepts, in minutes.
MAX_MINUTES = 600
# The script of the package. Alfred UI runs it for each key.
SCRIPT = "scripts/punch-ui"
# The screens of a start. They show when no session is open.
START = ("topic", "focus", "timebox", "start", "summary", "sound",
         "retro_score", "resync")

SCORE_HELP = ("How distracted were you? 1 is no interruptions. "
              "10 is never more than 15 clear minutes.")
# One press of the return key can arrive two times. The score screen of a
# retro session does not take the return key in its first half second, so
# that the second arrival does not log a score that the user did not see.
CONFIRM_AFTER = 0.5

# A screen that the script puts in place before the window shows does not
# get the keyboard focus. The panel shows the screen one more time when the
# window is there. If Alfred does not tell when that is, the first pulse
# after this many seconds does it.
REFOCUS_AFTER = 0.4

DISCARD_HINT = "Press D again to discard the session. A discard writes no row."


@dataclass
class Context:
    """The facts that a screen shows and that the panel does not own."""
    now: datetime
    topics: list
    last_topic: str | None = None
    # The sessions of today: (topic, start, end) for each one.
    day: list = field(default_factory=list)
    section_hidden: bool = False
    # The red card of "no punch running" is off until the next day.
    off_today: bool = False
    # The focus sounds: (key, mood, title) for each one.
    sounds: list = field(default_factory=list)

    @property
    def last_end(self):
        """Return the end of the last session of today, or None."""
        ends = [end for _, _, end in self.day if end <= self.now]
        return max(ends, default=None)


def new_draft() -> dict:
    """Return the draft of a panel that just opened."""
    return {"screen": "topic", "topic": None, "new_topic": False,
            "focus": "", "minutes": None, "start": None,
            # The focus sound of the session: a key or a mood, and the text
            # that names it. None is no sound.
            "sound": None, "sound_text": "",
            "score": 5, "discard_armed": False,
            # The time of the open, until the panel has the focus.
            "fresh": None,
            # The time at which the screen of the draft came up.
            "since": None}


def screen_for(s) -> str:
    """Return the screen that fits the open session."""
    if s is None:
        return "topic"
    return "score" if s.get("score_due") else "live"


def _fits(screen: str, s) -> bool:
    want = screen_for(s)
    return screen in START if want == "topic" else screen == want


def selected(arg: str):
    """Return the uid of the selected row of a list, or None.

    Alfred UI gives one selected row as one JSON object. The function also
    reads an array of rows, and uses the first row.
    """
    try:
        rows = json.loads(arg)
        if isinstance(rows, list):
            rows = rows[0]
        return rows["uid"]
    except (ValueError, IndexError, KeyError, TypeError):
        return None


def parse_time(text: str, now: datetime):
    """Return the time that the text names, or None.

    A time of today has the form 9, 930, 9:30, 14:05, 2pm, 2:15pm, or 930pm.
    A minus sign gives a time before now: -50m, -50, -1h, or -1h30m. A
    number with no unit is in minutes. The offset must be less than one day.
    """
    m = re.fullmatch(r"-\s*(?:(\d{1,2})\s*h)?\s*(?:(\d{1,3})\s*m?)?",
                     text.strip().lower())
    if m is not None:
        ago = timedelta(hours=int(m[1] or 0), minutes=int(m[2] or 0))
        if not timedelta(0) < ago < timedelta(days=1):
            return None
        return (now - ago).replace(second=0, microsecond=0)
    m = re.fullmatch(r"(\d{1,2})[:.]?(\d{2})?\s*([ap]m)?", text.strip().lower())
    if m is None:
        return None
    hour, minute, half = int(m[1]), int(m[2] or 0), m[3]
    if half is not None:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half == "pm" else 0)
    if hour > 23 or minute > 59:
        return None
    return now.replace(hour=hour, minute=minute, second=0, microsecond=0)


GOOD, BAD = "systemGreenColor", "systemRedColor"


def start_preview(text: str, draft: dict, now: datetime) -> dict:
    """Return the text and the colour that show how the panel reads a start.

    The preview shows the start and the end of the timebox. Thus the user
    sees that the text is correct before the user goes to the next step.
    """
    if not text:
        return {"text": " ", "colour": "secondaryLabelColor"}
    start_at = parse_time(text, now)
    if start_at is None:
        return {"text": "✗ Not a time", "colour": BAD}
    if start_at > now:
        return {"text": f"✗ {start_at:%H:%M} is in the future", "colour": BAD}
    end = start_at + timedelta(minutes=draft["minutes"])
    day = "yesterday " if start_at.date() < now.date() else ""
    return {"text": f"✓ {day}{start_at:%H:%M} to {end:%H:%M}", "colour": GOOD}


# --- the parts of a screen -------------------------------------------------

def _do(*args: str) -> dict:
    return {"type": "script", "src": SCRIPT, "args": ["do", *args]}


def _key(shortcut: str, *args: str) -> dict:
    return {"shortcut": shortcut, "action": _do(*args)}


def _list_keys() -> list:
    """Return the keys that move the selection of the list.

    They call the list directly. A script between the key and the list
    makes the list slow.
    """
    return [{"shortcut": k,
             "action": {"type": "function", "src": "list", "args": fn}}
            for k, fn in (("↑", "selectprevious"), ("↓", "selectnext"),
                          ("⌃p", "selectprevious"), ("⌃n", "selectnext"))]


def _label(text: str, size: int = 13, colour: str = "labelColor",
           **more) -> dict:
    return {"type": "label", "text": text, "colour": colour,
            "font": {"size": size}, **more}


def _eyebrow(text: str, colour: str = "tertiaryLabelColor") -> dict:
    """Return a small label in capital letters that names a screen."""
    return _label(text.upper(), 11, colour,
                  font={"size": 11, "weight": "semibold"})


def _title(text: str) -> dict:
    """Return the large line of a screen."""
    return _label(text, 24, font={"size": 24, "weight": "bold"},
                  linebreak="truncatetail")


def _note(text: str, colour: str = "secondaryLabelColor", **more) -> dict:
    return _label(text, 13, colour, **more)


def _times(text: str, size: int = 20, **more) -> dict:
    """Return a label for times. Its digits have one width."""
    return _label(text, size, font={"size": size, "weight": "semibold",
                                    "monospaced": "digits"}, **more)


def _symbol(name: str, colour: str = "secondaryLabelColor",
            size: int = 18) -> dict:
    """Return a small picture from the SF Symbols set."""
    return {"type": "imageview", "image": {"type": "symbol", "src": name},
            "contenttintcolour": colour,
            "constraints": {"size": {"width": size, "height": size},
                            "position": "centre"}}


def _row(*components: dict) -> dict:
    return {"type": "view", "layout": "inline", "direction": "horizontal",
            "spacing": 8, "components": list(components)}


def _field(ident: str, placeholder: str, text: str = "",
           events: list | None = None) -> dict:
    return {"id": ident, "type": "textfield", "focus": True, "text": text,
            "placeholder": placeholder, "font": {"size": 16},
            "events": events or []}


def _list(rows: list, select, height: int, filtered: bool = False,
          empty: str = "") -> dict:
    """Return a list of (uid, text) rows with one row selected."""
    data = {"type": "basic",
            "src": [{"uid": uid, "row.text": text} for uid, text in rows]}
    if filtered:
        data["filter"] = {"type": "basic", "args": ["row.text"],
                          "match": "{value:q.text}",
                          "matchmode": "wordmatchanyorder"}
    view = {
        "id": "list", "type": "dataview", "placeholder": empty,
        "constraints": {"size": {"height": height}},
        "behaviour": {"selection": {"wrap": "vertical"}},
        "cell": {
            "height": 28,
            "root": {"id": "cell", "type": "view", "layout": "border",
                     "padding": 4,
                     "components": [{"id": "row", "type": "label",
                                     "textalign": "left",
                                     "constraints": {"region": "centre"}}]},
            # A cell that the list uses again must lose the selected look.
            "init": {"cell.background": "clearColor"},
            "selected": {"cell.background":
                         "alfredSelectedResultBackgroundColor"},
        },
        "data": data,
    }
    if select is not None:
        view["select"] = select
    return view


def _height(part: dict) -> int:
    """Return an estimate of the height of a part, in points."""
    if part["type"] == "label":
        return round(part["font"]["size"] * 1.3)
    if part["type"] == "progress":
        return part["thickness"]
    if part["type"] == "imageview":
        return part["constraints"]["size"]["height"]
    return max((_height(child) for child in part.get("components", [])),
               default=0)


def _screen(components: list, shortcuts: list, focusable: bool = False) -> dict:
    """Return a screen: a view of a fixed height with its parts at the top."""
    inner = {"type": "view", "layout": "inline", "direction": "vertical",
             "spacing": 10, "constraints": {"region": "top"},
             "components": components}
    if focusable:
        # A screen with no text field takes the focus itself, so that its
        # shortcuts work.
        inner.update(focusable=True, focus=True)
        # Such a screen only shows text. Its text is in the middle of the
        # panel, from left to right and from top to bottom.
        for part in components:
            if part["type"] == "label":
                part.setdefault("textalign", "centre")
                part.setdefault("constraints", {})["stretch"] = "horizontal"
        used = (sum(_height(part) for part in components)
                + inner["spacing"] * (len(components) - 1))
        # A little above the middle looks correct to the eye.
        gap = int((HEIGHT - used) * 0.4) - inner["spacing"]
        if gap > 0:
            components.insert(0, {"type": "view", "layout": "inline",
                                  "constraints": {"size": {"height": gap}},
                                  "components": []})
    return {"type": "view", "layout": "border",
            "constraints": {"size": {"height": HEIGHT}},
            "shortcuts": shortcuts, "components": [inner]}


def _trail(step: int, draft: dict) -> str:
    """Return the line that names the step and the answers so far."""
    answers = [
        draft["topic"], draft["focus"],
        f"{draft['minutes']} min" if draft["minutes"] else "",
        (f"{datetime.fromisoformat(draft['start']):%H:%M}"
         if draft["start"] else "now"),
    ]
    # A step shows the answers of the steps before it.
    parts = [f"Step {step} of {STEPS}", *answers[:step - 1]]
    return " · ".join(p for p in parts if p)


def _start_of(draft: dict, now: datetime) -> datetime:
    return datetime.fromisoformat(draft["start"]) if draft["start"] else now


def _worked(s: dict, until: datetime) -> timedelta:
    """Return the work time of the session up to a time, with no pauses."""
    paused = sum((datetime.fromisoformat(p["to"]) - datetime.fromisoformat(p["from"])
                  for p in s.get("pauses", [])), timedelta(0))
    return until - datetime.fromisoformat(s["start"]) - paused


def _clock(delta: timedelta) -> str:
    seconds = max(0, round(delta.total_seconds()))
    hours, rest = divmod(seconds, 3600)
    text = f"{rest // 60:02d}:{rest % 60:02d}"
    return f"{hours}:{text}" if hours else text


def _score_strip(score: int) -> list:
    """Return the ten numbers of the score, with one of them marked."""
    return [{"id": f"n{n}", "type": "label", "text": str(n),
             "textalign": "centre",
             "font": {"size": 20, "weight": "bold" if n == score else "regular"},
             "colour": "labelColor" if n == score else "tertiaryLabelColor",
             "constraints": {"size": {"width": 44}}}
            for n in range(1, 11)]


def _score_update(score: int) -> dict:
    ids = {f"n{n}": {"colour": "labelColor" if n == score
                     else "tertiaryLabelColor",
                     "font": {"size": 20,
                              "weight": "bold" if n == score else "regular"}}
           for n in range(1, 11)}
    return {"update": {"ids": ids}}


def _score_screen(title: str, detail: str, score: int, back: bool) -> dict:
    keys = [_key(str(n % 10), "score", str(n % 10)) for n in range(1, 11)]
    keys += [_key("↑", "up"), _key("↓", "down"), _key("↩", "confirm")]
    if back:
        keys.append(_key("←", "back"))
    return _screen([
        _eyebrow("The distraction score"),
        _title(title),
        _times(detail, 15, colour="secondaryLabelColor"),
        _note(SCORE_HELP),
        {"type": "view", "layout": "inline", "direction": "horizontal",
         "spacing": 6, "components": _score_strip(score)},
    ], keys, focusable=True)


# --- the screens -----------------------------------------------------------
# Each function returns the view, the trail line, and the hint line.

def _topic(draft, s, ctx):
    known = draft["topic"] if not draft["new_topic"] else None
    select = next((t for t in (known, ctx.last_topic) if t in ctx.topics),
                  ctx.topics[0] if ctx.topics else None)
    values = ("{value:q.text}", "{value:list.selected}")
    view = _screen([
        _title("What are you punching?"),
        _field("q", "Type to filter, or type a new topic",
               draft["topic"] if draft["new_topic"] else "",
               [{"triggers": "changed",
                 "action": {"type": "function", "src": "list",
                            "args": "filterdata"}},
                {"triggers": "actioned", "action": _do("next", *values)}]),
        _list([(t, t) for t in ctx.topics], select, 176, filtered=True,
              empty="No topic matches. Press → to add the text as a new topic."),
    ], [_key("→", "next", *values), _key("⌘↩", "new", "{value:q.text}"),
        _key("⌃r", "resync"), _key("⌃o", "off"), *_list_keys()])
    return view, _trail(1, draft), _topic_hint(ctx)


def _topic_hint(ctx) -> str:
    word = "show the red card again" if ctx.off_today else \
        "hide the red card today"
    return ("↑ ↓ select   → or ↩ next   ⌘↩ new topic   "
            f"⌃R resync   ⌃O {word}   esc close")


def _focus(draft, s, ctx):
    view = _screen([
        _title("What will you work on?"),
        _field("q", "The focus of the session. It is optional.",
               draft["focus"],
               [{"triggers": "actioned",
                 "action": _do("next", "{value:self.text}")}]),
    ], [_key("→", "next", "{value:q.text}"), _key("←", "back", "{value:q.text}")])
    return view, _trail(2, draft), "→ or ↩ next   ← back   esc close"


def _timebox(draft, s, ctx):
    minutes = str(draft["minutes"]) if draft["minutes"] else None
    values = ("{value:q.text}", "{value:list.selected}")
    view = _screen([
        _title("For how long?"),
        _field("q", "Or type the minutes",
               minutes if minutes and minutes not in PRESETS else "",
               [{"triggers": "actioned", "action": _do("next", *values)}]),
        _list([(p, f"{p} minutes") for p in PRESETS],
              minutes if minutes in PRESETS else PRESETS[0], 120),
    ], [_key("→", "next", *values), _key("←", "back"), *_list_keys()])
    return view, _trail(3, draft), (
        "↑ ↓ select   → or ↩ next   ← back   esc close")


def _start(draft, s, ctx):
    rows = [("now", "Now")]
    if ctx.last_end is not None:
        rows.append(("last", f"The end of the last session, {ctx.last_end:%H:%M}"))
    typed = ""
    select = "now"
    if draft["start"]:
        if ctx.last_end and draft["start"] == ctx.last_end.isoformat():
            select = "last"
        else:
            typed = f"{datetime.fromisoformat(draft['start']):%H:%M}"
    values = ("{value:q.text}", "{value:list.selected}")
    preview = start_preview(typed, draft, ctx.now)
    view = _screen([
        _title("When did it start?"),
        _field("q", "Or type a time, for example 9:30, 930pm or -50m", typed,
               [{"triggers": "actioned", "action": _do("next", *values)},
                {"triggers": "changed",
                 "action": _do("preview", "{value:q.text}")}]),
        _label(preview["text"], 13, preview["colour"], id="preview"),
        _list(rows, select, 64),
    ], [_key("→", "next", *values), _key("←", "back"), *_list_keys()])
    return view, _trail(4, draft), (
        "↑ ↓ select   → or ↩ next   ← back   esc close")


def _sound_line(draft) -> dict:
    """Return the text and the colour of the sound line."""
    if draft["sound"]:
        return {"text": f"{draft['sound_text']} plays   ·   S changes it",
                "colour": "labelColor"}
    return {"text": "No sound   ·   S selects one",
            "colour": "secondaryLabelColor"}


def sound_rows(sounds: list) -> list:
    """Return the rows of the sound list: (uid, text) for each one.

    The first row is no sound. Then each mood has a row that plays a random
    sound of the mood. Then each sound has its row.
    """
    moods = list(dict.fromkeys(mood for _, mood, _ in sounds))
    return ([("none", "No sound")]
            + [(mood, f"Any {mood} sound") for mood in moods]
            + [(key, f"{title} · {mood}") for key, mood, title in sounds])


def _summary(draft, s, ctx):
    start_at = _start_of(draft, ctx.now)
    end_at = start_at + timedelta(minutes=draft["minutes"])
    live = punchtime.classify(start_at, draft["minutes"], ctx.now)[0] == "live"
    # The title is the focus. With no focus, the title is the topic, and the
    # line below does not show the topic again.
    detail = [draft["topic"] if draft["focus"] else "",
              "new topic" if draft["new_topic"] else "",
              f"{draft['minutes']} minutes"]
    lines = [
        _eyebrow("A live session" if live else "A retro session",
                 "tertiaryLabelColor" if live else "systemOrangeColor"),
        _title(draft["focus"] or draft["topic"]),
        _label(" · ".join(d for d in detail if d), 15, "secondaryLabelColor"),
        _row(_symbol("clock"),
             _times(f"{start_at:%H:%M} → {end_at:%H:%M}")),
    ]
    keys = [_key("↩", "confirm"), _key("←", "back")]
    if live:
        lines.append(_row(_symbol("headphones", "tertiaryLabelColor", 16),
                          _note(**_sound_line(draft))))
        keys.append(_key("s", "sound"))
        hint = "↩ start   S sound   ← back   esc close"
    else:
        lines.append(_note("It already ended. The score is next."))
        conflict = punchtime.find_overlap(start_at, end_at, ctx.day)
        if conflict:
            lines.append(_row(
                _symbol("exclamationmark.triangle", "systemOrangeColor", 16),
                _note(f"It overlaps {conflict}.", "systemOrangeColor")))
        # The score is one more step, so the Right arrow also goes there.
        # On a live summary only the return key starts the session.
        keys.append(_key("→", "confirm"))
        hint = "→ or ↩ next: the score   ← back   esc close"
    # The screen shows each answer, so the trail does not show them again.
    trail = f"Step {STEPS} of {STEPS} · Check it"
    return _screen(lines, keys, focusable=True), trail, hint


def _sound(draft, s, ctx):
    rows = sound_rows(ctx.sounds)
    known = {uid for uid, _ in rows}
    values = ("{value:q.text}", "{value:list.selected}")
    view = _screen([
        _title("Which sound?"),
        _field("q", "Type to filter",
               events=[{"triggers": "changed",
                        "action": {"type": "function", "src": "list",
                                   "args": "filterdata"}},
                       {"triggers": "actioned", "action": _do("next", *values)}]),
        _list(rows, draft["sound"] if draft["sound"] in known else "none",
              176, filtered=True, empty="No sound matches."),
    ], [_key("→", "next", *values), _key("←", "back"), *_list_keys()])
    return view, "The sound of the session", (
        "↑ ↓ select   → or ↩ use it   ← back   esc close")


def _retro_score(draft, s, ctx):
    start_at = _start_of(draft, ctx.now)
    end_at = start_at + timedelta(minutes=draft["minutes"])
    view = _score_screen(
        draft["topic"], f"{start_at:%H:%M} → {end_at:%H:%M} · retro",
        draft["score"], back=True)
    return view, "The score of the retro session", (
        "1 to 9, 0 for 10, or ↑ ↓   ↩ log   ← back")


def _resync(draft, s, ctx):
    view = _screen([
        _eyebrow("Resync"),
        _title("Resync this machine?"),
        _note("A resync takes some minutes. A toast shows when it ends."),
    ], [_key("↩", "confirm"), _key("←", "back")], focusable=True)
    return view, "Resync", "↩ start the resync   ← back   esc close"


def live_texts(s: dict, now: datetime) -> dict:
    """Return the texts and the progress of the live screen."""
    start_at = datetime.fromisoformat(s["start"])
    planned_end = datetime.fromisoformat(s["planned_end"])
    paused_at = s.get("paused_at")
    paused_at = datetime.fromisoformat(paused_at) if paused_at else None
    total = timedelta(minutes=s.get("minutes") or 0).total_seconds()
    worked = _worked(s, paused_at or now).total_seconds()
    return {
        "title": s.get("focus") or s["topic"],
        "sub": f"{s['topic']} · {start_at:%H:%M} → {planned_end:%H:%M}",
        "left": (f"paused since {paused_at:%H:%M}" if paused_at
                 else f"{_clock(planned_end - now)} left"),
        "colour": "systemOrangeColor" if paused_at else "labelColor",
        "progress": min(1.0, max(0.0, worked / total)) if total else 0.0,
    }


def _live_hint(ctx, s: dict) -> str:
    pause = "resume" if s.get("paused_at") else "pause"
    word = "show" if ctx.section_hidden else "hide"
    return (f"P/↩ {pause}   E end   D discard   "
            f"H {word} on the card   esc close")


def _live_update(draft: dict, s: dict, ctx) -> dict:
    """Return the action that shows the session on the live screen."""
    t = live_texts(s, ctx.now)
    # The question of the discard stays until the next key.
    hint = DISCARD_HINT if draft["discard_armed"] else _live_hint(ctx, s)
    return {"update": {"ids": {
        "sub": {"text": t["sub"]},
        "left": {"text": t["left"], "colour": t["colour"]},
        "bar": {"progress": t["progress"]},
        "hint": {"text": hint}}}}


def _live(draft, s, ctx):
    t = live_texts(s, ctx.now)
    view = _screen([
        _eyebrow("In session"),
        _title(t["title"]),
        _label(t["sub"], 15, "secondaryLabelColor", id="sub"),
        _times(t["left"], 34, colour=t["colour"], id="left"),
        {"id": "bar", "type": "progress", "style": "linear", "thickness": 6,
         "colour": "labelColor", "progress": t["progress"],
         "constraints": {"stretch": "horizontal"}},
    ], [_key("p", "pause"), _key("↩", "pause"), _key("e", "end"),
        _key("d", "discard"), _key("h", "pill")],
        focusable=True)
    return view, "A session is open", _live_hint(ctx, s)


def _score(draft, s, ctx):
    start_at = datetime.fromisoformat(s["start"])
    planned_end = datetime.fromisoformat(s["planned_end"])
    hours = _worked(s, planned_end).total_seconds() / 3600
    view = _score_screen(
        s["topic"], f"{start_at:%H:%M} → {planned_end:%H:%M} · {hours:.2f} h",
        draft["score"], back=False)
    return view, "The timebox ended", (
        "1 to 9, 0 for 10, or ↑ ↓   ↩ log   esc later")


SCREENS = {"topic": _topic, "focus": _focus, "timebox": _timebox,
           "start": _start, "summary": _summary, "sound": _sound,
           "retro_score": _retro_score, "resync": _resync, "live": _live,
           "score": _score}


# --- the actions -----------------------------------------------------------

def show(draft: dict, s, ctx: Context) -> dict:
    """Return the action that puts the screen of the draft in place."""
    view, trail, hint = SCREENS[draft["screen"]](draft, s, ctx)
    return {"replace": {"ids": {"screen": view}},
            "update": {"ids": {"trail": {"text": trail},
                               "hint": {"text": hint}}}}


def _go(draft: dict, screen: str, s, ctx: Context):
    draft["screen"] = screen
    draft["since"] = ctx.now.isoformat()
    return draft, show(draft, s, ctx)


def _hint(draft: dict, text: str):
    return draft, {"update": {"ids": {"hint": {"text": text}}}}


def _done():
    """Return a new draft and the action that closes the panel."""
    return new_draft(), {"finish": {"args": "done"}}


def open_panel(s, ctx: Context):
    """Return a new draft on the screen of the state, and its action."""
    draft = new_draft()
    draft["fresh"] = ctx.now.isoformat()
    return _go(draft, screen_for(s), s, ctx)


def refocus(draft: dict, s, ctx: Context):
    """Show the screen of the draft again, so that it takes the focus."""
    if not _fits(draft["screen"], s):
        draft = new_draft()
        draft["screen"] = screen_for(s)
    draft["fresh"] = None
    return draft, show(draft, s, ctx)


def pulse(draft: dict, s, ctx: Context):
    """Return the draft and the action of one tick of the panel.

    The tick changes the screen only when the screen does not fit the
    state. On the live screen it updates the time that remains.
    """
    if not _fits(draft["screen"], s):
        return open_panel(s, ctx)
    fresh = draft.get("fresh")
    if fresh and (ctx.now - datetime.fromisoformat(fresh)).total_seconds() \
            >= REFOCUS_AFTER:
        return refocus(draft, s, ctx)
    if draft["screen"] != "live":
        return draft, {}
    return draft, _live_update(draft, s, ctx)


def _value(values: list, index: int) -> str:
    return values[index].strip() if len(values) > index else ""


def _commit_topic(draft: dict, engine) -> None:
    if draft["new_topic"]:
        engine.add_topic(draft["topic"])


def _set_score(key: str, values: list, draft: dict):
    """Change the score for a score key. Return the action, or None."""
    score = draft["score"]
    if key == "score":
        digit = _value(values, 0)
        if not digit.isdigit():
            return None
        score = int(digit) or 10
    elif key == "up":
        score = min(10, score + 1)
    elif key == "down":
        score = max(1, score - 1)
    else:
        return None
    draft["score"] = score
    return _score_update(score)


def _on_topic(key, values, draft, s, ctx, engine):
    if key == "resync":
        return _go(draft, "resync", s, ctx)
    if key == "off":
        # The user opened the panel to hide the red card, so the panel
        # closes. A second press shows the card again and keeps the panel.
        if engine.toggle_off_today(ctx.now):
            return _done()
        ctx.off_today = False
        return _hint(draft, _topic_hint(ctx))
    if key not in ("next", "new"):
        return draft, {}
    text = _value(values, 0)
    row = selected(_value(values, 1)) if key == "next" else None
    topic = row or text
    if not topic:
        return _hint(draft, "Select a topic, or type a new topic.")
    draft["topic"], draft["new_topic"] = topic, topic not in ctx.topics
    return _go(draft, "focus", s, ctx)


def _on_focus(key, values, draft, s, ctx, engine):
    if key not in ("next", "back"):
        return draft, {}
    draft["focus"] = _value(values, 0)
    return _go(draft, "timebox" if key == "next" else "topic", s, ctx)


def _on_timebox(key, values, draft, s, ctx, engine):
    if key == "back":
        return _go(draft, "focus", s, ctx)
    if key != "next":
        return draft, {}
    text = _value(values, 0) or selected(_value(values, 1)) or ""
    if not text.isdigit() or not 1 <= int(text) <= MAX_MINUTES:
        return _hint(draft, f"Not a number of minutes: {text}")
    draft["minutes"] = int(text)
    return _go(draft, "start", s, ctx)


def _on_start(key, values, draft, s, ctx, engine):
    if key == "back":
        return _go(draft, "timebox", s, ctx)
    if key == "preview":
        return draft, {"update": {"ids": {"preview": start_preview(
            _value(values, 0), draft, ctx.now)}}}
    if key != "next":
        return draft, {}
    text = _value(values, 0)
    if text:
        start_at = parse_time(text, ctx.now)
        if start_at is None:
            return _hint(draft, f"Not a time: {text}")
        if start_at > ctx.now:
            return _hint(draft, f"{start_at:%H:%M} is in the future. "
                                "The start must be in the past.")
        draft["start"] = start_at.isoformat()
    elif selected(_value(values, 1)) == "last" and ctx.last_end is not None:
        draft["start"] = ctx.last_end.isoformat()
    else:
        draft["start"] = None
    return _go(draft, "summary", s, ctx)


def _on_summary(key, values, draft, s, ctx, engine):
    if key == "back":
        return _go(draft, "start", s, ctx)
    if key == "sound":
        return _go(draft, "sound", s, ctx)
    if key != "confirm":
        return draft, {}
    start_at = _start_of(draft, ctx.now)
    if punchtime.classify(start_at, draft["minutes"], ctx.now)[0] != "live":
        return _go(draft, "retro_score", s, ctx)
    _commit_topic(draft, engine)
    if not engine.start_live(draft["topic"], draft["minutes"], start_at,
                             draft["focus"]):
        return _hint(draft, "A session is already open. Open the panel again.")
    # The sound starts only with a session that started.
    if draft["sound"]:
        engine.play_sound(draft["sound"])
    return _done()


def _on_sound(key, values, draft, s, ctx, engine):
    if key == "next":
        uid = selected(_value(values, 1))
        text = dict(sound_rows(ctx.sounds)).get(uid)
        if text is None:
            return _hint(draft, "Select a sound, or select \"No sound\".")
        draft["sound"] = None if uid == "none" else uid
        draft["sound_text"] = "" if uid == "none" else text
    elif key != "back":
        return draft, {}
    return _go(draft, "summary", s, ctx)


def _on_retro_score(key, values, draft, s, ctx, engine):
    if key == "back":
        return _go(draft, "summary", s, ctx)
    if key == "confirm":
        since = draft.get("since")
        if since and (ctx.now - datetime.fromisoformat(since)
                      ).total_seconds() < CONFIRM_AFTER:
            return draft, {}
        _commit_topic(draft, engine)
        engine.log_retro(draft["topic"], draft["minutes"],
                         _start_of(draft, ctx.now), draft["focus"],
                         draft["score"])
        return _done()
    return draft, _set_score(key, values, draft) or {}


def _on_resync(key, values, draft, s, ctx, engine):
    if key == "back":
        return _go(draft, "topic", s, ctx)
    if key == "confirm":
        engine.start_resync()
        return _done()
    return draft, {}


def _on_live(key, values, draft, s, ctx, engine):
    armed, draft["discard_armed"] = draft["discard_armed"], False
    if key == "end":
        engine.end()
        return _done()
    if key == "discard":
        if armed:
            engine.discard()
            return _done()
        draft["discard_armed"] = True
        return _hint(draft, DISCARD_HINT)
    if key == "pause":
        # The key ends a pause of each kind, and it starts a manual pause.
        # A command that does not fit the session gives None. Then the
        # next pulse shows the session as it is.
        s = (engine.resume() if s.get("paused_at") else engine.pause()) or s
    if key == "pill":
        ctx.section_hidden = engine.toggle_section()
    return draft, _live_update(draft, s, ctx)


def _on_score(key, values, draft, s, ctx, engine):
    if key == "confirm":
        engine.score(draft["score"])
        return _done()
    return draft, _set_score(key, values, draft) or {}


HANDLERS = {"topic": _on_topic, "focus": _on_focus, "timebox": _on_timebox,
            "start": _on_start, "summary": _on_summary, "sound": _on_sound,
            "retro_score": _on_retro_score, "resync": _on_resync,
            "live": _on_live, "score": _on_score}


def handle(key: str, values: list, draft: dict, s, ctx: Context, engine):
    """Do one key of the panel. Return the draft and the action.

    A key can arrive after the session changed, for example after the
    keeper closed it. Then the key does nothing, and the screen that fits
    the state shows.
    """
    if not _fits(draft["screen"], s):
        return open_panel(s, ctx)
    # A key arrived, so the panel has the focus.
    draft["fresh"] = None
    return HANDLERS[draft["screen"]](key, values, draft, s, ctx, engine)

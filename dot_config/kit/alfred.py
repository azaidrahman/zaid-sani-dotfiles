"""The Alfred list of kit.

`items` makes the rows of the list. `do` runs the row that the user selected.
The list has four pages. The text that the user types selects the page:

    (any text)       all members. The text is a filter.
    use:             the programs that you can start. Enter starts the program
    all:             the question before kit stops all members
    <member>:        one member: its switch, its actions, its workflows, its files
"""
from pathlib import Path

# The keyword of the Alfred workflow. `do` uses it to show the list again.
KEYWORD = "kit"
ALL = "all"
USE = "use"
# The keys that you hold for each layer. The `keys` field starts with a layer name.
LAYERS = {
    "hyper": "Caps Lock",
    "app": "Right Option",
    "l1": "Left Shift + Right Option",
    "l2": "Left Control + Right Option",
    "l3": "Left Command + Right Option",
}
MACROS = "dot_config/keyboardmaestro/exact_macros/"
MACRO_ENGINE = "Keyboard Maestro Engine"
ICONS = {"on": "🟢", "off": "🔴", "absent": "⚪"}
CORE_ICON = "🔒"
SYSTEM_ICONS = "/System/Library/CoreServices/CoreTypes.bundle/Contents/Resources"
# The image for a member that has no icon of its own: a grey circle.
DEFAULT_IMAGE = "default"
ACTION_IMAGE = f"{SYSTEM_ICONS}/Actions.icns"
FILES_IMAGE = f"{SYSTEM_ICONS}/FinderIcon.icns"
STOP_IMAGE = f"{SYSTEM_ICONS}/AlertStopIcon.icns"
USE_IMAGE = f"{SYSTEM_ICONS}/HelpIcon.icns"


def _image(path: str) -> dict:
    """Make the icon of a row. An app gives its own icon. Other paths are images."""
    if path.endswith(".app"):
        return {"type": "fileicon", "path": str(Path(path).expanduser())}
    return {"path": str(Path(path).expanduser())}


def member_icon(member, look) -> dict | None:
    """Return the icon of a member, or None for the icon of the workflow.

    The order is: the `icon` field, the image with the name of the member,
    the first app, the first Alfred workflow that has an icon, then the
    default image.
    """
    if member.icon:
        return _image(member.icon)
    if path := look.member_image(member.name):
        return _image(path)
    if member.apps:
        return _image(member.apps[0])
    for bundle_id in member.alfred:
        if path := look.alfred_icon(bundle_id):
            return _image(path)
    if path := look.member_image(DEFAULT_IMAGE):
        return _image(path)
    return None


def split_action(text: str) -> tuple[str, str]:
    """Split "label | command" into the label and the command."""
    label, _, command = text.partition("|")
    return label.strip(), command.strip()


def _row(title: str, subtitle: str, arg: str | None = None, page: str | None = None,
         icon: dict | None = None) -> dict:
    """Make one row. A row with no arg does nothing on Enter, or opens its page."""
    row: dict = {"title": title, "subtitle": subtitle, "valid": arg is not None}
    if icon is not None:
        row["icon"] = icon
    if arg is not None:
        row["arg"] = arg
    if page is not None:
        row["autocomplete"] = f"{page}:"
    return row


def _switch(kit, member, state: str, look, title: str | None = None) -> dict:
    """Make the row that shows the state of a member and switches it."""
    mark = CORE_ICON if member.core else ICONS[state]
    name = f"{mark} {title or member.name}"
    icon = member_icon(member, look)
    if member.core:
        return _row(name, f"always on · {member.about}", page=member.name, icon=icon)
    if state == "absent":
        return _row(name, f"not on this Mac · {member.about}", page=member.name, icon=icon)
    if state == "off" and kit.state.is_all_off():
        hint = "off with all members. Turn all members on first"
        return _row(name, f"{hint} · {member.about}", page=member.name, icon=icon)
    verb = "off" if state == "on" else "on"
    hint = f"{state} · ↩ turn {verb} · ⇥ more"
    return _row(name, f"{hint} · {member.about}", f"toggle:{member.name}", member.name, icon)


def key_text(key: str) -> str:
    """Turn a key of the registry, such as "hyper shift r", into "Caps Lock + Shift + R"."""
    layer, *rest = key.split()
    return " + ".join([LAYERS.get(layer, layer), *(word.capitalize() for word in rest)])


def _script(member) -> bool:
    """Tell if the member has a command with its own name."""
    path = f"dot_local/bin/executable_{member.name}"
    return not member.core and bool({path, f"{path}.tmpl"} & set(member.files))


def uses(kit, look) -> list[tuple]:
    """Return (member, state, how, keywords) for each program that you can start.

    how tells the ways to start it: its keys and its Alfred keywords. If it has
    none of these, how gives the terminal command with the name of the member.
    A member that only runs in the background is not in the result. keywords
    is a list of (bundle ID, keyword).
    """
    found = []
    engine = None
    for member, row in zip(kit.members, kit.rows()):
        if row[1] == "absent":
            continue
        keywords = [(bundle_id, word) for bundle_id in member.alfred
                    for word in look.alfred_keywords(bundle_id)]
        ways = [key_text(key) for key in member.keys]
        ways += [f"Alfred: {word}" for _, word in keywords]
        if not ways and _script(member):
            ways = [f"terminal: {member.name}"]
        if not ways:
            continue
        how = " · ".join(ways)
        if member.keys and any(path.startswith(MACROS) for path in member.files):
            if engine is None:
                engine = look.is_running(MACRO_ENGINE)
            if not engine:
                how = f"⚠️ the key needs Keyboard Maestro, which is not running · {how}"
        found.append((member, row[1], how, keywords))
    return found


def _starts(member, keywords: list[tuple[str, str]], look) -> list[tuple]:
    """Return (name, what Enter does, arg) for each row of a program on the `use:` page."""
    if member.start:
        return [(member.name, "↩ start", f"start:{member.name}")]
    if not keywords:
        if _script(member):
            return [(member.name, "↩ copy the command", f"copy:{member.name}")]
        return [(member.name, "use the key", None)]
    rows = []
    for bundle_id, word in keywords:
        name = member.name if len(keywords) == 1 else f"{member.name} ({word})"
        if trigger := look.alfred_trigger(bundle_id, word):
            rows.append((name, "↩ start", f"run:{bundle_id}:{trigger}"))
        else:
            rows.append((name, "↩ open", f"kw:{word}"))
    return rows


def _uses(kit, words: str, look) -> list[dict]:
    rows = []
    for member, state, how, keywords in uses(kit, look):
        if words not in f"{member.name} {member.about} {how}".lower():
            continue
        off = "🔴 off · " if state == "off" else ""
        for name, enter, arg in _starts(member, keywords, look):
            rows.append(_row(f"{name}: {member.about}", f"{off}{enter} · {how}", arg,
                             member.name, member_icon(member, look)))
    return rows or [_row(f"No program matches “{words}”", "Change the text")]


def _members(kit, words: str, look) -> list[dict]:
    states = [(member, row[1]) for member, row in zip(kit.members, kit.rows())]
    all_off = kit.state.is_all_off()
    if all_off:
        head = _row("🔴 All members are off", "↩ turn all members on", f"{ALL}:on")
    else:
        head = _row("🟢 kit is on", "↩ turn all members off. Alfred asks one more time", page=ALL)
    # Show the members that are off first, because they are the exception.
    # Show the core members last, because the list cannot switch them.
    states.sort(key=lambda pair: (pair[0].core, pair[1] != "off"))
    use = _row("What you can use", "↩ show each program, and start it", page=USE,
               icon=_image(USE_IMAGE))
    rows = [head, use] if not words else []
    for member, state in states:
        if words in member.name or words in member.about.lower():
            rows.append(_switch(kit, member, state, look))
    return rows or [_row(f"No member matches “{words}”", "Change the text")]


def _confirm(kit) -> list[dict]:
    count = sum(1 for member in kit.members if not member.core)
    return [
        _row(f"Turn all {count} members off",
             "The custom keys stop. To turn them on, open this list, or run: kit on",
             f"{ALL}:off", icon=_image(STOP_IMAGE)),
        {"title": "Go back", "subtitle": "Change nothing", "valid": False, "autocomplete": ""},
    ]


def _member(kit, member, state: str, words: str, look, repo: Path) -> list[dict]:
    title = None if member.core else f"Turn {member.name} {'off' if state == 'on' else 'on'}"
    rows = [_switch(kit, member, state, look, title)]
    rows[0].pop("autocomplete", None)
    rows[0]["subtitle"] = rows[0]["subtitle"].replace(" · ⇥ more", "")
    for index, action in enumerate(member.actions):
        label, command = split_action(action)
        rows.append(_row(label, command, f"act:{member.name}:{index}",
                         icon=_image(ACTION_IMAGE)))
    for bundle_id in member.alfred:
        path = look.alfred_icon(bundle_id)
        for keyword in look.alfred_keywords(bundle_id):
            rows.append(_row(f"Open the Alfred keyword “{keyword}”", bundle_id, f"kw:{keyword}",
                             icon=_image(path) if path else None))
    if member.files:
        rows.append(_row("Show the files in Finder", str(repo / member.files[0]),
                         f"show:{member.name}", icon=_image(FILES_IMAGE)))
    return [row for row in rows if words in row["title"].lower()] or rows[:1]


def items(kit, query: str, look, repo: Path) -> dict:
    """Return the Alfred rows for the text that the user typed.

    look reads the Mac: is_running(process) tells if a process runs, member_image(name) gives
    the image of a member or None, alfred_keywords(bundle_id) gives the
    keywords of a workflow, alfred_trigger(bundle_id, keyword) gives the
    trigger that does the same as the keyword or None, and
    alfred_icon(bundle_id) gives the icon of the workflow or None.
    """
    page, colon, rest = query.partition(":")
    words = rest.strip().lower()
    if colon and page == ALL:
        return {"items": _members(kit, "", look) if kit.state.is_all_off() else _confirm(kit)}
    if colon and page == USE:
        return {"items": _uses(kit, words, look)}
    if colon:
        for member, row in zip(kit.members, kit.rows()):
            if member.name == page:
                return {"items": _member(kit, member, row[1], words, look, repo)}
    return {"items": _members(kit, query.strip().lower(), look)}


def do(kit, arg: str, repo: Path) -> list[str]:
    """Run the row that the user selected. Return the failures."""
    verb, _, rest = arg.partition(":")
    system = kit.system
    if verb == ALL:
        failures = kit.off() if rest == "off" else kit.on()
    elif verb == "toggle":
        state = dict((row[0], row[1]) for row in kit.rows()).get(rest)
        failures = kit.off(rest) if state == "on" else kit.on(rest)
    elif verb == "act":
        name, _, index = rest.partition(":")
        member = next(m for m in kit.members if m.name == name)
        failures = []
        kit._attempt(failures, name, system.run_action, split_action(member.actions[int(index)])[1])
        return failures
    elif verb == "start":
        member = next(m for m in kit.members if m.name == rest)
        failures = []
        kit._attempt(failures, rest, system.run_action, member.start)
        return failures
    elif verb == "run":
        failures = []
        kit._attempt(failures, rest, system.alfred_run, *rest.split(":"))
        return failures
    elif verb == "copy":
        system.copy(rest)
        return []
    elif verb == "kw":
        system.alfred_search(f"{rest} ")
        return []
    elif verb == "show":
        member = next(m for m in kit.members if m.name == rest)
        system.reveal(str(repo / member.files[0]))
        return []
    else:
        return [f"kit: unknown row {arg!r}"]
    # Show the list again, so that the user sees the new state.
    system.alfred_search(f"{KEYWORD} ")
    return failures

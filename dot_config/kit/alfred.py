"""The Alfred list of kit.

`items` makes the rows of the list. `do` runs the row that the user selected.
The list has three pages. The text that the user types selects the page:

    (any text)       all members. The text is a filter.
    all:             the question before kit stops all members
    <member>:        one member: its switch, its actions, its workflows, its files
"""
from pathlib import Path

# The keyword of the Alfred workflow. `do` uses it to show the list again.
KEYWORD = "kit"
ALL = "all"
ICONS = {"on": "🟢", "off": "🔴", "absent": "⚪"}
CORE_ICON = "🔒"
SYSTEM_ICONS = "/System/Library/CoreServices/CoreTypes.bundle/Contents/Resources"
# The image for a member that has no icon of its own: a grey circle.
DEFAULT_IMAGE = "default"
ACTION_IMAGE = f"{SYSTEM_ICONS}/Actions.icns"
FILES_IMAGE = f"{SYSTEM_ICONS}/FinderIcon.icns"
STOP_IMAGE = f"{SYSTEM_ICONS}/AlertStopIcon.icns"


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
    rows = [head] if not words else []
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

    look reads the icons and the Alfred workflows: member_image(name) gives
    the image of a member or None, alfred_keywords(bundle_id) gives the
    keywords of a workflow, and alfred_icon(bundle_id) gives its icon or None.
    """
    page, colon, rest = query.partition(":")
    words = rest.strip().lower()
    if colon and page == ALL:
        return {"items": _members(kit, "", look) if kit.state.is_all_off() else _confirm(kit)}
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

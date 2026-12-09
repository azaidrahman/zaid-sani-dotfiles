# /// script
# requires-python = "==3.13.*"
# dependencies = []
# ///
"""kit: one switch for the custom programs of this Mac.

Each custom program is a member of kit. The registry lists the members.
The state directory records which members are off. The System class is the
only code that touches the Mac, so the tests can replace it.
"""
import argparse
import os
import plistlib
import re
import shutil
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

REGISTRY = Path(__file__).with_name("registry.toml")
STATE_DIR = Path(os.environ.get("KIT_STATE_DIR") or Path.home() / ".local/state/kit")
LAUNCH_AGENTS = Path.home() / "Library/LaunchAgents"
# Karabiner-Elements 17 moved the CLI into the app bundle. Use the first path that exists.
KARABINER_CLIS = [
    "/Applications/Karabiner-Elements.app/Contents/Helpers/karabiner_cli",
    "/Library/Application Support/org.pqrs/Karabiner-Elements/bin/karabiner_cli",
]
MAIN_PROFILE = "Zaid"
OFF_PROFILE = "Kit off"
KM_GROUP = "Chezmoi-Managed"
KM_ENGINE = "Keyboard Maestro Engine"
NAME_PATTERN = re.compile(r"[a-z0-9-]+")
MODS_NOTE = "Claude mods stay on until they are removed."


@dataclass
class Member:
    name: str
    about: str
    core: bool = False
    agents: list[str] = field(default_factory=list)
    apps: list[str] = field(default_factory=list)
    processes: list[str] = field(default_factory=list)
    hooks: list[str] = field(default_factory=list)
    alfred: list[str] = field(default_factory=list)
    keys: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    deployed: list[str] = field(default_factory=list)
    karabiner: bool = False
    keyboard_maestro: bool = False


class RegistryError(Exception):
    """The registry cannot be read, or it has a bad name, field, or value."""


class UnknownMember(Exception):
    """The user named a member that is not in the registry."""


def _has_type(value: object, expected: type) -> bool:
    if expected == list[str]:
        return isinstance(value, list) and all(isinstance(item, str) for item in value)
    return isinstance(value, expected)


def load_registry(path: Path) -> list[Member]:
    """Read the members from the registry file."""
    try:
        with path.open("rb") as handle:
            tables = tomllib.load(handle).get("member", [])
    except OSError as error:
        raise RegistryError(f"cannot read {path}: {error.strerror}") from error
    except tomllib.TOMLDecodeError as error:
        raise RegistryError(f"invalid TOML in {path}: {error}") from error
    if not isinstance(tables, list) or not all(isinstance(t, dict) for t in tables):
        raise RegistryError("'member' must be a list of tables")
    kinds = {f.name: f.type for f in fields(Member)}
    members: list[Member] = []
    seen: set[str] = set()
    for table in tables:
        name = table.get("name", "<no name>")
        for key in table:
            if key not in kinds:
                raise RegistryError(f"member {name!r}: unknown field {key!r}")
        for key in ("name", "about"):
            if key not in table:
                raise RegistryError(f"member {name!r}: missing field {key!r}")
        for key, value in table.items():
            if not _has_type(value, kinds[key]):
                want = "a list of strings" if kinds[key] == list[str] else f"a {kinds[key].__name__}"
                raise RegistryError(f"member {name!r}: field {key!r} must be {want}")
        if not NAME_PATTERN.fullmatch(name):
            raise RegistryError(
                f"member {name!r}: the name must use lowercase letters, digits and hyphens"
            )
        if name in seen:
            raise RegistryError(f"member {name!r}: duplicate name")
        seen.add(name)
        members.append(Member(**table))
    return members


class State:
    """The off flags in the state directory."""

    def __init__(self, root: Path):
        self.root = root

    def _flag(self, name: str | None) -> Path:
        return self.root / "off" if name is None else self.root / "off.d" / name

    def is_off(self, member: Member) -> bool:
        if self._flag(member.name).exists():
            return True
        return self._flag(None).exists() and not member.core

    def is_all_off(self) -> bool:
        return self._flag(None).exists()

    def set_off(self, name: str | None) -> None:
        flag = self._flag(name)
        flag.parent.mkdir(parents=True, exist_ok=True)
        flag.touch()

    def set_on(self, name: str | None) -> None:
        self._flag(name).unlink(missing_ok=True)


class System:
    """The only code that touches the Mac."""

    def agent_plist(self, label: str) -> Path | None:
        """Return the plist of a LaunchAgent in the user library, or None."""
        plist = LAUNCH_AGENTS / f"{label}.plist"
        return plist if plist.exists() else None

    @staticmethod
    def _run(*command: str) -> subprocess.CompletedProcess:
        return subprocess.run(command, capture_output=True, text=True)

    @classmethod
    def _check(cls, *command: str) -> None:
        """Run a command. If it fails, raise RuntimeError with its message."""
        done = cls._run(*command)
        if done.returncode != 0:
            message = (done.stderr or done.stdout).strip() or f"exit {done.returncode}"
            raise RuntimeError(f"{command[0]}: {message}")

    @classmethod
    def _loaded(cls, label: str) -> bool:
        return cls._run("launchctl", "print", f"gui/{os.getuid()}/{label}").returncode == 0

    def agent_off(self, label: str) -> None:
        """Disable the LaunchAgent, then unload it. A label that is not loaded is fine."""
        domain = f"gui/{os.getuid()}/{label}"
        self._check("launchctl", "disable", domain)
        self._run("launchctl", "bootout", domain)
        deadline = time.monotonic() + 5
        while self._loaded(label):
            if time.monotonic() > deadline:
                raise RuntimeError(f"{label} is still loaded after 5 seconds")
            time.sleep(0.2)

    def agent_on(self, label: str) -> None:
        """Enable the LaunchAgent, then load it. A label that is loaded already is fine."""
        plist = self.agent_plist(label)
        if plist is None:
            raise RuntimeError(f"no plist for {label}")
        self._check("launchctl", "enable", f"gui/{os.getuid()}/{label}")
        done = self._run("launchctl", "bootstrap", f"gui/{os.getuid()}", str(plist))
        if done.returncode != 0 and not self._loaded(label):
            raise RuntimeError(f"launchctl: {(done.stderr or done.stdout).strip()}")

    def select_profile(self, name: str) -> None:
        cli = next((c for c in KARABINER_CLIS if os.access(c, os.X_OK)), KARABINER_CLIS[0])
        self._check(cli, "--select-profile", name)

    def km_group(self, enabled: bool) -> None:
        """Enable or disable the Keyboard Maestro group. If the engine is off, do nothing."""
        if self._run("pgrep", "-xq", KM_ENGINE).returncode != 0:
            return
        value = "true" if enabled else "false"
        script = (
            f'tell application "Keyboard Maestro" to set enabled of '
            f'macro group "{KM_GROUP}" to {value}'
        )
        self._check("osascript", "-e", script)

    @staticmethod
    def _bundle_id(path: str) -> str | None:
        info = Path(path).expanduser() / "Contents/Info.plist"
        if not info.exists():
            return None
        with info.open("rb") as handle:
            return plistlib.load(handle).get("CFBundleIdentifier")

    def quit_app(self, path: str) -> None:
        """Quit the app. If it does not run, do nothing, so that osascript does not start it."""
        bundle_id = self._bundle_id(path)
        if bundle_id is None:
            return
        running = self._run("osascript", "-e", f'application id "{bundle_id}" is running')
        if running.stdout.strip() == "true":
            self._check("osascript", "-e", f'tell application id "{bundle_id}" to quit')

    def open_app(self, path: str) -> None:
        self._check("open", str(Path(path).expanduser()))

    def stop_process(self, name: str) -> None:
        """Send SIGTERM to each process with this exact name. No match is fine."""
        done = self._run("pkill", "-TERM", "-x", name)
        if done.returncode > 1:
            raise RuntimeError(f"pkill: {done.stderr.strip()}")

    def trash(self, path: str) -> None:
        """Move the path to ~/.Trash. If the name exists there, add a number."""
        source = Path(path).expanduser()
        target = Path.home() / ".Trash" / source.name
        number = 1
        while target.exists():
            number += 1
            target = target.with_name(f"{source.stem} {number}{source.suffix}")
        shutil.move(str(source), str(target))


class Kit:
    def __init__(self, members: list[Member], state: State, system: System):
        self.members = members
        self.state = state
        self.system = system

    def _state_of(self, member: Member) -> str:
        if member.agents and not any(self.system.agent_plist(a) for a in member.agents):
            return "absent"
        return "off" if self.state.is_off(member) else "on"

    @staticmethod
    def _kinds(member: Member) -> str:
        kinds = [
            kind
            for kind, present in (
                ("agent", member.agents),
                ("app", member.apps),
                ("karabiner", member.karabiner),
                ("km", member.keyboard_maestro),
                ("hook", member.hooks),
                ("alfred", member.alfred),
            )
            if present
        ]
        if member.files and not kinds:
            kinds.append("script")
        return ",".join(kinds)

    def _find(self, name: str) -> Member:
        for member in self.members:
            if member.name == name:
                return member
        raise UnknownMember(f"no member named {name!r}")

    @staticmethod
    def _attempt(failures: list[str], who: str, action, *args) -> None:
        """Run one action. If it fails, record the failure and go on."""
        try:
            action(*args)
        except Exception as error:
            shown = ", ".join(map(str, args))
            failures.append(f"{who}: {action.__name__}({shown}): {error}")

    def off(self, name: str | None = None) -> list[str]:
        """Stop one member, or all that are not core. Return the failures."""
        if name is None:
            targets = [m for m in self.members if not m.core]
        else:
            targets = [self._find(name)]
        self.state.set_off(name)
        targets = [m for m in targets if self._state_of(m) != "absent"]
        failures: list[str] = []
        for member in targets:
            for label in member.agents:
                self._attempt(failures, member.name, self.system.agent_off, label)
            for app in member.apps:
                self._attempt(failures, member.name, self.system.quit_app, app)
            for process in member.processes:
                self._attempt(failures, member.name, self.system.stop_process, process)
        keys = next((m for m in targets if m.keyboard_maestro), None)
        if keys:
            self._attempt(failures, keys.name, self.system.km_group, False)
        # The profile comes last, because gamekeys selects the main profile when it stops.
        board = next((m for m in targets if m.karabiner), None)
        if board:
            self._attempt(failures, board.name, self.system.select_profile, OFF_PROFILE)
        return failures

    def on(self, name: str | None = None) -> list[str]:
        """Start one member, or all that are on. Return the failures."""
        member = self._find(name) if name is not None else None
        if member and not member.core and self.state.is_all_off():
            return ["kit is off for all members. Run: kit on"]
        self.state.set_on(name)
        if member is None:
            targets = [m for m in self.members if not m.core]
            profile_who = keys_who = "kit"
        else:
            targets = [member]
            profile_who = member.name if member.karabiner else None
            keys_who = member.name if member.keyboard_maestro else None
        targets = [m for m in targets if self._state_of(m) == "on"]
        failures: list[str] = []
        if profile_who:
            self._attempt(failures, profile_who, self.system.select_profile, MAIN_PROFILE)
        if keys_who:
            self._attempt(failures, keys_who, self.system.km_group, True)
        for target in targets:
            for label in target.agents:
                self._attempt(failures, target.name, self.system.agent_on, label)
            for app in target.apps:
                self._attempt(failures, target.name, self.system.open_app, app)
        return failures

    def rows(self) -> list[tuple[str, str, str, str]]:
        """Return one row for each member: name, state, kinds, about."""
        return [(m.name, self._state_of(m), self._kinds(m), m.about) for m in self.members]


def print_rows(rows: list[tuple[str, str, str, str]]) -> None:
    widths = [max(len(row[i]) for row in rows) for i in range(3)] if rows else [0, 0, 0]
    for name, state, kinds, about in rows:
        print(f"{name:<{widths[0]}}  {state:<{widths[1]}}  {kinds:<{widths[2]}}  {about}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kit", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("ls", help="list the members, their state, and their kinds")
    for command, text in (("off", "stop all members but core, or one member"),
                          ("on", "start all members, or one member")):
        commands.add_parser(command, help=text).add_argument("name", nargs="?")
    args = parser.parse_args(argv)
    try:
        members = load_registry(REGISTRY)
    except RegistryError as error:
        print(f"kit: bad registry: {error}", file=sys.stderr)
        return 2
    kit = Kit(members, State(STATE_DIR), System())
    if args.command == "ls":
        print_rows(kit.rows())
        return 0
    try:
        failures = kit.off(args.name) if args.command == "off" else kit.on(args.name)
    except UnknownMember as error:
        print(f"kit: {error}", file=sys.stderr)
        return 2
    for failure in failures:
        print(failure, file=sys.stderr)
    if args.command == "off" and args.name is None:
        if any(f.startswith("dot_claude/mods/") for m in members for f in m.files):
            print(MODS_NOTE)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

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
import sys
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

REGISTRY = Path(__file__).with_name("registry.toml")
STATE_DIR = Path(os.environ.get("KIT_STATE_DIR") or Path.home() / ".local/state/kit")
LAUNCH_AGENTS = Path.home() / "Library/LaunchAgents"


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
    """The registry has a duplicate name, an unknown field, or a missing field."""


def load_registry(path: Path) -> list[Member]:
    """Read the members from the registry file."""
    with path.open("rb") as handle:
        tables = tomllib.load(handle).get("member", [])
    known = {f.name for f in fields(Member)}
    members: list[Member] = []
    seen: set[str] = set()
    for table in tables:
        name = table.get("name", "<no name>")
        for key in table:
            if key not in known:
                raise RegistryError(f"member {name!r}: unknown field {key!r}")
        for key in ("name", "about"):
            if key not in table:
                raise RegistryError(f"member {name!r}: missing field {key!r}")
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
    parser.parse_args(argv)
    try:
        members = load_registry(REGISTRY)
    except RegistryError as error:
        print(f"kit: bad registry: {error}", file=sys.stderr)
        return 2
    print_rows(Kit(members, State(STATE_DIR), System()).rows())
    return 0


if __name__ == "__main__":
    sys.exit(main())

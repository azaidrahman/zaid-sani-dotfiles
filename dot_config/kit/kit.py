# /// script
# requires-python = "==3.13.*"
# dependencies = []
# ///
"""kit: one switch for the custom programs of this Mac.

Each custom program is a member of kit. The registry lists the members.
The state directory records which members are off. The System class runs each
command, moves each path to the Trash, and reads the Mac, so the tests can
replace it. Other code writes files directly: State writes the off flags, and
kit remove edits .chezmoiremove and the registry.
"""
import argparse
import json
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import time
import tomllib
import typing
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import alfred
from paths import (
    ARCHIVE, SKIPPED_DIRS, add_removals, archived_paths, drop_member, scan,
    target_path, trash_refusal,
)

REGISTRY = Path(__file__).with_name("registry.toml")
ICONS_DIR = Path(__file__).with_name("icons")
STATE_DIR = Path(os.environ.get("KIT_STATE_DIR") or Path.home() / ".local/state/kit")
LAUNCH_AGENTS = Path.home() / "Library/LaunchAgents"
ALFRED_APP = "com.runningwithcrayons.Alfred"
ALFRED_WORKFLOWS = Path.home() / "Documents/alfred-sync/Alfred.alfredpreferences/workflows"
# The chezmoi source directory. If kit.py runs from a source tree, check uses that tree.
CHEZMOI_SOURCE = Path.home() / ".local/share/chezmoi"
CLAUDE_SETTINGS = ".chezmoitemplates/claude-settings-stable.json"
OWN_PREFIX = "com.zaid."
# launchd gives com.zaid.displayctl 20 seconds to stop (ExitTimeOut), so wait longer.
AGENT_STOP_SECONDS = 25
# Karabiner-Elements 17 moved the CLI into the app bundle. Use the first path that exists.
KARABINER_CLIS = [
    "/Applications/Karabiner-Elements.app/Contents/Helpers/karabiner_cli",
    "/Library/Application Support/org.pqrs/Karabiner-Elements/bin/karabiner_cli",
]
MAIN_PROFILE = "Zaid"
OFF_PROFILE = "Kit off"
NAME_PATTERN = re.compile(r"[a-z0-9-]+")
MODS_NOTE = "Claude mods stay on until they are removed."
# The registry, as a path in the chezmoi source directory. "kit remove" edits it.
REGISTRY_SOURCE = "dot_config/kit/registry.toml"
SELECT_PROMPT = ("Select the directories to move to the Trash "
                 "(numbers with spaces, 'all', or Enter for none): ")
# The characters that make a line of .chezmoiremove a pattern or a template.
GLOB_CHARACTERS = set("*?[{}")


@dataclass
class Member:
    name: str
    about: str
    core: bool = False
    agents: list[str] = field(default_factory=list)
    apps: list[str] = field(default_factory=list)
    processes: list[str] = field(default_factory=list)
    stop: list[str] = field(default_factory=list)
    hooks: list[str] = field(default_factory=list)
    alfred: list[str] = field(default_factory=list)
    keys: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    deployed: list[str] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)
    start: str = ""
    icon: str = ""
    karabiner: bool = False


class RegistryError(Exception):
    """The registry cannot be read, or it has a bad name, field, or value."""


class UnknownMember(Exception):
    """The user named a member that is not in the registry."""


class Refused(Exception):
    """kit remove cannot start. It changed nothing."""


class RemoveError(Exception):
    """kit remove stopped, or a step failed. `lines` tells what it did."""

    def __init__(self, lines: list[str]):
        super().__init__("\n".join(lines))
        self.lines = lines


@dataclass
class Removal:
    """The result of kit remove.

    lines: the lines to print. leftovers: (home path, files) for each target
    directory that keeps files that chezmoi does not own.
    """
    lines: list[str]
    leftovers: list[tuple[str, list[str]]] = field(default_factory=list)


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
    kinds = typing.get_type_hints(Member)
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
            expected = kinds[key]
            if not _has_type(value, expected):
                want = "a list of strings" if expected == list[str] else f"a {expected.__name__}"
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

    def stale(self, names: set[str]) -> list[str]:
        """Return each member flag that is not in names, for example of a removed member."""
        folder = self.root / "off.d"
        if not folder.is_dir():
            return []
        return sorted(flag.name for flag in folder.iterdir() if flag.name not in names)


class System:
    """The commands and the reads that touch the Mac. The tests replace this class."""

    def agent_plist(self, label: str) -> Path | None:
        """Return the plist of a LaunchAgent in the user library, or None."""
        plist = LAUNCH_AGENTS / f"{label}.plist"
        return plist if plist.exists() else None

    @staticmethod
    def _run(*command: str) -> subprocess.CompletedProcess:
        """Run a command for 30 seconds at most. A command that waits longer fails."""
        try:
            return subprocess.run(command, capture_output=True, text=True, timeout=30)
        except subprocess.TimeoutExpired as error:
            # osascript can wait for a permission prompt that nobody answers.
            message = f"{command[0]}: no result after {error.timeout:g} seconds"
            raise RuntimeError(message) from error

    @staticmethod
    def _message(done: subprocess.CompletedProcess) -> str:
        """Return the error text of a command, or its exit code if it printed nothing."""
        return (done.stderr or done.stdout).strip() or f"exit {done.returncode}"

    @classmethod
    def _check(cls, *command: str) -> None:
        """Run a command. If it fails, raise RuntimeError with its message."""
        done = cls._run(*command)
        if done.returncode != 0:
            raise RuntimeError(f"{command[0]}: {cls._message(done)}")

    @classmethod
    def _loaded(cls, label: str) -> bool:
        return cls._run("launchctl", "print", f"gui/{os.getuid()}/{label}").returncode == 0

    def agent_off(self, label: str) -> None:
        """Disable the LaunchAgent, then unload it. A label that is not loaded is fine."""
        domain = f"gui/{os.getuid()}/{label}"
        self._check("launchctl", "disable", domain)
        self._run("launchctl", "bootout", domain)
        deadline = time.monotonic() + AGENT_STOP_SECONDS
        while self._loaded(label):
            if time.monotonic() > deadline:
                raise RuntimeError(f"{label} is still loaded after {AGENT_STOP_SECONDS} seconds")
            time.sleep(0.2)

    def agent_on(self, label: str) -> None:
        """Enable the LaunchAgent, then load it. A label that is loaded already is fine.

        If the label has no plist on this Mac, do nothing. A member can have a
        label that is on the other Mac only.
        """
        plist = self.agent_plist(label)
        if plist is None:
            return
        self._check("launchctl", "enable", f"gui/{os.getuid()}/{label}")
        done = self._run("launchctl", "bootstrap", f"gui/{os.getuid()}", str(plist))
        if done.returncode != 0 and not self._loaded(label):
            raise RuntimeError(f"launchctl: {self._message(done)}")

    def select_profile(self, name: str) -> None:
        cli = next((c for c in KARABINER_CLIS if os.access(c, os.X_OK)), KARABINER_CLIS[0])
        self._check(cli, "--select-profile", name)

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
        """Open the app in the background, so that the terminal keeps the focus."""
        self._check("open", "-g", str(Path(path).expanduser()))

    def stop_process(self, name: str) -> None:
        """Send SIGTERM to each process with this exact name. No match is fine."""
        done = self._run("pkill", "-TERM", "-x", name)
        if done.returncode > 1:
            raise RuntimeError(f"pkill: {done.stderr.strip()}")

    def run_stop(self, command: str) -> None:
        """Run the stop command of a program. A leading ~ in the first word is the home."""
        words = shlex.split(command)
        if not words:
            raise RuntimeError("the stop command is empty")
        words[0] = os.path.expanduser(words[0])
        done = self._run(*words)
        if done.returncode != 0:
            raise RuntimeError(f"{command}: {self._message(done)}")

    def run_action(self, command: str) -> None:
        """Run an action of a member in a shell. Alfred gives a short PATH, so add to it."""
        path = f"{Path.home()}/.local/bin:/opt/homebrew/bin:{os.environ.get('PATH', '/usr/bin:/bin')}"
        try:
            done = subprocess.run(["/bin/bash", "-c", command], capture_output=True, text=True,
                                  timeout=30, env={**os.environ, "PATH": path})
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(f"no result after {error.timeout:g} seconds") from error
        if done.returncode != 0:
            raise RuntimeError(self._message(done))

    def alfred_search(self, text: str) -> None:
        """Show Alfred with this text in its search field."""
        quoted = text.replace("\\", "\\\\").replace('"', '\\"')
        self._check("osascript", "-e", f'tell application id "{ALFRED_APP}" to search "{quoted}"')

    def alfred_run(self, bundle_id: str, trigger: str) -> None:
        """Start the Alfred workflow through its external trigger."""
        self._check("osascript", "-e", f'tell application id "{ALFRED_APP}" to run trigger '
                    f'"{trigger}" in workflow "{bundle_id}"')

    def copy(self, text: str) -> None:
        """Put the text on the clipboard."""
        subprocess.run(["pbcopy"], input=text, text=True, check=True)

    def reveal(self, path: str) -> None:
        """Show the path in Finder."""
        self._check("open", "-R", path)

    def member_image(self, name: str) -> str | None:
        """Return the image with this name in the icons directory, or None. This is a read."""
        image = ICONS_DIR / f"{name}.png"
        return str(image) if image.exists() else None

    def is_running(self, process: str) -> bool:
        """Return True if a process with this name runs. This is a read."""
        return self._run("pgrep", "-x", process).returncode == 0

    def alfred_icon(self, bundle_id: str) -> str | None:
        """Return the icon of the Alfred workflow with this bundle ID, or None. This is a read."""
        for info in ALFRED_WORKFLOWS.glob("*/info.plist"):
            try:
                with info.open("rb") as handle:
                    found = plistlib.load(handle).get("bundleid") == bundle_id
            except (OSError, plistlib.InvalidFileException):
                continue
            icon = info.parent / "icon.png"
            if found:
                return str(icon) if icon.exists() else None
        return None

    def alfred_keywords(self, bundle_id: str) -> list[str]:
        """Return the keywords of the Alfred workflow with this bundle ID. This is a read."""
        for info in ALFRED_WORKFLOWS.glob("*/info.plist"):
            try:
                with info.open("rb") as handle:
                    workflow = plistlib.load(handle)
            except (OSError, plistlib.InvalidFileException):
                continue
            if workflow.get("bundleid") != bundle_id:
                continue
            # A keyword can be a variable. The user value wins over the default value.
            values = {c.get("variable"): c.get("config", {}).get("default")
                      for c in workflow.get("userconfigurationconfig", [])}
            values.update(workflow.get("variables", {}))
            try:
                with (info.parent / "prefs.plist").open("rb") as handle:
                    values.update(plistlib.load(handle))
            except (OSError, plistlib.InvalidFileException):
                pass
            found: set[str] = set()
            for item in workflow.get("objects", []):
                keyword = item.get("config", {}).get("keyword")
                if not isinstance(keyword, str):
                    continue
                keyword = re.sub(r"\{var:(\w+)\}", lambda m: str(values.get(m[1]) or ""), keyword)
                if keyword and "{" not in keyword:
                    found.add(keyword)
            return sorted(found)
        return []

    def alfred_trigger(self, bundle_id: str, keyword: str) -> str | None:
        """Return the external trigger that does the same as this keyword, or None. This is a read.

        The keyword must take no text. A trigger does the same if it connects
        to the same objects of the workflow.
        """
        for info in ALFRED_WORKFLOWS.glob("*/info.plist"):
            try:
                with info.open("rb") as handle:
                    workflow = plistlib.load(handle)
            except (OSError, plistlib.InvalidFileException):
                continue
            if workflow.get("bundleid") == bundle_id:
                return same_trigger(workflow, keyword)
        return None

    def installed_agents(self) -> list[str]:
        """Return the label of each com.zaid.* plist in the user library."""
        plists = LAUNCH_AGENTS.glob(f"{OWN_PREFIX}*.plist")
        return sorted(p.name.removesuffix(".plist") for p in plists)

    def alfred_workflows(self) -> list[str]:
        """Return the bundle ID of each com.zaid.* workflow in the Alfred sync folder."""
        found: set[str] = set()
        for info in ALFRED_WORKFLOWS.glob("*/info.plist"):
            try:
                with info.open("rb") as handle:
                    bundle_id = plistlib.load(handle).get("bundleid", "")
            except (OSError, plistlib.InvalidFileException):
                continue
            if isinstance(bundle_id, str) and bundle_id.startswith(OWN_PREFIX):
                found.add(bundle_id)
        return sorted(found)

    def trash(self, path: str) -> bool:
        """Move the path to ~/.Trash. Never delete. Return False if the path does not exist.

        If the name exists in the Trash, add a number to the name.
        """
        source = Path(path).expanduser()
        if not source.is_absolute() or source in (Path.home(), Path("/")):
            raise RuntimeError(f"{path}: kit does not move this path to the Trash")
        if not source.exists() and not source.is_symlink():
            return False
        target = Path.home() / ".Trash" / source.name
        number = 1
        while target.exists() or target.is_symlink():
            number += 1
            target = target.with_name(f"{source.stem} {number}{source.suffix}")
        shutil.move(str(source), str(target))
        return True

    def git_mv(self, src: Path, dst: Path) -> None:
        """Move a tracked path with git mv. Make the parent directory of dst first."""
        if dst.exists() or dst.is_symlink():
            # git mv moves a directory into a directory that exists.
            raise RuntimeError(f"{dst} exists")
        dst.parent.mkdir(parents=True, exist_ok=True)
        self._check("git", "-C", str(src.parent), "mv", "--", str(src), str(dst))

    def forget_agent(self, label: str) -> None:
        """Enable the label, so that launchd keeps no disable record of it."""
        self._check("launchctl", "enable", f"gui/{os.getuid()}/{label}")

    def unmanaged(self, folder: str, managed: set[str]) -> list[str]:
        """Return each file under the home folder that is not in managed. This is a read.

        The folder and the managed files are paths from the home directory.
        """
        home = Path.home()
        found: list[str] = []
        for parent, _, files in os.walk(home / folder):
            for name in files:
                path = (Path(parent) / name).relative_to(home).as_posix()
                if name != ".DS_Store" and path not in managed:
                    found.append(path)
        return sorted(found)

    def tracked_files(self, repo: Path) -> list[str]:
        """Return each file that git tracks in the repository, as a path from its root."""
        done = self._run("git", "-C", str(repo), "ls-files", "-z")
        if done.returncode != 0:
            raise RuntimeError(f"git ls-files: {self._message(done)}")
        return [path for path in done.stdout.split("\0") if path]


def same_trigger(workflow: dict, keyword: str) -> str | None:
    """Return the ID of the external trigger that connects to the same objects as the keyword."""
    def targets(item: dict) -> set[str]:
        return {link["destinationuid"] for link in workflow["connections"].get(item["uid"], [])}

    objects = workflow["objects"]
    for item in objects:
        config = item.get("config", {})
        # The value 2 means that the keyword takes no text.
        if (item["type"] != "alfred.workflow.input.keyword" or config.get("keyword") != keyword
                or config.get("argumenttype") != 2):
            continue
        for other in objects:
            if (other["type"] == "alfred.workflow.trigger.external"
                    and targets(other) == targets(item) != set()):
                return other["config"]["triggerid"]
    return None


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
                ("stop", member.stop),
                ("process", member.processes),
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
            for command in member.stop:
                self._attempt(failures, member.name, self.system.run_stop, command)
            for process in member.processes:
                self._attempt(failures, member.name, self.system.stop_process, process)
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
            # kit remove keeps the flag of a member, so its hook stays off until chezmoi apply.
            for stale in self.state.stale({m.name for m in self.members}):
                self.state.set_on(stale)
            targets = [m for m in self.members if not m.core]
        else:
            targets = [member]
        targets = [m for m in targets if self._state_of(m) == "on"]
        failures: list[str] = []
        # A member that you stopped by name stays off, so its profile stays off.
        board = next((m for m in targets if m.karabiner), None)
        if board:
            self._attempt(failures, board.name, self.system.select_profile, MAIN_PROFILE)
        for target in targets:
            for label in target.agents:
                self._attempt(failures, target.name, self.system.agent_on, label)
            for app in target.apps:
                self._attempt(failures, target.name, self.system.open_app, app)
        return failures

    def rows(self) -> list[tuple[str, str, str, str]]:
        """Return one row for each member: name, state, kinds, about."""
        return [(m.name, self._state_of(m), self._kinds(m), m.about) for m in self.members]

    def check_removable(self, name: str, repo: Path) -> tuple[Member, list[tuple[str, str]]]:
        """Return the member and a plan: (entry, "move" | "moved" | "missing") for each file.

        "moved" means that an earlier kit remove moved the entry to the archive.
        If kit remove cannot start, raise UnknownMember or Refused. This check changes nothing.
        """
        if name == "kit":
            raise Refused("kit cannot remove itself")
        member = self._find(name)
        try:
            tracked = self.system.tracked_files(repo)
        except RuntimeError as error:
            raise Refused(str(error)) from error
        plan: list[tuple[str, str]] = []
        for entry in member.files:
            parts = PurePosixPath(entry).parts
            if not parts or PurePosixPath(entry).is_absolute() or {".", ".."} & set(parts):
                raise Refused(f"{entry}: the files entry must be a path in the repository")
            archived = f"{ARCHIVE}/{name}/{entry}"
            # .chezmoiremove is a template of glob patterns, so each line must be a plain path.
            for path in [entry] + [p for p in tracked if _covered(p, {entry, archived})]:
                if set(path) & GLOB_CHARACTERS:
                    raise Refused(f"{path}: .chezmoiremove cannot hold a path with * ? [ {{ or }}")
            here = (repo / entry).exists() or (repo / entry).is_symlink()
            moved = (repo / archived).exists() or (repo / archived).is_symlink()
            if here and moved:
                raise Refused(f"{archived} exists already")
            if here and not any(_covered(path, {entry}) for path in tracked):
                raise Refused(f"{entry}: git does not track it, so git mv cannot move it")
            plan.append((entry, "move" if here else "moved" if moved else "missing"))
        return member, plan

    def remove(self, name: str, repo: Path) -> Removal:
        """Remove a member. Return the lines to print and the leftover directories.

        The steps: stop the member, git mv its files to archive/kit/<name>/, add
        the target path of each tracked file to .chezmoiremove, move its deployed
        paths and its LaunchAgent plists to the Trash, forget its labels, and
        remove its table from the registry. Then find the lines in the
        repository that still name its paths, and the target directories that
        keep files that chezmoi does not own. Nothing is deleted. The member
        stays off. If git mv or git ls-files fails, stop and raise RemoveError:
        a second run finishes the work. If a later step fails, do the other
        steps, then raise RemoveError.
        """
        member, plan = self.check_removable(name, repo)
        failures = self.off(name)
        if failures:
            raise RemoveError([*failures, f"kit could not stop {name}, so it moved no file."])
        done: list[str] = []
        for entry, kind in plan:
            archived = f"{ARCHIVE}/{name}/{entry}"
            if kind == "moved":
                done.append(f"{entry} is already in {ARCHIVE}/{name}")
            elif kind == "missing":
                done.append(f"Skipped {entry}: it does not exist")
                continue
            if kind != "move":
                continue
            try:
                self.system.git_mv(repo / entry, repo / archived)
            except (RuntimeError, OSError) as error:
                raise RemoveError([
                    *done, f"git mv {entry}: {error}",
                    f"kit remove stopped here. {name} is now off. "
                    f"Run kit remove {name} again to finish the work.",
                ]) from error
            done.append(f"Moved {entry} to {archived}")
        if not member.files:
            done.append(f"{name} has no files in this repository. Its files are elsewhere.")
        failures = []
        entries = [entry for entry, kind in plan if kind != "missing"]
        try:
            tracked = self.system.tracked_files(repo)
        except RuntimeError as error:
            # Without the tracked files, kit cannot write .chezmoiremove. Keep the
            # registry table, so that a second run can finish the work.
            raise RemoveError([
                *done, f"{name}: git ls-files: {error}",
                f"kit remove stopped here. {name} is now off. "
                f"Run kit remove {name} again to finish the work.",
            ]) from error
        # One line for each tracked file. A directory line makes chezmoi delete
        # each file in the directory, also the files that chezmoi does not own.
        managed: dict[str, list[str]] = {}
        for entry in entries:
            prefix = f"{ARCHIVE}/{name}/"
            inside = [p.removeprefix(prefix) for p in tracked
                      if p.startswith(prefix) and _covered(p.removeprefix(prefix), {entry})]
            managed[entry] = [t for t in map(target_path, sorted(inside)) if t]
        targets = [target for entry in entries for target in managed[entry]]
        try:
            added = add_removals(repo / ".chezmoiremove", name, targets)
            if added:
                noun = "path" if len(added) == 1 else "paths"
                done.append(f"Added {len(added)} target {noun} to .chezmoiremove")
        except OSError as error:
            failures.append(f"{name}: .chezmoiremove: {error}")
        for path in member.deployed:
            try:
                if self.system.trash(path):
                    done.append(f"Moved {path} to the Trash")
            except (RuntimeError, OSError) as error:
                failures.append(f"{name}: trash({path}): {error}")
        for label in member.agents:
            # Without its plist, launchd cannot start the agent again at the next login.
            plist = self.system.agent_plist(label)
            try:
                if plist is not None and self.system.trash(str(plist)):
                    done.append(f"Moved {plist} to the Trash")
            except (RuntimeError, OSError) as error:
                failures.append(f"{name}: trash({plist}): {error}")
            before = len(failures)
            self._attempt(failures, name, self.system.forget_agent, label)
            if len(failures) == before:
                done.append(f"Removed the launchd disable record of {label}")
        registry = repo / REGISTRY_SOURCE
        try:
            registry.write_text(drop_member(registry.read_text(), name))
            done.append(f"Removed {name} from {REGISTRY_SOURCE}")
        except (OSError, ValueError) as error:
            failures.append(f"{name}: {REGISTRY_SOURCE}: {error}")
        homes = [path.removeprefix("~/") for path in member.deployed]
        # The home path of a directory entry. A line can name it with a glob, as in .chezmoiignore.
        folders = {entry: folder for entry in entries
                   if (folder := target_path(entry)) and (repo / ARCHIVE / name / entry).is_dir()}
        todo = [f"{path}:{number}: {line.strip()}" for path, number, line, _
                in scan(repo, tracked, entries + targets + homes + list(folders.values()))]
        leftovers: list[tuple[str, list[str]]] = []
        for entry, folder in folders.items():
            if files := self.system.unmanaged(folder, set(managed[entry])):
                leftovers.append((f"~/{folder}", files))
                todo.append(f"~/{folder} keeps files that chezmoi does not own. "
                            "Move them to the Trash if you do not need them.")
        # A program in ~/.local/bin is on the PATH, so a line can name it with no path.
        todo += [f"Search the repository for the command {t.removeprefix('.local/bin/')}. "
                 "kit finds only the lines with its path."
                 for t in targets if t.startswith(".local/bin/") and t.count("/") == 2]
        todo += [f"Delete the Alfred workflow {bundle_id} in Alfred" for bundle_id in member.alfred]
        todo += [f"Delete the key {key}" for key in member.keys]
        if todo:
            done += ["Fix each line below. Then run chezmoi apply and kit check.", *todo]
        else:
            done.append("Run chezmoi apply, then kit check.")
        if failures:
            raise RemoveError(done + failures)
        return Removal(done, leftovers)

    def clear_leftovers(self, name: str, paths: list[str]) -> list[str]:
        """Move each leftover directory that the user selected to the Trash. Return the lines.

        trash_refusal checks each path first. If a path is refused or a move
        fails, do the other paths, then raise RemoveError.
        """
        targets = {target for target in map(target_path, self._find(name).files) if target}
        done: list[str] = []
        failures: list[str] = []
        for path in paths:
            if reason := trash_refusal(path, Path.home(), targets):
                failures.append(f"{path}: {reason}, so kit did not move it to the Trash")
                continue
            try:
                if self.system.trash(path):
                    done.append(f"Moved {path} to the Trash")
            except (RuntimeError, OSError) as error:
                failures.append(f"{name}: trash({path}): {error}")
        if failures:
            raise RemoveError(done + failures)
        return done


def _walk(root: Path) -> list[str]:
    """Return each file under root as a path from root. Skip the SKIPPED_DIRS and Finder files."""
    found: list[str] = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIPPED_DIRS)
        found += [
            (Path(folder) / f).relative_to(root).as_posix()
            for f in sorted(files)
            if f != ".DS_Store"
        ]
    return found


def _covered(path: str, entries: set[str]) -> bool:
    """Tell if a files entry is the path, or a directory that holds it."""
    return any(path == e or path.startswith(e.rstrip("/") + "/") for e in entries)


def _hook_name(path: str) -> str:
    """Return the hook name of a script path: the file name without executable_, .tmpl and .sh."""
    name = path.rsplit("/", 1)[-1].removeprefix("executable_")
    return name.removesuffix(".tmpl").removesuffix(".sh")


def check_repo(members: list[Member], repo: Path) -> list[str]:
    """Return one line for each problem in the repository.

    A problem is a program that no member lists, a path that two members hold,
    a files entry that does not exist, a hook script with a guard line that
    does not name its member, or a line that names a path that is now only
    under archive/kit/. paths.scan gives the matching rule of the last one.
    """
    agents = {label for m in members for label in m.agents}
    hooks = {hook for m in members for hook in m.hooks}
    entries = {entry for m in members for entry in m.files}
    problems: list[str] = []
    for number, first in enumerate(members):
        for second in members[number + 1:]:
            for a in first.files:
                for b in second.files:
                    if _covered(b, {a}) or _covered(a, {b}):
                        inner = b if _covered(b, {a}) else a
                        problems.append(
                            f"{inner}: the members {first.name} and {second.name} both hold it"
                        )
    paths = _walk(repo)
    for path in paths:
        name = path.rsplit("/", 1)[-1]
        if name.startswith(OWN_PREFIX) and ".plist" in name:
            label = name.split(".plist", 1)[0]
            if label not in agents:
                problems.append(f"{path}: no member has the agent {label}")
    settings = repo / CLAUDE_SETTINGS
    text = settings.read_text() if settings.exists() else ""
    named = set(re.findall(r"\.claude/hooks/([\w.-]+?)\.sh\b", text))
    for path in paths:
        if path.startswith("dot_claude/hooks/"):
            hook = _hook_name(path)
            if hook in named and hook not in hooks:
                problems.append(f"{path}: no member has the hook {hook}")
    mods = sorted({"/".join(p.split("/")[:3]) for p in paths
                   if p.startswith("dot_claude/mods/") and p.count("/") >= 3})
    problems += [f"{mod}: no member has this mod" for mod in mods if not _covered(mod, entries)]
    for path in paths:
        program = path.startswith(("dot_local/bin/", "dot_local/shims/")) \
            and not path.startswith("dot_local/bin/tests/")
        swift = path.startswith("dot_config/") and path.endswith(".swift")
        if (program or swift) and not _covered(path, entries):
            problems.append(f"{path}: no member has this file")
    for member in members:
        for entry in member.files:
            if not (repo / entry).exists():
                problems.append(f"{member.name}: the file {entry} does not exist")
        # kit-is-off reads the flag of the member, so the guard line must give the member name.
        guard = re.compile(r'kit-is-off"\s+(--core\s+)?' + re.escape(member.name) + r"(?![\w-])")
        for entry in member.files:
            script = repo / entry
            if _hook_name(entry) in member.hooks and script.is_file() \
                    and not guard.search(script.read_text(errors="replace")):
                problems.append(f"{entry}: the kit guard line does not name the member {member.name}")
    owners = {}
    for top, name in archived_paths(repo).items():
        owners[top] = name
        if target := target_path(top):
            owners.setdefault(target, name)
    for path, number, _, found in scan(repo, paths, list(owners)):
        problems.append(f"{path}:{number}: {found} is only in {ARCHIVE}/{owners[found]}")
    return problems


def check_mac(members: list[Member], system: System) -> list[str]:
    """Return one line for each agent and Alfred workflow on this Mac that no member lists."""
    agents = {label for m in members for label in m.agents}
    workflows = {bundle_id for m in members for bundle_id in m.alfred}
    problems = [
        f"~/Library/LaunchAgents/{label}.plist: no member has the agent {label}"
        for label in system.installed_agents()
        if label not in agents
    ]
    problems += [
        f"Alfred workflow {bundle_id}: no member has it"
        for bundle_id in system.alfred_workflows()
        if bundle_id not in workflows
    ]
    return problems


def source_dir() -> Path:
    """Return the chezmoi source directory. Prefer the tree that holds this file."""
    tree = Path(__file__).resolve().parents[2]
    return tree if (tree / ".chezmoiignore").exists() else CHEZMOI_SOURCE


def print_rows(rows: list[tuple[str, str, str, str]]) -> None:
    widths = [max(len(row[i]) for row in rows) for i in range(3)] if rows else [0, 0, 0]
    for name, state, kinds, about in rows:
        print(f"{name:<{widths[0]}}  {state:<{widths[1]}}  {kinds:<{widths[2]}}  {about}")


def _answer(ask: typing.Callable[[str], str], prompt: str) -> str:
    """Ask the user. At the end of the input, the answer is empty."""
    try:
        return ask(prompt).strip()
    except EOFError:
        return ""


def parse_selection(text: str, count: int) -> list[int] | None:
    """Return the numbers that the user selected, from 1 to count, or None if the text is wrong.

    An empty text selects nothing. "all" selects each number.
    """
    if text.lower() == "all":
        return list(range(1, count + 1))
    words = text.split()
    if not all(word.isascii() and word.isdigit() and 1 <= int(word) <= count for word in words):
        return None
    return sorted({int(word) for word in words})


def offer_leftovers(kit: Kit, name: str, leftovers: list[tuple[str, list[str]]],
                    ask: typing.Callable[[str], str]) -> int:
    """Let the user select leftover directories, confirm, then move them to the Trash."""
    print("These directories keep files that chezmoi does not own:")
    for number, (path, files) in enumerate(leftovers, 1):
        names = [file.removeprefix(path.removeprefix("~/") + "/") for file in files]
        shown = ", ".join(names[:5]) + (", ..." if len(names) > 5 else "")
        print(f"{number}. {path}: {len(names)} {'file' if len(names) == 1 else 'files'}: {shown}")
    chosen = parse_selection(_answer(ask, SELECT_PROMPT), len(leftovers))
    if chosen is None:
        print("kit: the selection is not valid, so nothing was selected")
    if not chosen:
        return 0
    paths = [leftovers[number - 1][0] for number in chosen]
    print("\n".join(paths))
    answer = _answer(ask, f"Move these {len(paths)} directories to the Trash? [y/N] ")
    if answer.lower() not in ("y", "yes"):
        print("kit: no directory was moved to the Trash")
        return 0
    try:
        print("\n".join(kit.clear_leftovers(name, paths)))
    except RemoveError as error:
        print("\n".join(error.lines), file=sys.stderr)
        return 1
    return 0


def run_remove(kit: Kit, name: str, repo: Path, yes: bool,
               ask: typing.Callable[[str], str] = input, tty: bool = False) -> int:
    """Check the name, ask the user unless yes is true, then remove the member.

    Then offer the leftover directories for the Trash. yes never selects
    them: with yes and no terminal, kit only prints them.
    """
    try:
        kit.check_removable(name, repo)
    except (UnknownMember, Refused) as error:
        print(f"kit: {error}", file=sys.stderr)
        return 2
    if not yes and _answer(ask, f"Remove {name}? [y/N] ").lower() not in ("y", "yes"):
        print("kit: nothing changed", file=sys.stderr)
        return 1
    try:
        removal = kit.remove(name, repo)
    except RemoveError as error:
        print("\n".join(error.lines), file=sys.stderr)
        return 1
    print("\n".join(removal.lines))
    if not removal.leftovers or (yes and not tty):
        return 0
    return offer_leftovers(kit, name, removal.leftovers, ask)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kit", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("ls", help="list the members, their state, and their kinds")
    commands.add_parser("use", help="list the programs that you can start, and how")
    commands.add_parser("check", help="find programs that no member lists")
    for command, text in (("off", "stop all members but core, or one member"),
                          ("on", "start all members, or one member")):
        commands.add_parser(command, help=text).add_argument("name", nargs="?")
    commands.add_parser("alfred", help="print the rows of the Alfred list").add_argument(
        "query", nargs="?", default="")
    commands.add_parser("do", help="run a row of the Alfred list").add_argument("row")
    remove = commands.add_parser("remove", help="stop a member and move its files away")
    remove.add_argument("name")
    remove.add_argument("--yes", action="store_true", help="do not ask before the removal")
    args = parser.parse_args(argv)
    # remove edits the registry in the source directory, so it reads that registry.
    repo = source_dir()
    registry = repo / REGISTRY_SOURCE if args.command == "remove" else REGISTRY
    try:
        members = load_registry(registry)
    except RegistryError as error:
        print(f"kit: bad registry: {error}", file=sys.stderr)
        return 2
    kit = Kit(members, State(STATE_DIR), System())
    if args.command == "remove":
        return run_remove(kit, args.name, repo, args.yes, input, sys.stdin.isatty())
    if args.command == "ls":
        print_rows(kit.rows())
        return 0
    if args.command == "use":
        print_rows([(member.name, state, how, member.about)
                    for member, state, how, _ in alfred.uses(kit, kit.system)])
        return 0
    if args.command == "alfred":
        print(json.dumps(alfred.items(kit, args.query, kit.system, repo)))
        return 0
    if args.command == "do":
        failures = alfred.do(kit, args.row, repo)
        if failures:
            print("\n".join(failures))
        return 1 if failures else 0
    if args.command == "check":
        print(f"kit check: registry {registry}, repository {repo}", file=sys.stderr)
        problems = check_repo(members, repo) + check_mac(members, kit.system)
        for problem in problems:
            print(problem)
        return 1 if problems else 0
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

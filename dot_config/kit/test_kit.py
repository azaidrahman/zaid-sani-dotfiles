"""Tests for kit. The tests use a fake System, so they never touch the Mac."""
from pathlib import Path

import pytest

import kit


class FakeSystem:
    """Record each call. Raise RuntimeError for each method in `fail`."""

    def __init__(self, plists: set[str] | None = None, fail: set[str] | None = None):
        self.plists = plists or set()
        self.fail = fail or set()
        self.calls: list[tuple] = []

    def _call(self, method: str, *args):
        self.calls.append((method, *args))
        if method in self.fail:
            raise RuntimeError(f"{method} failed")

    def agent_plist(self, label):
        # A read, not an action, so it leaves no record in `calls`.
        return Path(f"/fake/{label}.plist") if label in self.plists else None

    def agent_off(self, label):
        self._call("agent_off", label)

    def agent_on(self, label):
        self._call("agent_on", label)

    def select_profile(self, name):
        self._call("select_profile", name)

    def km_group(self, enabled):
        self._call("km_group", enabled)

    def quit_app(self, path):
        self._call("quit_app", path)

    def open_app(self, path):
        self._call("open_app", path)

    def stop_process(self, name):
        self._call("stop_process", name)

    def run_stop(self, command):
        self._call("run_stop", command)


def test_a_bad_registry_names_the_member_and_the_field(tmp_path):
    # Table: (toml text or None for a missing file, text that the error must hold)
    cases = [
        ('[[member]]\nname="a"\nabout="x"\n[[member]]\nname="a"\nabout="y"\n', "duplicate"),
        ('[[member]]\nname="a"\nabout="x"\nagent=["l"]\n', "unknown field 'agent'"),
        ('[[member]]\nname="a"\n', "missing field 'about'"),
        ('[[member]]\nname="a"\nabout="x"\nagents="x"\n', "'agents'.*must be"),
        ('[[member]]\nname="a"\nabout=5\n', "'about'.*must be"),
        ('[[member]]\nname="Bad_Name"\nabout="x"\n', "lowercase"),
        ("[[member\n", "invalid TOML"),
        (None, "cannot read"),
    ]
    for text, want in cases:
        path = tmp_path / "r.toml"
        path.unlink(missing_ok=True)
        if text is not None:
            path.write_text(text)
        with pytest.raises(kit.RegistryError, match=want):
            kit.load_registry(path)


def test_ls_shows_the_state_and_the_kinds(tmp_path):
    members = [
        kit.Member("punch", "Timebox", agents=["com.zaid.punch"], alfred=["com.zaid.punch"]),
        kit.Member("ssh-agent", "Agent", agents=["com.zaid.ssh-agent"], core=True),
        kit.Member("gone", "Not here", agents=["com.zaid.gone"]),
        kit.Member("awake", "Keep awake", files=["dot_local/bin/executable_awake"]),
    ]
    state = kit.State(tmp_path)
    state.set_off(None)
    k = kit.Kit(members, state, FakeSystem(plists={"com.zaid.punch", "com.zaid.ssh-agent"}))
    assert [(r[0], r[1], r[2]) for r in k.rows()] == [
        ("punch", "off", "agent,alfred"),
        ("ssh-agent", "on", "agent"),      # core: the global file skips it
        ("gone", "absent", "agent"),
        ("awake", "off", "script"),
    ]


MEMBERS = [
    kit.Member("gamekeys", "Game keys", agents=["com.zaid.gamekeys"],
               apps=["~/Applications/gamekeys.app"]),
    kit.Member("timer", "Timer HUD", processes=["timer-hud"]),
    kit.Member("karabiner", "Keys", karabiner=True),
    kit.Member("keyboard-maestro", "Macros", keyboard_maestro=True),
    kit.Member("ssh-agent", "Agent", agents=["com.zaid.ssh-agent"], core=True),
    kit.Member("gone", "Not here", agents=["com.zaid.gone"]),
]
HERE = {"com.zaid.gamekeys", "com.zaid.ssh-agent"}


def test_off_stops_all_but_core_and_selects_the_profile_last(tmp_path):
    sys_ = FakeSystem(plists=HERE)
    focus = kit.Member("focus", "Focus", apps=["~/Applications/Focus.app"],
                       stop=["~/.local/bin/focus stop"], processes=["focus-hud"])
    k = kit.Kit(MEMBERS + [focus], kit.State(tmp_path), sys_)
    assert k.off() == []
    assert sys_.calls == [
        ("agent_off", "com.zaid.gamekeys"),
        ("quit_app", "~/Applications/gamekeys.app"),
        ("stop_process", "timer-hud"),
        ("quit_app", "~/Applications/Focus.app"),
        ("run_stop", "~/.local/bin/focus stop"),   # after the apps, before the processes
        ("stop_process", "focus-hud"),
        ("km_group", False),
        ("select_profile", "Kit off"),
    ]
    # A second off gives the same calls and no failure.
    assert k.off() == []


def test_on_starts_all_but_a_member_that_is_off_alone(tmp_path):
    sys_ = FakeSystem(plists=HERE)
    state = kit.State(tmp_path)
    k = kit.Kit(MEMBERS, state, sys_)
    k.off(); k.off("gamekeys"); sys_.calls.clear()
    files = sorted(tmp_path.rglob("*"))
    # While kit is off for all, one member that is not core cannot start.
    assert k.on("gamekeys") == ["kit is off for all members. Run: kit on"]
    assert sorted(tmp_path.rglob("*")) == files and sys_.calls == []
    assert k.on() == []
    assert sys_.calls == [("select_profile", "Zaid"), ("km_group", True)]
    assert k.on("gamekeys") == []
    assert sys_.calls[2:] == [
        ("agent_on", "com.zaid.gamekeys"),
        ("open_app", "~/Applications/gamekeys.app"),
    ]


def test_one_member_and_the_core_rule(tmp_path):
    sys_ = FakeSystem(plists=HERE)
    k = kit.Kit(MEMBERS, kit.State(tmp_path), sys_)
    assert k.off("ssh-agent") == []          # a core member stops by name
    assert sys_.calls == [("agent_off", "com.zaid.ssh-agent")]
    with pytest.raises(kit.UnknownMember, match="punhc"):
        k.off("punhc")
    assert sys_.calls == [("agent_off", "com.zaid.ssh-agent")]
    assert [p.name for p in tmp_path.rglob("*") if p.is_file()] == ["ssh-agent"]


def test_a_failure_does_not_stop_the_other_members(tmp_path):
    sys_ = FakeSystem(plists=HERE, fail={"km_group"})
    state = kit.State(tmp_path)
    failures = kit.Kit(MEMBERS, state, sys_).off()
    assert len(failures) == 1 and "keyboard-maestro" in failures[0]
    assert ("select_profile", "Kit off") in sys_.calls
    assert state.is_off(MEMBERS[0])


def test_check_repo_names_each_program_that_no_member_has(tmp_path):
    # Each repository has these files. Members cover them, or check_repo ignores them.
    base = {
        "dot_config/b/com.zaid.b.plist.tmpl": "",
        "dot_config/b/src/b.swift": "",
        "dot_local/bin/executable_b": "",
        "dot_local/bin/tests/test-b.sh": "",
        "dot_claude/hooks/executable_c.sh": "",
        ".chezmoitemplates/claude-settings-stable.json":
            '{"command": "bash ~/.claude/hooks/c.sh"} {"command": "bash ~/.claude/hooks/h.sh"}',
        "archive/com.zaid.old.plist": "",
        "dot_config/b/archive/old.swift": "",
        ".worktrees/w/dot_local/bin/executable_w": "",
        "docs/com.zaid.doc.plist": "",
    }
    covering = [
        kit.Member("b", "B", agents=["com.zaid.b"],
                   files=["dot_config/b", "dot_local/bin/executable_b"]),
        kit.Member("c", "C", hooks=["c"]),
    ]
    # Table: (extra file, extra member, the file that the one problem names)
    cases = [
        ("private_Library/LaunchAgents/com.zaid.x.plist.tmpl", None, "com.zaid.x.plist.tmpl"),
        ("dot_claude/hooks/executable_h.sh", None, "executable_h.sh"),
        ("dot_local/bin/executable_tool", None, "executable_tool"),
        ("dot_config/app/src/main.swift", None, "main.swift"),
        (None, kit.Member("d", "D", files=["dot_local/bin/executable_gone"]), "executable_gone"),
        (None, kit.Member("e", "E", files=["dot_config/b/src/b.swift"]),
         "dot_config/b/src/b.swift: the members b and e both hold it"),
        ("dot_local/shims/executable_op", None, "executable_op"),
        ("dot_claude/mods/m/README.md", None, "dot_claude/mods/m:"),
    ]
    for number, (extra, member, want) in enumerate(cases):
        repo = tmp_path / str(number)
        for path, text in [*base.items(), *([(extra, "")] if extra else [])]:
            (repo / path).parent.mkdir(parents=True, exist_ok=True)
            (repo / path).write_text(text)
        problems = kit.check_repo(covering + ([member] if member else []), repo)
        assert len(problems) == 1 and want in problems[0], (want, problems)


def test_check_mac_names_each_agent_and_workflow_that_no_member_has():
    class Mac(FakeSystem):
        def installed_agents(self):
            return ["com.zaid.punch", "com.zaid.new"]

        def alfred_workflows(self):
            return ["com.zaid.punch", "com.zaid.other"]

    members = [kit.Member("punch", "Timebox", agents=["com.zaid.punch"],
                          alfred=["com.zaid.punch"])]
    problems = kit.check_mac(members, Mac())
    assert len(problems) == 2
    assert "com.zaid.new" in problems[0] and "com.zaid.other" in problems[1]


def test_each_custom_program_in_the_repository_is_a_member():
    repo = Path(__file__).resolve().parents[2]
    members = kit.load_registry(repo / "dot_config/kit/registry.toml")
    assert kit.check_repo(members, repo) == []

"""Tests for kit. The tests use a fake System, so they never touch the Mac."""
from pathlib import Path

import pytest

import alfred
import kit


class FakeSystem:
    """Record each call. Raise RuntimeError for each method in `fail`."""

    def __init__(self, plists: set[str] | None = None, fail: set[str] | None = None,
                 repo: Path | None = None):
        self.plists = plists or set()
        self.fail = fail or set()
        self.repo = repo
        self.loose: dict[str, list[str]] = {}   # home folder -> files that chezmoi does not own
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

    def quit_app(self, path):
        self._call("quit_app", path)

    def open_app(self, path):
        self._call("open_app", path)

    def stop_process(self, name):
        self._call("stop_process", name)

    def run_stop(self, command):
        self._call("run_stop", command)

    def run_action(self, command):
        self._call("run_action", command)

    def alfred_keywords(self, bundle_id):
        return ["gm"]

    def alfred_trigger(self, bundle_id, keyword):
        return "go" if bundle_id == "com.zaid.shot" else None

    def alfred_run(self, bundle_id, trigger):
        self._call("alfred_run", bundle_id, trigger)

    def copy(self, text):
        self._call("copy", text)

    def is_running(self, process):
        return False

    def alfred_icon(self, bundle_id):
        return "/workflows/game/icon.png"

    def member_image(self, name):
        return f"/icons/{name}.png" if name in ("own", "default") else None

    def alfred_search(self, text):
        self._call("alfred_search", text)

    def reveal(self, path):
        self._call("reveal", path)

    def git_mv(self, src, dst):
        self._call("git_mv", src.relative_to(self.repo).as_posix(),
                   dst.relative_to(self.repo).as_posix())
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)

    def trash(self, path):
        self._call("trash", path)
        return True

    def forget_agent(self, label):
        self._call("forget_agent", label)

    def unmanaged(self, folder, managed):
        # A read, not an action.
        return [path for path in self.loose.get(folder, []) if path not in managed]

    def tracked_files(self, repo):
        # A read, not an action. Each file in the small repository is tracked.
        return [p.relative_to(repo).as_posix() for p in sorted(repo.rglob("*")) if p.is_file()]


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
        kit.Member("ytm", "Music", alfred=["com.zaid.ytm"], stop=["~/.local/bin/ytm-focus stop"]),
    ]
    state = kit.State(tmp_path)
    state.set_off(None)
    k = kit.Kit(members, state, FakeSystem(plists={"com.zaid.punch", "com.zaid.ssh-agent"}))
    assert [(r[0], r[1], r[2]) for r in k.rows()] == [
        ("punch", "off", "agent,alfred"),
        ("ssh-agent", "on", "agent"),      # core: the global file skips it
        ("gone", "absent", "agent"),
        ("awake", "off", "script"),
        ("ytm", "off", "stop,alfred"),
    ]


MEMBERS = [
    kit.Member("gamekeys", "Game keys", agents=["com.zaid.gamekeys"],
               apps=["~/Applications/gamekeys.app"]),
    kit.Member("timer", "Timer HUD", processes=["timer-hud"]),
    kit.Member("karabiner", "Keys", karabiner=True),
    # kit never changes Keyboard Maestro, so off and on make no call for this member.
    kit.Member("keyboard-maestro", "Macros",
               files=["dot_config/keyboardmaestro/exact_macros/a.kmmacros"]),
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
        ("select_profile", "Kit off"),
    ]
    # A second off gives the same calls and no failure.
    assert k.off() == []


def test_on_starts_all_but_a_member_that_is_off_alone(tmp_path):
    sys_ = FakeSystem(plists=HERE)
    state = kit.State(tmp_path)
    k = kit.Kit(MEMBERS, state, sys_)
    k.off(); sys_.calls.clear()
    files = sorted(tmp_path.rglob("*"))
    # While kit is off for all, one member that is not core cannot start.
    assert k.on("gamekeys") == ["kit is off for all members. Run: kit on"]
    assert sorted(tmp_path.rglob("*")) == files and sys_.calls == []
    # A core member does not read the global file, so it starts.
    assert k.on("ssh-agent") == []
    assert sys_.calls == [("agent_on", "com.zaid.ssh-agent")]
    sys_.calls.clear()
    # The keys come back first, before the agents start.
    assert k.on() == []
    assert sys_.calls == [
        ("select_profile", "Zaid"),
        ("agent_on", "com.zaid.gamekeys"),
        ("open_app", "~/Applications/gamekeys.app"),
    ]
    k.off(); k.off("gamekeys"); k.off("karabiner"); sys_.calls.clear()
    state.set_off("removed")                 # the flag of a member that kit remove removed
    assert k.on() == []
    # The members gamekeys and karabiner are off by name, so they stay off.
    assert sys_.calls == []
    # A global on deletes the stale flag, and keeps the flag of a member.
    assert sorted(f.name for f in (tmp_path / "off.d").iterdir()) == ["gamekeys", "karabiner"]
    assert k.on("gamekeys") == []
    assert sys_.calls == [
        ("agent_on", "com.zaid.gamekeys"),
        ("open_app", "~/Applications/gamekeys.app"),
    ]
    assert k.on("karabiner") == []
    assert sys_.calls[2:] == [("select_profile", "Zaid")]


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
    sys_ = FakeSystem(plists=HERE, fail={"quit_app"})
    state = kit.State(tmp_path)
    failures = kit.Kit(MEMBERS, state, sys_).off()
    assert len(failures) == 1 and failures[0].startswith("gamekeys: quit_app(")
    assert ("select_profile", "Kit off") in sys_.calls
    assert state.is_off(MEMBERS[0])


def test_check_repo_names_each_program_that_no_member_has(tmp_path):
    # Each repository has these files. Members cover them, or check_repo ignores them.
    base = {
        "dot_config/b/com.zaid.b.plist.tmpl": "",
        "dot_config/b/src/b.swift": "",
        "dot_local/bin/executable_b": "",
        "dot_local/bin/tests/test-b.sh": "",
        # The guard of a core hook has --core. The guard still names the member.
        "dot_claude/hooks/executable_c.sh":
            'if "$HOME/.local/bin/kit-is-off" --core c 2>/dev/null; then exit 0; fi\n',
        ".chezmoitemplates/claude-settings-stable.json":
            '{"command": "bash ~/.claude/hooks/c.sh"} {"command": "bash ~/.claude/hooks/h.sh"}',
        "archive/com.zaid.old.plist": "",
        "dot_config/b/archive/old.swift": "",
        ".worktrees/w/dot_local/bin/executable_w": "",
        "docs/com.zaid.doc.plist": "",
        "dot_config/k/keys.yaml": "- z | sh:~/.local/bin/z\n",
    }
    covering = [
        kit.Member("b", "B", agents=["com.zaid.b"],
                   files=["dot_config/b", "dot_local/bin/executable_b"]),
        kit.Member("c", "C", hooks=["c"], files=["dot_claude/hooks/executable_c.sh"]),
    ]
    # Table: (extra file, extra member, the file that the one problem names)
    cases = [
        ("private_Library/LaunchAgents/com.zaid.x.plist.tmpl", None, "com.zaid.x.plist.tmpl"),
        ("dot_claude/hooks/executable_h.sh", None, "executable_h.sh"),
        ("dot_claude/hooks/executable_h.sh",
         kit.Member("h", "H", hooks=["h"], files=["dot_claude/hooks/executable_h.sh"]),
         "executable_h.sh: the kit guard line does not name the member h"),
        ("dot_local/bin/executable_tool", None, "executable_tool"),
        ("dot_config/app/src/main.swift", None, "main.swift"),
        (None, kit.Member("d", "D", files=["dot_local/bin/executable_gone"]), "executable_gone"),
        (None, kit.Member("e", "E", files=["dot_config/b/src/b.swift"]),
         "dot_config/b/src/b.swift: the members b and e both hold it"),
        ("dot_local/shims/executable_op", None, "executable_op"),
        ("dot_claude/mods/m/README.md", None, "dot_claude/mods/m:"),
        # Rule 6: a line names a path that is now only under archive/kit/.
        ("archive/kit/z/dot_local/bin/executable_z", None, "dot_config/k/keys.yaml:1:"),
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


def test_target_path():
    cases = [
        ("dot_config/punch", ".config/punch"),
        ("dot_local/bin/executable_punch-panel", ".local/bin/punch-panel"),
        ("private_Library/LaunchAgents/com.zaid.x.plist.tmpl", "Library/LaunchAgents/com.zaid.x.plist"),
        ("dot_config/private_karabiner/src/a.swift", ".config/karabiner/src/a.swift"),
        ("run_onchange_install-punch-agent.sh.tmpl", ""),
    ]
    assert [kit.target_path(s) for s, _ in cases] == [t for _, t in cases]


def make_repo(repo: Path, files: dict[str, str]) -> None:
    for path, text in files.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)


def test_remove_archives_the_files_and_lists_what_stays(tmp_path, monkeypatch, capsys):
    # A small repository: a registry with the members "demo" and "keep",
    # the files of demo (a directory with two files and one program), a
    # settings template that names "demo", and an empty .chezmoiremove.
    repo = tmp_path / "repo"
    registry = (
        '# The members.\n\n# --- Programs\n\n'
        '# This comment belongs to demo.\n'
        '[[member]]\nname = "demo"\nabout = "Demo"\nagents = ["com.zaid.demo"]\n'
        'alfred = ["com.zaid.demo"]\nkeys = ["l1 d"]\n'
        'deployed = ["~/Library/LaunchAgents/com.zaid.demo.plist"]\n'
        'files = ["dot_config/demo", "dot_local/bin/executable_demo"]\n\n'
        '[[member]]\nname = "keep"\nabout = "Keep"\n'
    )
    make_repo(repo, {
        "dot_config/kit/registry.toml": registry,
        "dot_config/demo/a.py": "",
        "dot_config/demo/private_b.txt": "",
        "dot_local/bin/executable_demo": "#!/bin/sh\n",
        ".chezmoitemplates/claude-settings-stable.json": '{"command": "~/.local/bin/demo"}\n',
        ".chezmoiremove": "",
        ".chezmoiignore": ".config/demo/**/*.log\n",
    })
    sys_ = FakeSystem(plists={"com.zaid.demo"}, repo=repo)
    sys_.loose = {".config/demo": [".config/demo/a.py", ".config/demo/token"]}
    monkeypatch.setattr(kit, "source_dir", lambda: repo)
    monkeypatch.setattr(kit, "System", lambda: sys_)
    monkeypatch.setattr(kit, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr("builtins.input", lambda prompt: "")

    def snapshot():
        return {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}

    before = snapshot()
    assert kit.main(["remove", "kit"]) == 2      # kit cannot remove itself
    assert kit.main(["remove", "demx"]) == 2     # an unknown name
    assert kit.main(["remove", "demo"]) == 1     # an empty answer means No
    # .chezmoiremove is a template of glob patterns.
    glob = kit.Kit([kit.Member("g", "G", files=["dot_config/a*"])], kit.State(tmp_path), sys_)
    with pytest.raises(kit.Refused, match="dot_config/a"):
        glob.check_removable("g", repo)
    assert snapshot() == before and sys_.calls == []
    capsys.readouterr()

    answers = iter(["y", ""])                    # remove demo, then Enter selects no directory
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    assert kit.main(["remove", "demo"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert "1. ~/.config/demo: 1 file: token" in lines
    assert ("git_mv", "dot_local/bin/executable_demo",
            "archive/kit/demo/dot_local/bin/executable_demo") in sys_.calls
    assert ("trash", "~/Library/LaunchAgents/com.zaid.demo.plist") in sys_.calls
    # One line for each tracked file, and no line for the directory.
    assert (repo / ".chezmoiremove").read_text() == (
        "# kit remove demo\n.config/demo/a.py\n.config/demo/b.txt\n.local/bin/demo\n"
    )
    assert ("~/.config/demo keeps files that chezmoi does not own. "
            "Move them to the Trash if you do not need them.") in lines
    assert [m.name for m in kit.load_registry(repo / "dot_config/kit/registry.toml")] == ["keep"]
    # The edit keeps the other comments and the blank lines between the tables.
    assert (repo / "dot_config/kit/registry.toml").read_text() == (
        '# The members.\n\n# --- Programs\n\n[[member]]\nname = "keep"\nabout = "Keep"\n'
    )
    assert any("claude-settings-stable.json:" in line for line in lines)
    assert ".chezmoiignore:1: .config/demo/**/*.log" in lines   # names the directory only
    assert not any(line.startswith((".chezmoiremove", "dot_config/kit/")) for line in lines)
    assert "Delete the Alfred workflow com.zaid.demo in Alfred" in lines
    assert "Delete the key l1 d" in lines
    assert any(line.startswith("Search the repository for the command demo.") for line in lines)
    assert sys_.calls[0] == ("agent_off", "com.zaid.demo")
    # The plist goes to the Trash before launchd forgets the label.
    assert sys_.calls[-2:] == [("trash", "/fake/com.zaid.demo.plist"),
                               ("forget_agent", "com.zaid.demo")]
    # The member stays off until chezmoi apply removes its hook and its keys.
    assert (tmp_path / "state/off.d/demo").exists()


def test_remove_continues_after_a_part_failure(tmp_path):
    repo = tmp_path / "repo"
    make_repo(repo, {
        "dot_config/kit/registry.toml":
            '[[member]]\nname = "demo"\nabout = "Demo"\n'
            'files = ["dot_local/bin/executable_a", "dot_config/demo"]\n',
        "dot_local/bin/executable_a": "",
        "dot_config/demo/x.py": "",
        ".chezmoiremove": "",
    })
    sys_ = FakeSystem(repo=repo)
    moves = []

    def git_mv(src, dst):
        moves.append(src)
        if len(moves) == 2:
            raise RuntimeError("disk full")
        FakeSystem.git_mv(sys_, src, dst)

    lists = []

    def tracked_files(root):
        lists.append(root)
        if len(lists) == 3:      # the second run, after its git mv
            raise RuntimeError("index.lock exists")
        return FakeSystem.tracked_files(sys_, root)

    sys_.git_mv = git_mv
    sys_.tracked_files = tracked_files
    registry = repo / "dot_config/kit/registry.toml"
    members = kit.load_registry(registry)
    k = kit.Kit(members, kit.State(tmp_path / "state"), sys_)
    # The first run stops at git mv, the second run stops at git ls-files.
    for failure in ("disk full", "index.lock exists"):
        with pytest.raises(kit.RemoveError) as error:
            k.remove("demo", repo)
        assert failure in error.value.lines[-2]
        assert "demo is now off. Run kit remove demo again to finish the work." \
            in error.value.lines[-1]
        assert [m.name for m in kit.load_registry(registry)] == ["demo"]
        assert (repo / ".chezmoiremove").read_text() == ""
    lines = k.remove("demo", repo).lines
    assert "dot_local/bin/executable_a is already in archive/kit/demo" in lines
    assert (repo / ".chezmoiremove").read_text() == (
        "# kit remove demo\n.local/bin/a\n.config/demo/x.py\n"
    )


def test_remove_lets_the_owner_select_leftover_directories(tmp_path, capsys):
    folders = ["~/.config/demo", "~/.local/share/demo"]
    # Table: (yes, tty, the answers, the directories that go to the Trash, text in the output)
    cases = [
        (False, False, ["y", "all", "y"], folders, "Moved ~/.local/share/demo to the Trash"),
        (False, False, ["y", "1", "n"], [], "no directory was moved"),
        (False, False, ["y", "2 x"], [], "nothing was selected"),
        (False, False, ["y", "\u00b2"], [], "nothing was selected"),  # int() rejects it
        (True, False, [], [], "~/.config/demo keeps files that chezmoi does not own"),
        (True, True, ["2", "YES"], folders[1:], "Move these 1 directories to the Trash? [y/N] "),
    ]
    for number, (yes, tty, answers, trashed, want) in enumerate(cases):
        repo = tmp_path / str(number)
        make_repo(repo, {
            "dot_config/kit/registry.toml":
                '[[member]]\nname = "demo"\nabout = "Demo"\n'
                'files = ["dot_config/demo", "dot_local/share/demo"]\n',
            "dot_config/demo/a.py": "",
            "dot_local/share/demo/data.csv": "",
        })
        sys_ = FakeSystem(repo=repo)
        sys_.loose = {".config/demo": [".config/demo/token"],
                      ".local/share/demo": [f".local/share/demo/{n}.m4a" for n in range(7)]}
        prompts = []

        def ask(prompt):
            prompts.append(prompt)
            return answers[len(prompts) - 1]

        members = kit.load_registry(repo / "dot_config/kit/registry.toml")
        k = kit.Kit(members, kit.State(repo / "state"), sys_)
        assert kit.run_remove(k, "demo", repo, yes, ask, tty) == 0, number
        out = capsys.readouterr().out
        assert [c[1] for c in sys_.calls if c[0] == "trash"] == trashed, number
        assert want in out + "".join(prompts), (number, out)
        assert len(prompts) == len(answers), number
        if answers and answers[-1] not in ("2 x", "\u00b2"):
            assert "2. ~/.local/share/demo: 7 files: 0.m4a, 1.m4a, 2.m4a, 3.m4a, 4.m4a, ..." in out


def test_trash_refusal_names_each_refused_shape():
    home, targets = Path("/home/owner"), {".config/demo"}
    # Table: (path, text of the reason, or None if kit can move it to the Trash)
    cases = [
        ("~/.config/demo", None),
        ("/home/owner/.config/demo", None),
        ("~", "two levels"),
        ("~/.config", "two levels"),
        ("~/.config/demo/../../.local", "two levels"),
        ("/etc/demo", "not in the home"),
        ("~/../other/.config/demo", "not in the home"),
        ("config/demo", "not absolute"),
        ("~/.config/other", "not the target"),
    ]
    for path, want in cases:
        reason = kit.trash_refusal(path, home, targets)
        assert (reason is None) if want is None else (want in (reason or "")), (path, reason)


def test_each_custom_program_in_the_repository_is_a_member():
    repo = Path(__file__).resolve().parents[2]
    members = kit.load_registry(repo / "dot_config/kit/registry.toml")
    assert kit.check_repo(members, repo) == []


def alfred_kit(tmp_path, fail=None):
    members = [
        kit.Member(name="git-sign", about="Sign commits", core=True),
        kit.Member(name="game", about="Game keys", agents=["com.zaid.game"],
                   alfred=["com.zaid.game"], files=["dot_config/game"],
                   start="game --go",
                   actions=["Open the log | open ~/game.log"]),
        kit.Member(name="other", about="Not here", agents=["com.zaid.other"]),
        kit.Member(name="tabs", about="Find tabs"),
    ]
    system = FakeSystem(plists={"com.zaid.game"}, fail=fail)
    return kit.Kit(members, kit.State(tmp_path / "state"), system)


def test_the_alfred_list_shows_each_page(tmp_path):
    k = alfred_kit(tmp_path)
    repo = Path("/repo")

    def rows(query):
        found = alfred.items(k, query, k.system, repo)["items"]
        return [(row["title"], row.get("arg"), row.get("autocomplete")) for row in found]

    k.state.set_off("tabs")
    # The first row asks before it stops all members. Off comes first, and core comes last.
    assert rows("") == [
        ("🟢 kit is on", None, "all:"),
        ("What you can use", None, "use:"),
        ("🔴 tabs", "toggle:tabs", "tabs:"),
        ("🟢 game", "toggle:game", "game:"),
        ("⚪ other", None, "other:"),
        ("🔒 git-sign", None, "git-sign:"),
    ]
    assert rows("GAME") == [("🟢 game", "toggle:game", "game:")]
    assert rows("zzz")[0][1] is None
    assert rows("all:")[0][:2] == ("Turn all 3 members off", "all:off")
    assert rows("game:") == [
        ("🟢 Turn game off", "toggle:game", None),
        ("Open the log", "act:game:0", None),
        ("Open the Alfred keyword “gm”", "kw:gm", None),
        ("Show the files in Finder", "show:game", None),
    ]
    assert rows("game:log") == [("Open the log", "act:game:0", None)]
    # Table: (member, icon). The order is: icon, own image, app, workflow, default.
    icons = [
        (kit.Member(name="own", about="", icon="~/a.png", apps=["/A.app"]),
         {"path": str(Path.home() / "a.png")}),
        (kit.Member(name="own", about="", apps=["/A.app"]), {"path": "/icons/own.png"}),
        (kit.Member(name="a", about="", apps=["/A.app"], alfred=["x"]),
         {"type": "fileicon", "path": "/A.app"}),
        (kit.Member(name="a", about="", alfred=["x"]), {"path": "/workflows/game/icon.png"}),
        (kit.Member(name="a", about="", agents=["l"]), {"path": "/icons/default.png"}),
    ]
    for member, icon in icons:
        assert alfred.member_icon(member, k.system) == icon, member
    # While all members are off, only the first row turns them on.
    k.state.set_off(None)
    assert rows("")[0] == ("🔴 All members are off", "all:on", None)
    assert rows("game")[0][1] is None
    assert rows("all:")[0][1] == "all:on"


def test_the_use_page_tells_how_to_start_each_program(tmp_path):
    macro = "dot_config/keyboardmaestro/exact_macros/snap.kmmacros"
    members = [
        kit.Member(name="game", about="Keys", keys=["hyper shift r"], alfred=["com.zaid.game"]),
        kit.Member(name="snap", about="Shot", keys=["hyper d"], files=[macro]),
        kit.Member(name="clip", about="Copy", files=["dot_local/bin/executable_clip.tmpl"]),
        kit.Member(name="shot", about="Grab", alfred=["com.zaid.shot"]),
        kit.Member(name="two", about="Both", alfred=["com.zaid.shot", "com.zaid.game"]),
        kit.Member(name="wake", about="Wake", start="wake now", files=["dot_local/bin/executable_wake"]),
        # These have no way to start: a core script, a helper, and an absent agent.
        kit.Member(name="sign", about="Sign", core=True, files=["dot_local/bin/executable_sign"]),
        kit.Member(name="lib", about="Help", files=["dot_local/bin/executable_lib-run"]),
        kit.Member(name="gone", about="Gone", keys=["l1 w"], agents=["com.zaid.gone"]),
    ]
    k = kit.Kit(members, kit.State(tmp_path / "state"), FakeSystem())
    k.state.set_off("clip")
    found = alfred.items(k, "use:", k.system, Path("/repo"))["items"]
    assert [(row["title"], row["subtitle"], row.get("arg")) for row in found] == [
        ("game: Keys", "↩ open · Caps Lock + Shift + R · Alfred: gm", "kw:gm"),
        ("snap: Shot", "use the key · ⚠️ the key needs Keyboard Maestro, which is not running · Caps Lock + D", None),
        ("clip: Copy", "🔴 off · ↩ copy the command · terminal: clip", "copy:clip"),
        ("shot: Grab", "↩ start · Alfred: gm", "run:com.zaid.shot:go"),
        ("two (gm): Both", "↩ start · Alfred: gm · Alfred: gm", "run:com.zaid.shot:go"),
        ("two (gm): Both", "↩ open · Alfred: gm · Alfred: gm", "kw:gm"),
        ("wake: Wake", "↩ start · terminal: wake", "start:wake"),
    ]


def test_a_trigger_must_do_the_same_as_the_keyword():
    def workflow(text, target):
        return {
            "objects": [
                {"uid": "k", "type": "alfred.workflow.input.keyword",
                 "config": {"keyword": "snap", "argumenttype": text}},
                {"uid": "t", "type": "alfred.workflow.trigger.external",
                 "config": {"triggerid": "go"}},
            ],
            "connections": {"k": [{"destinationuid": "run"}], "t": [{"destinationuid": target}]},
        }

    assert kit.same_trigger(workflow(2, "run"), "snap") == "go"
    assert kit.same_trigger(workflow(2, "other"), "snap") is None
    assert kit.same_trigger(workflow(0, "run"), "snap") is None   # the keyword takes text


def test_an_alfred_row_runs_one_command(tmp_path):
    # Table: (row, calls)
    cases = [
        ("toggle:game", [("agent_off", "com.zaid.game"), ("alfred_search", "kit ")]),
        ("toggle:game", [("agent_on", "com.zaid.game"), ("alfred_search", "kit ")]),
        ("act:game:0", [("run_action", "open ~/game.log")]),
        ("kw:gm", [("alfred_search", "gm ")]),
        ("start:game", [("run_action", "game --go")]),
        ("run:com.zaid.game:go", [("alfred_run", "com.zaid.game", "go")]),
        ("copy:game", [("copy", "game")]),
        ("show:game", [("reveal", "/repo/dot_config/game")]),
        ("all:off", [("agent_off", "com.zaid.game"), ("alfred_search", "kit ")]),
        ("all:on", [("agent_on", "com.zaid.game"), ("alfred_search", "kit ")]),
    ]
    k = alfred_kit(tmp_path)
    for row, calls in cases:
        k.system.calls.clear()
        assert alfred.do(k, row, Path("/repo")) == [], row
        assert k.system.calls == calls, row
    assert alfred.do(k, "what", Path("/repo")) == ["kit: unknown row 'what'"]
    failed = alfred_kit(tmp_path / "fail", fail={"run_action"})
    assert "run_action failed" in alfred.do(failed, "act:game:0", Path("/repo"))[0]

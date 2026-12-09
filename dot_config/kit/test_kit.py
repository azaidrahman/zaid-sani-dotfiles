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
        self._call("agent_plist", label)
        return Path(f"/fake/{label}.plist") if label in self.plists else None


def test_a_bad_registry_names_the_member_and_the_field(tmp_path):
    # Table: (toml text, text that the error must hold)
    cases = [
        ('[[member]]\nname="a"\nabout="x"\n[[member]]\nname="a"\nabout="y"\n', "a"),
        ('[[member]]\nname="a"\nabout="x"\nagent=["l"]\n', "agent"),
        ('[[member]]\nname="a"\n', "about"),
    ]
    for text, want in cases:
        path = tmp_path / "r.toml"; path.write_text(text)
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

"""The path helpers of kit: chezmoi target paths, the reference search, and
the edits of .chezmoiremove and the registry. They read and change text only.
"""
import os
import re
import tomllib
from pathlib import Path

# check does not look in these directories, at each depth.
SKIPPED_DIRS = {"archive", ".worktrees", ".git", "docs", ".superpowers", "node_modules"}
# "kit remove <name>" moves the files of the member to ARCHIVE/<name>/.
ARCHIVE = "archive/kit"
# The reference searches do not read the files of kit: the registry, the test
# fixtures, and .chezmoiremove name paths on purpose.
KIT_FILES = ("dot_config/kit/", ".chezmoiremove")
# chezmoi attributes that a source path can have before the name.
ATTRIBUTES = ("private_", "executable_", "exact_", "symlink_", "encrypted_", "readonly_")


def target_path(source: str) -> str:
    """Return the home path of a chezmoi source path, or "" if it has no target.

    A run_* script has no target. chezmoi also ignores a source name that
    starts with a dot, for example .githooks.
    """
    parts = source.strip("/").split("/")
    if parts[-1].startswith("run_") or any(part.startswith(".") for part in parts):
        return ""
    names: list[str] = []
    for part in parts:
        encrypted = False
        while prefix := next((p for p in ATTRIBUTES if part.startswith(p)), None):
            encrypted = encrypted or prefix == "encrypted_"
            part = part.removeprefix(prefix)
        if part.startswith("dot_"):
            part = "." + part.removeprefix("dot_")
        part = part.removesuffix(".tmpl")
        names.append(part.removesuffix(".age") if encrypted else part)
    return "/".join(names)


def is_searched(path: str) -> bool:
    """Tell if the reference searches read this file. They skip SKIPPED_DIRS and KIT_FILES."""
    return not path.startswith(KIT_FILES) and not SKIPPED_DIRS & set(path.split("/")[:-1])


def scan(repo: Path, files: list[str], paths: list[str]) -> list[tuple[str, int, str, str]]:
    """Find each line that names one of the paths. Return (file, number, line, path).

    The matching rule: a line names a path if the path is in the line, and
    the character before it is not a letter, digit, "_", "." or "-", and the
    character after it is not a letter, digit, "_" or "-", or a "." before a
    letter. Thus "~/.local/bin/demo", "$HOME/.local/bin/demo" and
    "{{ .chezmoi.sourceDir }}/dot_local/bin/demo" name the path, and the path
    of a directory also names each file in it. "~/.local/bin/demo-two" does
    not name ".local/bin/demo". The scan reads text files only. It reads
    only the files in the list that is_searched allows.
    """
    alternatives = sorted({p.rstrip("/") for p in paths if p.rstrip("/")}, key=len, reverse=True)
    if not alternatives:
        return []
    pattern = re.compile(
        r"(?<![\w.-])(" + "|".join(map(re.escape, alternatives)) + r")(?![\w-]|\.\w)"
    )
    hits: list[tuple[str, int, str, str]] = []
    for path in files:
        if not is_searched(path):
            continue
        try:
            data = (repo / path).read_bytes()
            text = "" if b"\0" in data else data.decode()
        except (OSError, UnicodeDecodeError):
            continue
        for number, line in enumerate(text.splitlines(), 1):
            if found := pattern.search(line):
                hits.append((path, number, line, found.group(1)))
    return hits


def archived_paths(repo: Path) -> dict[str, str]:
    """Map each path that exists only under archive/kit/<name>/ to the name.

    The path is the shortest path of the file, from the repository root, that
    does not exist outside the archive. That is the files entry of the member.
    """
    found: dict[str, str] = {}
    root = repo / ARCHIVE
    for member_dir in sorted(root.iterdir() if root.is_dir() else []):
        for folder, _, files in os.walk(member_dir):
            for name in files:
                if name == ".DS_Store":
                    continue
                parts = (Path(folder) / name).relative_to(member_dir).parts
                for size in range(1, len(parts) + 1):
                    top = "/".join(parts[:size])
                    if not (repo / top).exists() and not (repo / top).is_symlink():
                        found.setdefault(top, member_dir.name)
                        break
    return found


def add_removals(path: Path, name: str, targets: list[str]) -> list[str]:
    """Add the targets that are not in .chezmoiremove, under one comment line. Return them."""
    text = path.read_text() if path.exists() else ""
    present = set(text.splitlines())
    added = [target for target in targets if target not in present]
    if added:
        if text and not text.endswith("\n"):
            text += "\n"
        path.write_text(text + f"# kit remove {name}\n" + "".join(f"{t}\n" for t in added))
    return added


def _is_loose(line: str) -> bool:
    """Tell if a line is blank or a comment."""
    return not line.strip() or line.lstrip().startswith("#")


def drop_member(text: str, name: str) -> str:
    """Remove the [[member]] table of the name from the registry text.

    Also remove the comment lines directly above the table, with no blank line
    between them and the table. Keep each other table and comment, and one
    blank line between the tables. If the result does not hold the same other
    tables, raise ValueError.
    """
    lines = text.splitlines(keepends=True)
    headers = [n for n, line in enumerate(lines) if line.lstrip().startswith("[")]
    own_name = re.compile(r"""\s*name\s*=\s*(["'])""" + re.escape(name) + r"\1\s*(#.*)?$")
    for number, header in enumerate(headers):
        end = headers[number + 1] if number + 1 < len(headers) else len(lines)
        if lines[header].strip() != "[[member]]":
            continue
        if not any(own_name.match(line) for line in lines[header + 1:end]):
            continue
        # A comment or a blank line at the end belongs to the next table or section.
        while end > header + 1 and _is_loose(lines[end - 1]):
            end -= 1
        start = header
        while start > 0 and lines[start - 1].lstrip().startswith("#"):
            start -= 1
        blank_before = start == 0 or not lines[start - 1].strip()
        if end < len(lines) and not lines[end].strip() and blank_before:
            end += 1
        elif end == len(lines) and start > 0 and not lines[start - 1].strip():
            start -= 1
        result = "".join(lines[:start] + lines[end:])
        break
    else:
        raise ValueError(f"no [[member]] table has the name {name!r}")
    try:
        old = tomllib.loads(text).get("member", [])
        new = tomllib.loads(result).get("member", [])
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"the edit makes invalid TOML: {error}") from error
    if new != [table for table in old if table.get("name") != name]:
        raise ValueError("the edit changes other tables, so kit did not write it")
    return result


def trash_refusal(path: str, home: Path, targets: set[str]) -> str | None:
    """Tell why kit must not move a leftover directory to the Trash, or return None.

    The path must be absolute after ~ expansion and inside the home directory.
    It must be two levels or more below the home directory, so never ~ or
    ~/.config. It must be in targets: the target paths of the files entries
    of the member.
    """
    expanded = str(home) + path[1:] if path == "~" or path.startswith("~/") else path
    full = Path(os.path.normpath(expanded))
    if not full.is_absolute():
        return "the path is not absolute"
    if not full.is_relative_to(home):
        return "the path is not in the home directory"
    inner = full.relative_to(home)
    if len(inner.parts) < 2:
        return "the path is less than two levels below the home directory"
    if inner.as_posix() not in targets:
        return "the path is not the target of a files entry of the member"
    return None

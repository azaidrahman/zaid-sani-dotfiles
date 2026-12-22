#!/usr/bin/env python3
"""Local memory for the catch-up skill, and the scan of Claude sessions.

Usage:
  tracker.py refresh          Read the gather JSON on stdin. Add what the
                              tracker knows and the session scan. Print it.
  tracker.py apply <file>     Save the items of the edited JSON. Remove the
                              items that are done or snoozed from the file.
  tracker.py done <item>      Hide an item until another person writes about it.
  tracker.py snooze <item> <YYYY-MM-DD>
  tracker.py reopen <item>
  tracker.py list             Print the open, done and snoozed items.
  tracker.py edits <file>     Read the changes that the user made on the page
                              (JSON, one document per line). Print the notes.
  tracker.py state            Print the time of the last run and the slug.
  tracker.py mark <slug> <file>
                              Save the slug and the time that <file> has.

<item> is a key such as GTI-1027, or words from the title. The database is on
this machine only. The transcripts and the repositories are only read.
"""
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

HOME = os.path.expanduser("~")
STATE = os.path.join(os.environ.get("XDG_STATE_HOME", f"{HOME}/.local/state"), "catch-up")
DAYS = 7
SMALL = 8000  # Rex writes thousands of files below this size. None is a real session.
TAIL = 700

SCHEMA = """
create table if not exists items (
  key text primary key, person text, place text, data text, updated integer,
  first_seen text, checked integer, status text default 'open', until text,
  closed_at integer);
create table if not exists meta (name text primary key, value text);
create table if not exists aliases (raw text primary key, name text);
create table if not exists sessions (id text primary key, reviewed real);
"""


def fail(message):
    sys.exit(f"tracker: {message}")


def connect():
    os.makedirs(STATE, mode=0o700, exist_ok=True)
    path = os.path.join(STATE, "tracker.db")
    db = sqlite3.connect(path)
    os.chmod(path, 0o600)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def meta(db, name, default=None):
    row = db.execute("select value from meta where name = ?", (name,)).fetchone()
    return json.loads(row[0]) if row else default


def set_meta(db, name, value):
    db.execute("replace into meta values (?, ?)", (name, json.dumps(value)))


def unix(value):
    """Jira, Bitbucket and Slack each write a time in a different way."""
    if value is None or isinstance(value, (int, float)):
        return int(value or 0)
    if re.fullmatch(r"\d+(\.\d+)?", value):
        return int(float(value))
    value = re.sub(r"\.\d+", "", value).replace("Z", "+00:00")
    return int(datetime.fromisoformat(re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", value)).timestamp())


# --- Keys -----------------------------------------------------------------

def link_key(link):
    label, url = link["label"], link["url"]
    if re.fullmatch(r"[A-Z][A-Z0-9]*-\d+", label):
        return label
    pr = re.search(r"bitbucket\.org/[^/]+/([^/]+)/pull-requests/(\d+)", url)
    return f"{pr[1]}#{pr[2]}" if pr else url


def keys(item):
    """The key of the item, then the keys of the other sources in it."""
    found = [link_key(l) for l in item.get("links", [])]
    if item.get("key"):
        found.insert(0, item["key"])
    return list(dict.fromkeys(found)) or [item["title"]]


def is_live(key):
    """Jira and Bitbucket give the current state on each run."""
    return bool(re.fullmatch(r"[A-Z][A-Z0-9]*-\d+|[^/:\s]+#\d+", key))


# --- Sessions and worktrees -----------------------------------------------

def read_session(path, mtime):
    s = {"id": os.path.basename(path)[:-6], "title": None, "branch": None,
         "cwd": None, "first": None, "tail": None, "interrupted": False,
         "last_active": time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime)),
         "mtime": mtime}
    with open(path, errors="ignore") as f:
        for line in f:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            kind = d.get("type")
            if kind == "custom-title":
                s["title"] = d.get("customTitle")
            if kind not in ("user", "assistant") or d.get("isSidechain"):
                continue
            if str(d.get("entrypoint", "")).startswith("sdk"):
                return None
            s["branch"] = d.get("gitBranch") or s["branch"]
            s["cwd"] = d.get("cwd") or s["cwd"]
            text = (d.get("message") or {}).get("content")
            if isinstance(text, list):
                text = " ".join(b.get("text", "") for b in text
                                if isinstance(b, dict) and b.get("type") == "text")
            text = " ".join((text or "").split())
            if not text:
                continue
            if kind == "assistant":
                s["tail"], s["interrupted"] = text[-TAIL:], False
            else:
                s["interrupted"] = text.startswith("[Request interrupted")
                if not s["first"] and not text.startswith("<"):
                    s["first"] = text[:200]
    return s if s["tail"] else None


def scan_sessions(last_run):
    # After a long break, read back to the last run.
    cut, files = min(time.time() - DAYS * 86400, max(last_run, time.time() - 31 * 86400)), []
    root = os.path.join(HOME, ".claude", "projects")
    for project in os.scandir(root) if os.path.isdir(root) else []:
        if not project.is_dir():
            continue
        for f in os.scandir(project.path):
            if f.name.endswith(".jsonl"):
                st = f.stat()
                if st.st_mtime > cut and st.st_size > SMALL:
                    files.append((f.path, st.st_mtime))
    with ThreadPoolExecutor(8) as pool:
        found = [s for s in pool.map(lambda a: read_session(*a), files) if s]
    return sorted(found, key=lambda s: -s["mtime"])


def git(path, *args):
    r = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True, timeout=20)
    return r.stdout.strip() if r.returncode == 0 else ""


def read_worktree(path, repo):
    branch = git(path, "branch", "--show-current")
    default = git(path, "symbolic-ref", "--short", "refs/remotes/origin/HEAD") or "origin/main"
    count = lambda *a: int(git(path, "rev-list", "--count", *a) or 0)
    return {"repo": repo, "branch": branch or "(no branch)", "path": path,
            "uncommitted": len(git(path, "status", "--porcelain").splitlines()),
            "unpushed": count("HEAD", "--not", "--remotes"),
            "not_in_default": count("HEAD", "--not", default),
            "last_commit": git(path, "log", "-1", "--format=%cs")}


def scan_worktrees(sessions, pr_branches):
    """Check each worktree of each repository that a session used."""
    commons = {git(c, "rev-parse", "--path-format=absolute", "--git-common-dir")
               for c in {s["cwd"] for s in sessions if s["cwd"]} if os.path.isdir(c)}
    jobs = []
    for common in commons - {""}:
        for line in git(common, "worktree", "list", "--porcelain").splitlines():
            if line.startswith("worktree ") and os.path.isdir(line[9:]):
                jobs.append((line[9:], os.path.basename(os.path.dirname(common))))
    with ThreadPoolExecutor(8) as pool:
        trees = list(pool.map(lambda j: read_worktree(*j), jobs))
    for t in trees:
        t["open_pr"] = t["branch"] in pr_branches
    return [t for t in trees if t["uncommitted"] or t["unpushed"]
            or (t["not_in_default"] and not t["open_pr"])]


# --- Commands ---------------------------------------------------------------

def groups(data):
    """Each list of items, with its place and its person."""
    for p in data.get("people", []):
        yield "people", p["name"], p["items"]
    yield "own", None, data.get("own", [])
    yield "halfway", None, data.get("halfway", [])
    yield "tips", None, data.get("tips", [])


def refresh(db):
    data = json.load(sys.stdin)
    stored = {r["key"]: r for r in db.execute("select * from items where status != 'gone'")}
    alias = dict(db.execute("select raw, name from aliases").fetchall())
    data.setdefault("halfway", [])
    recheck, halfway, fresh = [], [], {}
    for place, name, items in groups(data):
        for item in items:
            fresh[keys(item)[0]] = (place, alias.get(name, name), item)

    # A stored item can hold more than one source. Do not show them again.
    # A tip or a halfway item only points to a ticket, so the ticket stays.
    inside = {k for key, r in stored.items()
              if r["place"] not in ("tips", "halfway") and (key in fresh or not is_live(key))
              for k in keys(json.loads(r["data"]))[1:]} - {
              key for key in stored if key in fresh}
    out = {"people": {}, "own": [], "halfway": []}

    def put(place, name, item):
        if place == "people":
            out["people"].setdefault(name, []).append(item)
        else:
            out[place].append(item)

    def ask(reason, r, item):
        recheck.append({"title": item["title"], "why": reason, "checked_unix": r["checked"],
                        "links": item.get("links", [])})

    for key, (place, name, item) in fresh.items():
        r = stored.get(key)
        if key in inside:
            continue
        if r:
            old = json.loads(r["data"])
            changed = unix(item.get("updated")) != r["updated"]
            if changed and len(keys(old)) > 1:
                ask("The ticket or the pull request changed", r, old)
            item = {**item, **{k: old[k] for k in ("title", "detail", "links", "ball") if k in old},
                    "due": item.get("due") or old.get("due"), "since": min(item["since"], old["since"])}
            place, name = r["place"], r["person"]
        item["key"] = key
        put(place, name, item)
    failed = set(data.get("errors", []))
    for key, r in stored.items():
        if key in fresh or r["status"] == "done" or r["place"] == "tips":
            continue  # Each run writes its tips again.
        item = json.loads(r["data"])
        if not is_live(key):
            put(r["place"], r["person"], item)
            if r["place"] == "halfway":
                halfway.append((key, r, item))
            else:
                ask("Read the messages after checked_unix", r, item)
        elif failed:
            put(r["place"], r["person"], item)
        elif any(not is_live(k) for k in keys(item)):
            ask("The ticket or the pull request is closed. The message can still be open", r, item)

    notes = {p["name"]: p.get("note", "") for p in data.get("people", [])}
    notes.update(meta(db, "notes", {}))
    data["people"] = [{"name": n, "note": notes.get(n, ""), "items": i} for n, i in out["people"].items()]
    data["own"], data["halfway"], data["recheck"] = out["own"], out["halfway"], recheck

    sessions = scan_sessions((meta(db, "state", {}) or {}).get("last_run") or time.time())
    reviewed = dict(db.execute("select id, reviewed from sessions").fetchall())
    data["worktrees"] = scan_worktrees(sessions, set(data.pop("pr_branches", [])))
    data["sessions"] = [s for s in sessions if s["mtime"] > reviewed.get(s["id"], 0)]
    active = {f"session:{s['id']}" for s in data["sessions"]}
    trees = {f"branch:{t['repo']}/{t['branch']}" for t in data["worktrees"]}
    for key, r, item in halfway:
        if key in active:
            ask("The session continued after the last run", r, item)
        elif key.startswith("branch:") and key not in trees:
            ask("The branch has no unfinished work now", r, item)
    data["old_tips"] = [{"key": r["key"], "title": json.loads(r["data"])["title"], "status": r["status"]}
                        for r in stored.values() if r["place"] == "tips"]
    data["edits_seen"] = meta(db, "edits_seen", 0)
    json.dump(data, sys.stdout, indent=1, ensure_ascii=False)


def apply(db, path):
    with open(path) as f:
        data = json.load(f)
    today, seen = data["today"], set()
    # On the first day, every item is new to the tracker. Keep the given flags.
    first_run = not db.execute("select 1 from items where first_seen < ?", (today,)).fetchone()
    names = {}
    for place, name, items in groups(data):
        keep = []
        for item in items:
            key = keys(item)[0]
            if key in seen:
                fail(f"two items have the key {key}: merge them")
            seen.add(key)
            if item.get("from"):
                names.setdefault(item["from"], set()).add(name)
            r = db.execute("select * from items where key = ?", (key,)).fetchone()
            status, until = (r["status"], r["until"]) if r else ("open", None)
            if status == "gone" or (status == "snoozed" and until <= today) or (
                    status == "done" and unix(item.get("activity")) > (r["closed_at"] or 0)):
                status, until = "open", None
            first = r["first_seen"] if r else today
            item["key"] = key
            if not first_run:
                item["new"] = not r or r["first_seen"] == today
            db.execute(
                "insert into items (key, person, place, data, updated, first_seen, checked, status, until)"
                " values (?,?,?,?,?,?,?,?,?) on conflict(key) do update set person=excluded.person,"
                " place=excluded.place, data=excluded.data, updated=excluded.updated,"
                " checked=excluded.checked, status=excluded.status, until=excluded.until",
                (key, name, place, json.dumps(item), unix(item.get("updated")), first,
                 data["gathered_unix"], status, until))
            if status == "open":
                keep.append(item)
        items[:] = keep
    # An item that the page no longer has is closed. Keep what the user hid.
    for r in db.execute("select key from items where status = 'open'").fetchall():
        if r["key"] not in seen:
            db.execute("update items set status = 'gone' where key = ?", (r["key"],))
    for raw, final in names.items():
        if len(final) == 1 and None not in final:
            db.execute("replace into aliases values (?, ?)", (raw, final.pop()))
    notes = {p["name"]: p["note"] for p in data.get("people", []) if p.get("note")}
    set_meta(db, "notes", {**meta(db, "notes", {}), **notes})
    for s in data.pop("sessions", []):
        db.execute("replace into sessions values (?, ?)", (s["id"], s["mtime"]))
    db.commit()
    for k in ("worktrees", "recheck", "old_tips"):
        data.pop(k, None)
    with open(path, "w") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)


def edits(db, path):
    """Use each change one time. The page hides a change that is used."""
    seen = newest = meta(db, "edits_seen", 0)
    with open(path) as f:
        docs = [json.loads(line) for line in f if line.startswith("{")]
    notes = []
    for doc in docs:
        e = doc.get("data") or {}
        if not e.get("key") or e.get("at", 0) <= seen:
            continue
        newest = max(newest, e["at"])
        status = {"done": "done", "irrelevant": "done", "later": "snoozed"}.get(e.get("status"), "open")
        db.execute("update items set status = ?, until = ?, closed_at = ? where key = ?"
                   " and status != 'gone'", (status, e.get("until"), int(e["at"]), e["key"]))
        if e.get("note"):
            notes.append({"key": e["key"], "title": e.get("title"), "note": e["note"]})
    set_meta(db, "edits_seen", newest)
    db.commit()
    print(json.dumps(notes, indent=1, ensure_ascii=False))


def find(db, text):
    rows = db.execute("select * from items where status != 'gone'").fetchall()
    hits = [r for r in rows if r["key"].lower() == text.lower()] or [
        r for r in rows if text.lower() in (r["key"] + " " + json.loads(r["data"])["title"]).lower()
        or text.lower() in [k.lower() for k in keys(json.loads(r["data"]))]]
    if len(hits) != 1:
        lines = "".join(f"\n  {r['key']}  {json.loads(r['data'])['title']}" for r in hits)
        fail(f"{len(hits)} items match '{text}'{lines}")
    return hits[0]


def set_status(db, text, status, until=None):
    r = find(db, text)
    db.execute("update items set status=?, until=?, closed_at=? where key=?",
               (status, until, int(time.time()), r["key"]))
    db.commit()
    print(f"{status}: {r['key']}  {json.loads(r['data'])['title']}")


def main():
    a = sys.argv[1:]
    db = connect()
    if a == ["refresh"]:
        refresh(db)
    elif len(a) == 2 and a[0] == "apply":
        apply(db, a[1])
    elif len(a) == 2 and a[0] == "done":
        set_status(db, a[1], "done")
    elif len(a) == 2 and a[0] == "reopen":
        set_status(db, a[1], "open")
    elif len(a) == 3 and a[0] == "snooze":
        date.fromisoformat(a[2])
        set_status(db, a[1], "snoozed", a[2])
    elif len(a) == 2 and a[0] == "edits":
        edits(db, a[1])
    elif a == ["state"]:
        print(json.dumps(meta(db, "state", {})))
    elif len(a) == 3 and a[0] == "mark":
        with open(a[2]) as f:
            set_meta(db, "state", {"slug": a[1], "last_run": json.load(f)["gathered_unix"]})
        db.commit()
    elif a == ["list"]:
        for r in db.execute("select * from items where status != 'gone' order by status, first_seen"):
            print(f"{r['status']:8} {r['first_seen']}  {r['key']}  {json.loads(r['data'])['title']}"
                  + (f"  until {r['until']}" if r["until"] else ""))
    else:
        fail("bad arguments\n" + __doc__)


if __name__ == "__main__":
    main()

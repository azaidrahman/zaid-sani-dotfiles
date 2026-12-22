#!/usr/bin/env python3
"""Measure how the user worked with Claude Code in the last 7 days.

Usage: habits.py            Print one JSON object. This script reads only.

It finds sessions that cost much, sessions that overlap, and MCP servers that
nobody uses. The skill turns the findings into a few tips for the page.
"""
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime

DAYS = 7
SMALL = 8000  # Rex writes thousands of files below this size. None is a real session.
LARGE = 200_000  # The size of a context, in tokens, that makes each request costly.
PAUSE = 3600  # The prompt cache ends after this time, in seconds.
CUT = time.time() - DAYS * 86400
SHARED = ("/memory/", "/handoffs/", "/scratchpad/")  # Many sessions edit these files.


def cost(u):
    """The usual price ratios. This ignores the price of each model."""
    return (u.get("input_tokens", 0) + 0.1 * u.get("cache_read_input_tokens", 0)
            + 2 * u.get("cache_creation_input_tokens", 0) + 5 * u.get("output_tokens", 0))


def size(u):
    return (u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0)
            + u.get("cache_creation_input_tokens", 0))


def read(path):
    s = {"id": os.path.basename(path)[:-6], "first": None, "cwd": None, "messages": 0,
         "cost": 0, "large": 0, "reopened": 0, "start": None, "days": set(),
         "tickets": set(), "files": set(), "mcp": Counter()}
    seen, last = set(), None
    with open(path, errors="ignore") as f:
        for line in f:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            kind, m = d.get("type"), d.get("message") or {}
            if kind not in ("user", "assistant") or d.get("isSidechain"):
                continue
            if str(d.get("entrypoint", "")).startswith("sdk"):
                return None
            s["cwd"] = s["cwd"] or d.get("cwd")
            at = datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00"))
            content = m.get("content") or []
            blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
            if kind == "user":
                text = content if isinstance(content, str) else " ".join(
                    b.get("text", "") for b in blocks if b.get("type") == "text")
                if not text or text.startswith("<") or d.get("isMeta") or d.get("isCompactSummary"):
                    continue
                s["first"] = s["first"] or " ".join(text.split())[:120]
                if at.timestamp() > CUT:
                    s["messages"] += 1
                    s["tickets"] |= set(re.findall(r"\b[A-Z]{2,5}-\d+\b", text[:2000]))
                continue
            u = m.get("usage") or {}
            s["start"] = s["start"] or size(u) or None
            if at.timestamp() < CUT:
                last = at.timestamp()
                continue
            for b in blocks:
                if b.get("type") != "tool_use":
                    continue
                name, path_ = b["name"], str((b.get("input") or {}).get("file_path", ""))
                if name.startswith("mcp__"):
                    s["mcp"][name.split("__")[1]] += 1
                if name in ("Edit", "Write") and path_ and not any(x in path_ for x in SHARED):
                    s["files"].add(path_)
            if m.get("id") in seen:  # One answer can use many lines.
                continue
            seen.add(m.get("id"))
            s["days"].add(at.astimezone().date().isoformat())
            s["cost"] += cost(u)
            if size(u) > LARGE:
                s["large"] += cost(u)
            if last and at.timestamp() - last > PAUSE and u.get("cache_creation_input_tokens", 0) > 50_000:
                s["reopened"] += 1
            last = at.timestamp()
    return s if s["cost"] and s["first"] else None


def shared(sessions, field):
    """The tickets or files that more than one session worked on."""
    found = defaultdict(list)
    for s in sessions:
        for value in s[field]:
            found[value].append(s["id"])
    return {k: v for k, v in sorted(found.items()) if len(v) > 1}


def main():
    root, files = os.path.expanduser("~/.claude/projects"), []
    for project in os.scandir(root) if os.path.isdir(root) else []:
        for f in os.scandir(project.path) if project.is_dir() else []:
            if f.name.endswith(".jsonl") and f.stat().st_mtime > CUT and f.stat().st_size > SMALL:
                files.append(f.path)
    with ProcessPoolExecutor(min(6, os.cpu_count() or 1)) as pool:
        sessions = [s for s in pool.map(read, files) if s]
    total = sum(s["cost"] for s in sessions) or 1
    starts = sorted(s["start"] for s in sessions if s["start"])
    mcp = Counter()
    for s in sessions:
        mcp.update(s["mcp"])
    sessions.sort(key=lambda s: -s["cost"])
    json.dump({
        "days": DAYS,
        "sessions": len(sessions),
        "percent_in_large_context": round(100 * sum(s["large"] for s in sessions) / total),
        "reopened_after_a_pause": sum(s["reopened"] for s in sessions),
        "median_tokens_at_start": starts[len(starts) // 2] if starts else 0,
        "mcp_calls": dict(mcp.most_common()),
        "same_ticket": shared(sessions, "tickets"),
        "same_file": shared(sessions, "files"),
        "all": [{"id": s["id"], "percent": round(100 * s["cost"] / total, 1),
                 "messages": s["messages"], "days": sorted(s["days"]),
                 "folder": os.path.basename(s["cwd"] or ""), "first": s["first"]}
                for s in sessions],
    }, sys.stdout, indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()

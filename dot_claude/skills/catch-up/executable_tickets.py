#!/usr/bin/env python3
"""Add the live status and the comments of each linked Jira ticket.

Usage: tickets.py <data.json>

This script reads Jira and changes only the file. It writes "tickets", which
build-page.py shows below each item. If Jira fails, the script adds a line to
"gaps" and the page still builds.
"""
import json
import re
import subprocess
import sys

KEY = re.compile(r"[A-Z][A-Z0-9]*-\d+")
SHOWN = 5  # The newest comments. The ticket has the others.
LONGEST = 1500
BLOCKS = {"paragraph", "heading", "listItem", "codeBlock", "tableRow", "blockquote", "rule"}


def text_of(node):
    """Change the document format of Jira to plain text."""
    kind, attrs = node.get("type"), node.get("attrs") or {}
    if kind == "text":
        return node.get("text", "")
    if kind == "hardBreak":
        return "\n"
    if kind in ("mention", "emoji", "inlineCard"):
        return attrs.get("text") or attrs.get("shortName") or attrs.get("url") or ""
    if kind == "media":
        return "[image or file]"
    inner = "".join(text_of(n) for n in node.get("content") or [])
    if kind == "listItem":
        inner = "- " + inner
    if kind in ("tableCell", "tableHeader"):
        return inner.strip() + "  "
    return inner + "\n" if kind in BLOCKS else inner


def clean(body):
    text = body if isinstance(body, str) else text_of(body or {})
    text = re.sub(r"\s*\n\s*", "\n", text).strip()
    return text if len(text) <= LONGEST else text[:LONGEST].rstrip() + "..."


def ticket(issue):
    found = issue.get("comment") or {}
    comments = sorted(found.get("comments") or [], key=lambda c: c["created"], reverse=True)
    return {
        "status": issue["status"]["name"],
        "priority": (issue.get("priority") or {}).get("name"),
        "total": max(found.get("total") or 0, len(comments)),
        "comments": [{"by": re.sub(r"[ -]+$", "", (c.get("author") or {}).get("displayName") or "Unknown"),
                      "at": c["created"], "text": clean(c.get("body"))} for c in comments[:SHOWN]],
    }


def main():
    if len(sys.argv) != 2:
        sys.exit("usage: tickets.py <data.json>")
    with open(sys.argv[1]) as f:
        data = json.load(f)
    groups = [p["items"] for p in data.get("people", [])] + [data.get("own", []), data.get("halfway", [])]
    keys = sorted({l["label"] for items in groups for i in items for l in i.get("links", [])
                   if KEY.fullmatch(l["label"])})
    tickets, failed = {}, []
    if keys:
        try:
            run = subprocess.run(
                ["twg", "jira", "workitem", "get", *keys, "--fields", "status,priority,comment",
                 "--batch-concurrency", "10", "-o", "json"], capture_output=True, text=True, timeout=60)
            answer = json.loads(run.stdout)["data"]
            # For one key, the answer is a list with only the ticket.
            found = answer["items"] if "items" in answer else [
                {"input": keys[0], "ok": True, "data": answer[0]}]
            for one in found:
                if one.get("ok"):
                    tickets[one["input"]] = ticket(one["data"])
        except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as e:
            print(f"tickets: {type(e).__name__}: {e}", file=sys.stderr)
        failed = [k for k in keys if k not in tickets]
    start = "Jira did not give the status and comments of "
    gaps = [g for g in data.get("gaps", []) if not g.startswith(start)]
    if failed:
        gaps.append(start + (", ".join(failed) if tickets else "the tickets") + ".")
    data["gaps"], data["tickets"] = gaps, tickets
    with open(sys.argv[1], "w") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    print(f"{len(tickets)} of {len(keys)} tickets, {sum(t['total'] for t in tickets.values())} comments")


if __name__ == "__main__":
    main()

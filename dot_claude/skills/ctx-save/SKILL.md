---
name: ctx-save
description: Use when the user wants to save the state of the current work before they stop. Triggers include "save this session", "checkpoint", "I want to clear", "save where we are", "before I close this", "save this thread". Writes a short brief of the work thread to the ctx folder, so that a fresh session can continue it.
---

# ctx-save: save a work thread to ctx

A long session costs more with each request. The user can `/clear` or close
the session if the state of the work is in ctx. This skill writes that state
to one short file. The skill `ctx-recall` reads the file in a new session.

## Where the file goes

```
~/ctx/<ctx>/threads/<slug>.md
```

`<ctx>` is the name of a ctx folder. `<slug>` is a short kebab-case name for
the thread, for example `claude-usage-reduction`.

## Steps

1. Choose the ctx.
   - If the user named a ctx, use it.
   - If this session loaded or saved a thread before, use the ctx of that
     thread.
   - Read `$CTX_DIR` with `printenv CTX_DIR`. If it is set, and its name fits
     the work of this session, use it.
   - If `$CTX_DIR` is not set, or its name does not fit the work, ask the
     user which ctx to use. Offer a new ctx name. Do not write a file until
     the user answers.
   - Never write `~/.config/active-ctx`. Other shells read that file.
2. Choose the slug.
   - If the user gave a slug, use it.
   - If this session loaded or saved a thread before, use the same ctx and
     the same slug. This is also true after `/compact` or auto-compact.
   - If not, list the files in `~/ctx/<ctx>/threads/`. If an open thread has
     the same goal as this work, use its slug.
   - If no thread has the same goal, propose a short kebab-case slug and use
     it.
3. If the file exists, read it first. Merge the new state into it. Do not
   append a second copy.
4. Collect the state from the conversation. Write it in the format below.
   Follow the rules for compaction.
5. If all items in `Next` are complete, ask the user if the thread is done.
   If the answer is yes, set `status: done`.
6. Make the folder `~/ctx/<ctx>/threads/`, and write the file.
7. Show the path of the file and the `Next` list. Then tell the user that it
   is safe to `/clear`.

## Format of the file

Use this format. Keep the keys and the sections in this order.

````markdown
---
thread: claude-usage-reduction
status: open
updated: 2026-12-13T16:40+08:00
cwd: /path/to/the/working/directory
branch: chore/claude-usage-reduction
---

# <one line: the goal of the thread>

## Next
- [ ] the first action for the next session
- [ ] ...

## Established
- fact — evidence (command, file:line, log line)

## Decisions
- decision — reason (who decided)

## Ruled out
- dead end — why

## Touched
- files, commits, live changes (with state: committed, staged, live only)

## Open questions
- ...
````

- Get `updated` from `date +%Y-%m-%dT%H:%M%z`. Write the offset with a colon,
  for example `+08:00`.
- Get `cwd` from `pwd`. Get `branch` from `git branch --show-current`. If the
  directory is not a git repository, write `branch: none`.
- `Next` comes first, because `ctx-recall` shows it first. Write each item as
  an action that a new session can do.
- If a section is empty, keep the heading and write `- none`.

## Rules for compaction

- Keep the file at 60 lines or fewer.
- Move a completed `Next` item out of `Next`. Keep its result in
  `Established` or `Touched` only if the next session needs it.
- Remove a fact that is no longer true.
- Remove a line that only tells how the session got to a result.
- Give each claim in `Established` its evidence. Evidence is a command, a
  file and line, or a log line that you can see in the session.
- If a claim has no such evidence, move it to `Open questions`. Do not stop to
  ask the user for evidence.
- Write a decision of the user in `Decisions`, with the name of who decided.
- Do not copy the transcript. Write the state of the work, not the history.

## Rules

- Write only inside `~/ctx/<ctx>/threads/`.
- Do not overwrite the thread of another session. If the slug exists and the
  file is about a different goal, ask the user for a new slug.
- Do not run `/clear`. A skill cannot run it.

---
name: ctx-recall
description: Use when the user wants to continue saved work in a fresh session. Triggers include "what was I doing", "pick up where I left off", "continue the saved thread", "recall a thread", "open threads". Lists the open work threads in the ctx folder, and loads one so that the work continues from its brief.
---

# ctx-recall: continue a work thread from ctx

The skill `ctx-save` writes a short brief of a work thread to ctx. This skill
reads that brief in a fresh session. The session starts small, and the work
continues from the saved state.

Run this skill only when the user asks. Do not run it at the start of a
session.

## Where the files are

```
~/ctx/<ctx>/threads/<slug>.md
```

The file has these keys in the frontmatter: `thread`, `status` (`open` or
`done`), `updated`, `cwd`, `branch`. The sections are `Next`, `Established`,
`Decisions`, `Ruled out`, `Touched`, and `Open questions`.

## Arguments

- No argument: use the threads in the ctx of `$CTX_DIR`. Read `$CTX_DIR` with
  `printenv CTX_DIR`.
- `all`: use the threads in each `~/ctx/*/threads/`.
- A slug: load that thread. Look in the ctx of `$CTX_DIR` first. If the file
  is not there, look in each `~/ctx/*/threads/`.

## Steps to list the threads

1. If `$CTX_DIR` is not set and the argument is not `all` or a slug, ask the
   user which ctx to use. Do not guess.
2. Find the files. Use `ls` on the `threads/` folders.
3. If no `threads/` folder exists, or it has no file, say "No open threads."
   Then stop. Do not show an error.
4. Read the frontmatter of each file. Skip each file with `status: done`.
   Do not name a skipped thread in your answer.
5. If no file has `status: open`, say "No open threads." Then stop.
6. Sort the open threads with the newest `updated` value first. Show one
   entry for each open thread. Write the ctx, the thread, the `updated`
   value, and the first two unchecked items of `Next`.
7. Ask the user to pick one thread with `AskUserQuestion`. The tool takes 2
   to 4 options and adds the option "Other" by itself.
   - Offer the 4 newest threads at most. The user can type another slug in
     "Other".
   - If only one thread is open, ask the user to confirm that thread.
   - If the tool is not available, or the user cannot answer, stop after the
     list.

## Steps to load a thread

1. Read the whole thread file.
2. If the file does not exist, say so and show the list of open threads.
3. Show a short summary: the goal line, the `Next` list, and the
   `Open questions`.
4. Find out if this session is in the right place.
   - Run `pwd`. If it is the same as `cwd`, the session is in the right
     place.
   - If `cwd` does not exist, say that the folder does not exist.
   - If `cwd` exists and is not the same as `pwd`, check if it is a linked
     git worktree of this repository. Run
     `git -C <cwd> rev-parse --path-format=absolute --git-dir --git-common-dir`.
     If the two paths are different, it is a linked worktree. Then load
     the tool `EnterWorktree` with `ToolSearch` (`select:EnterWorktree`) if it
     is not loaded, and use it with the path `cwd`.
   - If the tool refuses, or `cwd` is not a linked worktree, the session
     cannot move. Do not enter `cwd` in any other way.
   - If the session is in `cwd`, run `git -C <cwd> branch --show-current`. If
     the result is different from `branch`, the branch changed.
5. If the session is not in the right place, or the branch changed, say so.
   Tell the user how to continue. For example: "Start claude in `<cwd>`, and
   run ctx-recall again." Then ask the user before you do the first item in
   `Next`.
6. If the session is in the right place, do the first item in `Next`. If the
   item needs a decision from the user, ask for the decision first.
7. Treat each line in `Established` as true only for the time of `updated`.
   If the work depends on a fact, check the fact again.

## At the end of the work

If the thread changed in this session, use `ctx-save` to update the same
file. Use the same ctx and the same slug. Do not make a second file.

## Rules

- Do not write or change any file in this skill, except through `ctx-save`.
- Do not change `~/.config/active-ctx`.
- Do not load a thread with `status: done`, unless the user gives its slug.

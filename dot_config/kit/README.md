# kit

kit is a command. It lists, stops, starts, and removes the custom programs of
this Mac. Each custom program is a member of kit.

The file `registry.toml` in this directory lists the members. The file
`kit.py` is the program. The command `kit` runs it. The command needs `uv`,
and `~/.local/bin` must be in the `PATH`.

## The commands

### `kit ls`

Show each member: its name, its state, its kinds, and what it does.

```console
$ kit ls
bb-prs     on      agent   Pick Bitbucket pull requests, and keep their cache warm
snapcal    on      script  Make calendar events from a screenshot
```

A member has one of three states.

| State | Meaning |
|---|---|
| `on` | kit did not stop the member. |
| `off` | kit stopped the member. The flag of the member or the global file says so. |
| `absent` | The member has a LaunchAgent, and this Mac has no plist for it. |

A LaunchAgent is a macOS job that runs in the background. A plist is the file
that describes it.

### `kit use`

Show each program that you can start, and how: its keys, its Alfred keywords,
or its terminal command. A program that only runs in the background is not in
the list. If a key needs Keyboard Maestro and Keyboard Maestro is not running,
the line has a warning.

```console
$ kit use
snapcal  on  Caps Lock + D · Alfred: snapcal  Make calendar events from a screenshot
```

### `kit off`

Stop all members, but not the core members. `kit off <name>` stops one
member. kit prints the failures. `kit off` with no name also prints a note
about the Claude mods.

```console
$ kit off
Claude mods stay on until they are removed.
$ kit off bb-prs
```

For a member that is `absent`, `kit off <name>` only sets the off flag.

The Karabiner profile `Kit off` exists only after the first `chezmoi apply`
with kit on each Mac. Before that, `kit off` reports a failure for the
profile, and the keys stay on.

### `kit on`

Start all members, except each member that you stopped by name.
`kit on <name>` starts one member.

```console
$ kit on
$ kit on bb-prs
```

### `kit check`

Find each program that no member lists. The first line, on the standard error
output, tells which registry and which repository the check used. kit prints
one line on the standard output for each problem.

```console
$ kit check
kit check: registry /Users/me/.config/kit/registry.toml, repository /Users/me/.local/share/chezmoi
dot_local/bin/executable_demo: no member has this file
```

### `kit remove <name>`

Remove one member. See "Remove a member" below.

```console
$ kit remove demo
Remove demo? [y/N] y
Moved dot_local/bin/executable_demo to archive/kit/demo/dot_local/bin/executable_demo
Added 1 target path to .chezmoiremove
Removed demo from dot_config/kit/registry.toml
Fix each line below. Then run chezmoi apply and kit check.
Search the repository for the command demo. kit finds only the lines with its path.
```

### Exit codes

| Code | Meaning |
|---|---|
| 0 | The command worked. |
| 1 | A step of `on` or `off` failed. `check` found a problem. A `remove` was declined, or it failed. |
| 2 | The member is not in the registry, or the registry is bad. A `remove` was refused. The command line is wrong. |

If a step fails for one member, kit goes on with the other members. kit
prints each failure on the standard error output.

## What `kit off` does

The kinds in the output of `kit ls` tell what `kit off` does for a member.

| Kind | What `kit off` does |
|---|---|
| agent | Disables the LaunchAgent and unloads it. |
| app | Quits the app. |
| karabiner | Selects the Karabiner profile `Kit off`. |
| stop | Runs the stop commands of the member. The member `ytm` stops the focus sound this way. |
| process | Asks each process to stop with the signal SIGTERM. |
| hook | The Claude hook exits at once, and does nothing. |
| alfred | Nothing. The workflow stays on. |
| script | Nothing. |

The menu apps of the members `gamekeys` and `displayctl` are login items, so
they open at each login. Each app reads the off flags when it opens. If its
member is off, the app closes at once. Thus the member stays off after a
login. The LaunchAgents need no check, because launchd does not start a
disabled agent. `kit on <name>` removes the flag first, then opens the app.

kit keeps one off flag for each member that you stop by name. The flag is a
file in `~/.local/state/kit/off.d/`. The file `~/.local/state/kit/off` means
that you ran `kit off` for all members. A hook or a chezmoi script reads
these files, so a member stays off after `chezmoi apply`.

While a member is off, launchd keeps its LaunchAgent disabled. If a command
or a menu action of the member starts the agent, it fails with an error from
launchctl. The error is not a message from kit. Run `kit on <name>` first.

`kit on` with no name removes the file `off`. Then it starts each member that
has no flag of its own. If the member `karabiner` is on, kit first selects the
Karabiner profile `Zaid`. A member that you stopped by name stays off until
you run `kit on <name>`. `kit on` with no name also clears the flag of a
member that is no longer in the registry.

## What stays on after `kit off`

- The core members: ssh-agent, op-sa-window, git-credential-op, git-sign,
  op-shim, secret-guard, and kit. Thus git, SSH, and 1Password work.
- Ghostty itself. The member `ghostty` stops only the LaunchAgent that
  starts Ghostty at login.
- The Alfred workflows. Their keywords still work.
- The Keyboard Maestro macros. Their sync file is in a cloud folder that the
  other Mac also uses. Thus a change here can also turn the macros off on the
  other Mac, so kit never changes Keyboard Maestro.
- The Claude mods. They load when Claude starts, so kit cannot stop them.
  `kit off` with no name prints a note about this.
- An open punch session continues. End it first, or let it end. kit does
  not end a session, because the end of a session writes your log.
- The commands that you type in a terminal.

To stop a core member, run `kit off <name>`.

## The way back when the keys are off

With the member `karabiner` off, Karabiner uses the profile `Kit off`. This
profile has no rules. No key starts a program or a script. Caps Lock, Tab,
and the layers are plain keys again. The device settings stay: the swaps of
modifier keys and the remaps of the mouse buttons.

To get back, run `kit on` in a terminal. kit selects the profile `Zaid`
again, and it starts the members.

1. Ghostty stays open after `kit off`. If a window of Ghostty is open, use it.
2. If no terminal is open, open one with Spotlight (Command+Space) or with
   the Dock.
3. Run `kit on`.
4. If the command `kit` is not found, run the program by its path:

   ```bash
   uv run --managed-python ~/.config/kit/kit.py on
   ```

If kit is off for all members, `kit on <name>` for a member that is not core
fails with this text. Run `kit on` with no name.

```text
kit is off for all members. Run: kit on
```

## The Alfred list

The Alfred workflow "kit" shows each member and its state. Type the keyword
`kit` in Alfred.

| Key | Result |
|---|---|
| Enter on a member | Turn the member off or on. |
| Tab on a member | Open the page of the member. |
| Enter on the first row | Turn all members off or on. |

- "What you can use" shows the same programs as `kit use`. Enter does the
  first of these that the program permits. The row tells which one.
  1. Start the program: with the `start` field of the member, or with the
     Alfred workflow if its keyword takes no text.
  2. Open the Alfred keyword, if the workflow needs text or shows a list.
  3. Copy the terminal command. Many of these commands need more words.

  A member with two or more Alfred keywords has one row for each keyword.
- To start a workflow, kit needs an external trigger in the workflow. Connect
  the trigger to the same objects as the keyword. With no trigger, Enter opens
  the keyword.
- Before kit turns all members off, the list asks one more time.
- A core member has a lock. The list cannot turn it off.
- If all members are off, only the first row turns them on.
- If a command fails, Alfred shows the failure as a notification.

The page of a member shows these rows:

- the switch of the member
- each action in the `actions` field of the member
- each keyword of its Alfred workflows. Enter opens Alfred with that keyword.
- "Show the files in Finder"

Each member has an icon. The list uses the first of these that exists:

1. the `icon` field of the member. The value is the path of an app or of an
   image.
2. the image `icons/<name>.png` in the directory of kit
3. the first app of the member
4. the icon of its first Alfred workflow
5. `icons/default.png`, a grey circle

To give a member its own image, add a PNG file with the name of the member
to `dot_config/kit/icons`.

To add an action, add a line to `actions` in the registry:

```toml
actions = ["Open the log | open ~/Library/Logs/gamekeys.log"]
```

The text before `|` is the label. The text after it is the command. A shell
runs the command.

`kit off` never changes an Alfred workflow, so the list works while all
members are off. It is a second way back.

The workflow is in the Alfred sync folder, not in this repository. Its two
scripts run `kit alfred <text>` and `kit do <row>`.

## Add a member

1. Add a `[[member]]` table to `registry.toml`. Use these fields.

   | Field | Meaning |
   |---|---|
   | `name` | Required. Use lowercase letters, digits, and hyphens. |
   | `about` | Required. One line about the program. |
   | `core` | `true` if `kit off` with no name must keep the member on. |
   | `agents` | The labels of the LaunchAgents. |
   | `apps` | The apps to quit on `off` and to open on `on`. |
   | `processes` | The process names that `off` stops with SIGTERM. |
   | `stop` | The command lines that `off` runs. Use it for a program that has its own stop command. |
   | `hooks` | The names of the Claude hook scripts: the file name without `executable_` and `.sh`. |
   | `alfred` | The bundle IDs of the Alfred workflows. A bundle ID is the name that identifies a workflow. kit never changes a workflow. |
   | `keys` | The keys that start the program, for example `hyper shift r`. The first word is the layer: `hyper`, `app`, `l1`, `l2`, or `l3`. `use` and `remove` print them. |
   | `start` | The command that Enter runs on the "What you can use" page. Use it for a program with no Alfred keyword that needs no text and no terminal. |
   | `files` | The chezmoi source paths. A directory covers its files. |
   | `deployed` | The paths on this Mac that chezmoi does not own. |
   | `karabiner` | `true` for the Karabiner member. |

   Each path in `files` belongs to one member only.

   No shell runs a command line of `stop`. kit splits it into words. kit
   expands only a leading `~` of the first word. A command stops after 30
   seconds.

2. If the program is a Claude hook, add this guard near the top of the script.
   Use the member name in place of `<name>`. `kit-is-off` reads the flag of
   the member, so the guard must give the member name.

   ```bash
   # kit: do nothing while this member is off. See ~/.config/kit/README.md.
   if "$HOME/.local/bin/kit-is-off" <name> 2>/dev/null; then exit 0; fi
   ```

3. If a chezmoi script loads a LaunchAgent, add this guard before the load.

   ```bash
   # kit: the member is off, so do not load the agent. See ~/.config/kit/README.md.
   if "$HOME/.local/bin/kit-is-off" <name> 2>/dev/null; then
     echo "<script>: <name> is off in kit, the agent is not loaded"
     exit 0
   fi
   ```

   The helper `kit-is-off [--core] <name>` exits with code 0 if the member is
   off. For a core member, add `--core`. Then the file `off` does not count,
   and only the flag of the member counts.

4. Run the check from the checkout that you edit. The command `kit` uses the
   deployed registry, so it does not see your change.

   ```bash
   cd dot_config/kit && uv run --managed-python --quiet kit.py check
   ```

   The first line shows which registry and which repository the check used.
   After that line, the check must print nothing.

5. Run the tests the same way. They fail if a program is not a member.

   ```bash
   cd dot_config/kit && uv run --managed-python --quiet --with pytest pytest -q
   ```

## The first `chezmoi apply` after an update of kit

chezmoi runs a `run_onchange_` script again when the text of the script
changes. An update of kit can change the guard of a script. Thus the first
`chezmoi apply` after the update runs each changed script again. If the
member of a script is on, its LaunchAgent loads again. The helper of
op-sa-window then starts with no tokens, so run `op-sa unlock` after the apply.

## What `kit check` finds

`kit check` prints one line for each of these problems:

- A file in the repository with a name like `com.zaid.<label>.plist` where no
  member has the LaunchAgent `<label>`.
- A Claude hook that the Claude settings name, where no member has the hook.
- A hook script in `files` with a guard line that does not give the member
  name to `kit-is-off`.
- A directory in `dot_claude/mods/` that no member lists.
- A file in `dot_local/bin/` or `dot_local/shims/` that no member lists. The
  check does not read `dot_local/bin/tests/`.
- A Swift file under `dot_config/` that no member lists.
- A `files` entry that does not exist.
- A path that two members hold.
- A line that names a path that is now only in `archive/kit/`. This happens
  after `kit remove`.
- On this Mac: a LaunchAgent in `~/Library/LaunchAgents/` or an Alfred
  workflow with a name that starts with `com.zaid.`, where no member lists it.

## Remove a member

Run `kit remove <name>`. kit asks `Remove <name>? [y/N]`. The option `--yes`
skips only this question. kit refuses to remove `kit`.

kit moves files. It does not delete them. kit does these steps:

1. Stop the member. If this fails, kit moves no file.
2. Move the files of the member to `archive/kit/<name>/` with `git mv`.
3. Add one line to `.chezmoiremove` for each tracked file that chezmoi
   deploys. kit never adds a line for a directory.
4. Move the `deployed` paths and the plist of each LaunchAgent to the Trash.
   Clear the disabled record of the LaunchAgent in launchd.
5. Remove the member from `registry.toml`. The off flag of the member stays.
6. Print each line in the repository that still names a moved file. Also
   print a reminder to delete the Alfred workflows and the Karabiner keys of
   the member.

`kit remove` changes the repository. Thus it reads and edits `registry.toml`
in the chezmoi source directory.

Then kit looks at the directories of the program in the home directory. If a
directory still holds files that chezmoi does not own, kit lists it. This is
a leftover directory. kit asks
you to select directories: type numbers, `all`, or Enter for none. kit asks
for a confirmation, then moves the selected directories to the Trash. With
`--yes` and no terminal, kit only lists the leftover directories.

kit changes only these things: the files of the member, `.chezmoiremove`,
and `registry.toml`. kit does not edit the Claude settings template,
`.chezmoiignore`, a `run_*` script, or the Karabiner configuration. kit
prints the lines that name the member, and you fix them. kit never makes a
commit.

`kit remove` cleans only this Mac. On another Mac, the plists that a script
copied stay, and the agents that launchd loaded keep running. On that Mac,
unload each agent with `launchctl bootout`, and move its plist to the Trash.
`kit check` on that Mac reports each plist that stays.

The next `chezmoi apply` deletes for good the deployed files that
`.chezmoiremove` lists. The source of each file stays in
`archive/kit/<name>/`. After `kit remove`, do these steps:

1. Fix each line that kit printed.
2. Run `chezmoi apply`.
3. Run `kit check`.
4. Make the commit yourself.

### If `kit remove` stops

- If the stop of the member fails, kit moves no file. Fix the cause, then
  run `kit remove <name>` again.
- If a `git mv` fails, or the list of tracked files fails, kit stops. The
  member stays in the registry. kit says that it stopped here. Run
  `kit remove <name>` again. kit skips each file that it moved already, and it
  finishes the work.
- If a later step fails, kit does the other steps, then prints what it did
  and the failures. If the failure is not about `registry.toml`, the member
  is out of the registry, so a second `kit remove <name>` fails. Run
  `git status`. Then finish the work by hand from the printed lines.
- If the failure is about `registry.toml`, the member is still in the
  registry. Run `kit remove <name>` again.

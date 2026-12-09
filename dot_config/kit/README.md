# kit

kit is a command. It lists, stops, starts, and removes the custom programs of
this Mac. Each custom program is a member of kit.

The file `registry.toml` in this directory lists the members. The file
`kit.py` is the program. The command `kit` runs it.

## The commands

| Command | What it does |
|---|---|
| `kit ls` | Show each member, its state, its kinds, and what it does. |
| `kit check` | Find each program that no member lists. |
| `kit off` | Stop all members, but not the core members. |
| `kit off <name>` | Stop one member. |
| `kit on` | Start all members. |
| `kit on <name>` | Start one member. |
| `kit remove <name>` | Remove one member from the repository and from this Mac. |

The state of a member is `on`, `off`, or `absent`. A LaunchAgent is a macOS
job that runs in the background. A member is `absent` if its LaunchAgent is
not installed on this Mac.

Example:

```bash
kit ls
kit off bb-prs
kit on bb-prs
```

If a command fails for one member, kit goes on with the other members. kit
prints each failure and exits with code 1.

## What `kit off` does

The kinds in the output of `kit ls` tell what `kit off` does for a member.

| Kind | What `kit off` does |
|---|---|
| agent | Disables the LaunchAgent and unloads it. |
| app | Quits the app. |
| karabiner | Selects the Karabiner profile `Kit off`. |
| km | Disables the Keyboard Maestro group `Chezmoi-Managed`. |
| hook | The Claude hook exits at once, and does nothing. |
| alfred | Nothing. The workflow stays on. |
| script | Nothing. |

Some members have two more fields. A member with `stop` has command lines,
and kit runs them. The member `ytm` stops the focus sound this way. A member
with `processes` has process names, and kit sends the signal SIGTERM to them.

kit keeps one off flag for each stopped member. The flag is a file in
`~/.local/state/kit/off.d/`. The file `~/.local/state/kit/off` means that you
ran `kit off` for all members. A hook or a chezmoi script reads these files,
so a member stays off after `chezmoi apply`.

`kit on` with no name removes the file `off`. It starts each member that you
did not stop by name. It also clears the off flag of a member that is no
longer in the registry. To start a member that you stopped by name, run
`kit on <name>`.

## What stays on after `kit off`

- The core members: ssh-agent, op-sa-window, git-credential-op, git-sign,
  op-shim, secret-guard, and kit. Thus git, SSH, and 1Password work.
- Ghostty itself. The member `ghostty` stops only the LaunchAgent that
  starts Ghostty at login.
- The Alfred workflows. Their keywords still work.
- The Claude mods. They load when Claude starts, so kit cannot stop them.
  `kit off` with no name prints a note about this.
- The commands that you type in a terminal.

To stop a core member, run `kit off <name>`.

## The way back when the keys are off

With the member `karabiner` off, Karabiner uses the profile `Kit off`. In
this profile, no custom key works.

Open a terminal and run `kit on`. kit selects the profile `Zaid` again. The
keys work, the LaunchAgents load, and the apps open.

If kit is off for all members, `kit on <name>` for a member that is not core
fails with this text:

```text
kit is off for all members. Run: kit on
```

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
   | `hooks` | The names that the Claude hook script gives to `kit-is-off`. |
   | `alfred` | The bundle IDs of the Alfred workflows. kit never changes a workflow. |
   | `keys` | The Karabiner keys. `remove` prints them. |
   | `files` | The chezmoi source paths. A directory covers its files. |
   | `deployed` | The paths on this Mac that chezmoi does not own. |
   | `karabiner` | `true` for the Karabiner member. |
   | `keyboard_maestro` | `true` for the Keyboard Maestro member. |

   Each path in `files` belongs to one member only.

2. If the program is a Claude hook, add this guard near the top of the script.
   Use the name from `hooks` in place of `<name>`.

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

4. Run `kit check`. It must print nothing.

The first `chezmoi apply` after a change to a guarded script runs that script
again.

## What `kit check` finds

`kit check` prints one line for each of these problems:

- A LaunchAgent plist, a Claude hook that the Claude settings name, a Claude
  mod, a file in `dot_local/bin/` or `dot_local/shims/`, or a Swift file that
  no member lists.
- An agent or an Alfred workflow on this Mac that no member lists.
- A path that two members hold.
- A `files` entry that does not exist.
- A line that names a path that is now only in `archive/kit/`. This happens
  after `kit remove`.

The tests in this directory run the checks of the repository. They fail if a
program is not a member.

## Remove a member

Run `kit remove <name>`. kit asks `Remove <name>? [y/N]`. The option `--yes`
skips only this question. kit refuses to remove `kit`.

kit does these steps:

1. Stop the member. If this fails, kit moves no file.
2. Move the files of the member to `archive/kit/<name>/` with `git mv`.
3. Add one line to `.chezmoiremove` for each tracked file. kit never adds a
   line for a directory.
4. Move the `deployed` paths and the LaunchAgent plist to the Trash. Clear
   the disabled record of the LaunchAgent in launchd.
5. Remove the member from `registry.toml`. The off flag of the member stays.
6. Print each line in the repository that still names a moved file. Also
   print a reminder to delete the Alfred workflows and the Karabiner keys of
   the member.

`kit remove` changes the repository. Thus it reads and edits `registry.toml`
in the chezmoi source directory.

Then, if a directory of the program in the home directory still holds files
that chezmoi does not own, kit lists it. This is a leftover directory. kit asks
you to select directories: type numbers, `all`, or Enter for none. kit asks
for a confirmation, then moves the selected directories to the Trash.

With `--yes` and no terminal, kit only lists the leftover directories.

kit never deletes a file for good. kit never edits a shared file. kit never
makes a commit. After `kit remove`, do these steps:

1. Fix each line that kit printed.
2. Run `chezmoi apply`.
3. Run `kit check`.
4. Make the commit yourself.

If kit stops half-way, run `kit remove <name>` again. It finishes the work.

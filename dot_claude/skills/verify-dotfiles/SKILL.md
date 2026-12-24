---
name: verify-dotfiles
description: Use when a change to this Mac's setup is ready and you are about to say that it works, commit it, or hand it back - Karabiner, hyper keys, Goku, AeroSpace, Alfred, Keyboard Maestro, Rex, tmux, nvim, Obsidian hotkeys, LaunchAgents, gamekeys, displayctl, punch, or any other chezmoi-managed file. Also use when a key, shortcut, panel, or script is "not working", "still not working", or works on one Mac and not on the other.
---

# Verify a dotfiles change

A correct source file does not prove that a change works. Prove each step
between the file and the thing that the person sees.

## The four steps

First, find the change in the diff or in the history. The four steps can also
pass for a key that did not change.

Do the steps in order. Stop at the first step that fails, and fix it.

1. **Deployed.** The file in the home directory agrees with the source.
2. **Loaded.** The program read the new file after the deploy.
3. **Reachable.** The key or event gets to this program. No other program or
   profile takes it first.
4. **Seen.** The action has the correct result.

### 1. Deployed

```bash
chezmoi --source <checkout> verify <target> && echo deployed
```

`<checkout>` is the worktree or the main checkout that holds the change.
Without `--source`, chezmoi compares with the main checkout and does not see a
worktree. For Karabiner, `<target>` is `~/.config/karabiner`. `goku` makes
`karabiner.json` from it, so this check does not cover that file. If the check fails, apply only that target. For the reason, see
"Deploy chain" in the `karabiner` skill.

If chezmoi does not manage the file, for example a file in the Obsidian vault,
read the file and find which program or plugin reads it.

### 2. Loaded

| Program | Load the change | Proof |
|---|---|---|
| Karabiner | `./build.sh`, scoped apply, `goku` | The rule is in `~/.config/karabiner/karabiner.json`. The last `Load` line in `~/.local/share/karabiner/log/console_user_server.log` is not earlier than the modification time of that file |
| AeroSpace | `aerospace reload-config` | Exit code 0. A window rule applies only to a new window |
| Rex | `rex config reload` | `rex config check` has exit code 0, and `rex keymap` shows the key |
| tmux | `tmux source-file ~/.tmux.conf` | `tmux list-keys` shows the key |
| Keyboard Maestro | `km-apply` | See the `keyboard-maestro` skill |
| LaunchAgent | `launchctl kickstart -k gui/$(id -u)/<label>` | `launchctl print gui/$(id -u)/<label>` shows `state = running` and a new `pid` |
| Obsidian | Ask me to reload it with cmd+R. Obsidian can overwrite its JSON files while it runs | I confirm, or the Obsidian process started after the file changed |
| Alfred | No reload for a script | Run the script from the shell with the same arguments |

`rex` is not in the `PATH` outside a Rex pane. Do not run
`/Applications/Rex.app/Contents/MacOS/rex`, because that is the app and it does
not exit. Use this binary:

```bash
REX="$HOME/Library/Application Support/com.superlogical.rex/RexServer/Versions/Current/Rex Server.app/Contents/MacOS/rex"
```

### 3. Reachable

Do this step for each key, and for each part of a sequence such as
ctrl+space then f. Karabiner sees a key first. Then the global hotkeys
get it: AeroSpace, Alfred, and Keyboard Maestro. The app in front gets it last.

First, decide which Karabiner profile is active when I use the key. gamekeys
selects `WoW` or `Game` while a game is in front, and `Zaid` at other times. A
rule in one profile does not exist in the others. This command shows only the
profile that is active now:

```bash
/Applications/Karabiner-Elements.app/Contents/Helpers/karabiner_cli --show-current-profile-name
```

Then look for each owner of the key. Do the same query for the key that makes
the modifier. For a hyper key, use `K=caps_lock`, because Caps Lock is hyper in
`Zaid` and Ctrl+Shift in `WoW`. A rule with conditions applies only in some
apps or layers.

```bash
# Karabiner: each rule for the key: profile, modifiers, conditions, action.
K=f2; jq -r --arg k "$K" '.profiles[] | .name as $p | .complex_modifications.rules[]?
  .manipulators[] | select(.from.key_code == $k)
  | [$p, (.from.modifiers.mandatory // [] | join("+")),
     (.conditions // [] | tostring), (.to | tostring)] | @tsv' \
  ~/.config/karabiner/karabiner.json

# Obsidian: each command with a hotkey.
jq -r 'to_entries[] | .key as $c | .value[] | "\(.modifiers | join("+"))+\(.key)\t\($c)"' \
  ~/vaults/Polaris/.obsidian/hotkeys.json

# Alfred: each workflow with a hotkey.
for f in ~/Documents/alfred-sync/Alfred.alfredpreferences/workflows/*/info.plist; do
  plutil -convert json -o - "$f" 2>/dev/null | jq -r '.name as $n | .objects[]?
    | select(.type == "alfred.workflow.trigger.hotkey" and .config.hotstring != null)
    | "\($n)\t\(.config.hotstring)\tmod=\(.config.hotmod)"'
done
```

Use `rex keymap` for Rex, and `~/.config/aerospace/aerospace.toml` for
AeroSpace. For Keyboard Maestro, see the `keyboard-maestro` skill. The Obsidian
query shows only the custom hotkeys, not the defaults. If two programs own the key, the first one in the order gets it.

### 4. Seen

Run the action itself, not only its parts. Run the command that the rule runs,
then examine the log, the window, or the file that it changes. The logs are in
`~/Library/Logs/<program>.log`. If the program has tests or a `selftest`
command, run them also.

If the action shows something on my screen, makes a sound, or starts a mode,
do not run it while I use the Mac. Put it in "Not verified".

You cannot do these checks. Ask me to do them:

- **Press a key.** Karabiner ignores synthetic key presses.
- **Open Alfred while I use the Mac.** It takes the keys that I type. Do one or
  two checks on the screen at most.
- **Do a test on the live tmux or Rex server** that kills, moves, or switches
  objects. Use a separate server. See `AGENTS.md` in the chezmoi repository.

## Two Macs

`aqua` and `onyx` have separate deployed files and separate programs. A push
does not change the other Mac. If the change is for both, do the four steps on
each. If you did one Mac only, put the other one in "Not verified".

## The report

End with this block. Write one line for each key, panel, or script that you
changed. Do not write "works" for a line in "Not verified".

```text
Verified on <Mac>:
- <key or script>: <what each step showed>
Not verified:
- <what is left>. In <app>, do <action>. Expect <result>.
```

Each line in "Not verified" gives the app to be in, the action, and the result
to expect. If nothing is left for me to check, write "Not verified: nothing".

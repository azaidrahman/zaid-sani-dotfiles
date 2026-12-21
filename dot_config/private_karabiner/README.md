# Karabiner Configuration

Goku-based Karabiner-Elements config managed by chezmoi.

## Directory Structure

```
├── karabiner.base.edn     # Main config (edit this)
├── layers.edn             # Layer rules (auto-generated sections)
├── karabiner.edn          # Generated — don't edit directly
├── private_karabiner.json # Compiled output — don't edit
├── config/                # YAML definitions (edit these)
│   ├── help-text.yaml     # App launcher + workspace shortcuts
│   ├── shortcuts.yaml     # Shortcut layers (l1/l2/l3)
│   └── hyperkeys.yaml     # Hyper navigation reference
├── lib/                   # Shared Python modules
│   ├── parser.py          # YAML parsing, QWERTY sort, help text
│   ├── pool.py            # F-key pool management
│   └── generator.py       # EDN rule generation
├── scripts/
│   ├── generate.py        # Main generator entry point
│   ├── show-time.sh       # Time HUD launcher
│   └── time-hud           # Compiled time HUD binary
├── src/                   # Swift sources (compile when needed)
│   ├── awake-hud.swift    # Keep-awake badge (run by ~/.local/bin/awake)
│   ├── help-hud.swift
│   ├── time-hud.swift
│   ├── ytm-hud.swift      # YouTube Music volume and seek HUD (run by ~/.local/bin/ytm)
│   └── corner-card.swift  # Punch section and YouTube Music mini player (run by the LaunchAgent com.zaid.corner-card)
└── data/
    └── fkey-pool.json     # Persistent F-key slot assignments
```

## Prerequisites

- [uv](https://docs.astral.sh/uv/) (Python package runner — handles PyYAML automatically)
- [goku](https://github.com/yqrashawn/GokuRakuJoudo) (EDN → Karabiner JSON compiler)
- [chezmoi](https://chezmoi.io/) (dotfile manager)

## Building

```bash
./build.sh           # merge layers + generate from YAML + goku
chezmoi apply        # deploy to ~/.config/karabiner/
goku                 # recompile (reads from deployed path)
```

`uv run` handles Python dependencies (PyYAML) automatically — no venv or pip needed.

**Important:** goku reads from `~/.config/karabiner/karabiner.edn`, not the chezmoi source. Always `chezmoi apply` before running `goku` separately.

## Game profile

The `gamekeys` agent turns off the keybinds while a game is in front. It
selects the "Game" profile, and it selects the "Zaid" profile again when a
different app comes to the front. An app is a game if macOS puts it in a games
category, or if it supports Game Mode. World of Warcraft is a game. Its
launcher and Battle.net are not.

The `gamekeys` agent is on aqua only. On other machines, chezmoi does not
deploy it, and the install script removes an earlier install.

The "Game" profile has no complex rules. It keeps the modifier swaps of each
keyboard. It does not keep the remaps of the mouse buttons. `run_onchange_after_goku.sh`
makes the profile from the device settings of the "Zaid" profile.

### WoW profile

World of Warcraft gets its own "WoW" profile. The profile has the same device
settings as the "Game" profile. It has only the rules with the `:WoW` tag in
`karabiner.base.edn`. Before goku runs, `run_onchange_after_goku.sh` adds the
profile to `karabiner.json` if it is not there. goku stops if a profile is
missing.

WoW binds only Shift, Ctrl, and Alt. The left pinky holds Shift, Caps Lock,
or Tab. The thumb holds the key next to the space bar, which sends Alt. One
pinky key and the thumb give all 8 sets of binds:

| Pinky key | Sends | Tap | Alone | With the thumb (Alt) |
|---|---|---|---|---|
| None | — | — | `1` | `ALT-1` |
| Shift | Shift | — | `SHIFT-1` | `ALT-SHIFT-1` |
| Tab | Ctrl | `TAB` | `CTRL-1` | `ALT-CTRL-1` |
| Caps Lock | Ctrl+Shift | `NUMPADDIVIDE` | `CTRL-SHIFT-1` | `ALT-CTRL-SHIFT-1` |

A tap sends its key when you release the key. The bottom-left keys keep their
device swaps, so Command+Tab still works in the game.

Caps Lock+F sends hyper+F. This key opens the Window Peek switcher in Alfred,
the same as in the "Zaid" profile. Thus `CTRL-SHIFT-F` is not a bind from Caps
Lock. Caps Lock sends the right Ctrl and Shift keys, and Tab+Shift sends the
left keys. Thus Tab+Shift+F still sends `CTRL-SHIFT-F`.

Right Option and Left Option work the same as in the "Zaid" profile. Right
Option opens the app launcher, and Left Option opens the workspace layer of
AeroSpace. The build copies the rules of the two layers from `config/app.yaml`
and `config/help-text.yaml` into the "WoW" profile. Each change to those files
thus also changes WoW. The triggers are in `karabiner.base.edn`.

Left Option is the thumb Alt of WoW. Thus `ALT-1`, `ALT-Q`, and the other keys
of the workspace layer go to AeroSpace, not to the game. Bind those actions in
the game to keys that the workspace layer does not use.

If an app opens from the game, gamekeys selects the "Zaid" profile while you
still hold Right Option. That profile does not see the release of the key.
Thus gamekeys sets the variable of the app launcher to 0 after it leaves a game
profile.

OpenLogi, not Karabiner, controls the MX Master 3. In WoW, the back and
forward buttons send mouse buttons 4 and 5 (BUTTON4 and BUTTON5 in WoW). The
gesture button sends F8. See `dot_config/openlogi/`.

A game controller in the menu bar comes from `~/Applications/gamekeys.app`.
The dot after the controller shows game mode:

- Green: a game is in front, and the keybinds are off.
- Red: the keybinds are on.
- Gray: the agent does not run, or Karabiner does not answer.
- Yellow: a menu action runs.

The menu can stop, start, or restart the agent. "Copy Log for Claude" copies
the state and the end of the log.

The source is `dot_config/gamekeys/`. The log is `~/Library/Logs/gamekeys.log`.
If the keybinds stay off, use "Restart Agent" in the menu.

## Layers

### App Launcher (Right Option)

Hold Right Option to activate. Press keys to launch apps.

**Edit:** `config/help-text.yaml` under `app:`

```yaml
app:
  # key | label | app name
  - w | WA | Whatsapp
  - W | messages | Messages    # uppercase = shift+key
  - ⇧1 | win(work) | sh:...    # ⇧ = shift, for keys without uppercase
  - \ | switch | !Cgrave_accent_and_tilde  # !Command = goku key combo
```

### Workspace (Left Option)

Hold Left Option + key for aerospace window management.

**Edit:** `config/help-text.yaml` under `workspace:` and `workspace-shift:`

```yaml
workspace:
  # key | label | aerospace command
  - h | ← | focus --boundaries-action wrap-around-the-workspace left

workspace-shift:
  # key | label | aerospace command (opt+shift+key)
  - h | mv← | move left
```

### Shortcut Layers (l1/l2/l3)

Triggered by modifier + Right Option:
- **l1:** Shift + Right Option
- **l2:** Ctrl + Right Option
- **l3:** Cmd + Right Option

**Edit:** `config/shortcuts.yaml`

```yaml
l1:
  - o | 1p | 1Password quick access
  - p | dot | chezmoi dotfiles
```

Keys are auto-assigned to F-key combos (persisted in `data/fkey-pool.json`). Adding entries won't reshuffle existing assignments.

### Hyper Navigation (CapsLock)

CapsLock held = Hyper (right modifiers). Provides vim-style navigation.

**Edit:** `config/hyperkeys.yaml` — **declarative**: generates both EDN rules and help overlay.

```yaml
hyper:
  h:
    -: left_arrow                   # ←
    shift: "!TStab"                 # prevTab
    cmd: "!Sleft_arrow"             # sel
    opt: "!Oleft_arrow"             # word
    opt+cmd: "!OSleft_arrow"        # selWord
```

- `-` is the base hyper+key action
- Other keys are extra modifiers on top of hyper
- The `# comment` becomes the help overlay label
- Actions can be sequences: `["!Sdown_arrow", "!Sdown_arrow", "!Sdown_arrow"]`
- `misc` section defines help-only entries (rules stay in `karabiner.base.edn`)

## Interactive: `add-keymap`

Instead of hand-editing YAML, run the wizard to add a keymap to any layer:

```bash
./scripts/executable_add-keymap     # or, once deployed: ~/.config/karabiner/scripts/add-keymap
```

It prompts for layer → key (with validation + collision check) → target, writes the
right YAML, runs `./build.sh`, reports the assigned key/F-key combo, and offers to
`chezmoi apply && goku`.

For shortcut layers (l1/l2/l3) you can pick an auto-assigned **F-key combo** (to bind
in Alfred/Keyboard Maestro) or a **direct action** (`open:App`, `open-id:bundle.id`, `sh:command`, or a raw goku combo).
Use `open-id:` when the app has a different name on each Mac. For example,
`open-id:com.openai.codex` opens Codex, also where the app is named ChatGPT.
Use `sh:` to run a shell command. Karabiner runs the command with `/bin/sh` and a
minimal PATH, so write the full path. For example, `sh:~/.local/bin/ytm next`
goes to the next track in YouTube Music.

### One-liner (non-interactive)

Pass `-layer` to skip all prompts — for scripts and AI agents. It validates, edits
the YAML, builds, prints the resulting mapping, and (with `-deploy`) applies + recompiles.
Collisions error unless `-overwrite` is given. Run `add-keymap -h` for full flag docs.

```bash
add-keymap -layer l2 -key g -label gemini                  # auto F-key combo
add-keymap -layer l1 -key d -label dots -action open:Finder
add-keymap -layer app -key V -label arc -action Arc        # uppercase = shift+V
add-keymap -layer workspace -key h -label 'mv←' -action 'move left' -shift
add-keymap -layer hyper -key m -mod cmd -label spot -action '!Cspacebar'
add-keymap -layer l3 -key '[' -label prev -action '!Sf13' -overwrite -deploy
```

`-action` semantics per layer: **app** = app name or `!gokuCombo`; **workspace** =
aerospace command (`-shift` writes the opt+shift variant); **l1/l2/l3** = omit for an
F-key pool slot, or `open:App` / `open-id:bundle.id` / `sh:command` / `!gokuCombo` for a direct action; **hyper** = a goku
key code or comma-separated sequence, placed under `-mod` (default `-`).

**Rebuild the binary after changing Go source** (`src/add-keymap/`):

```bash
./src/add-keymap/build.sh
```

Requires Go (build-time only; the committed binary needs nothing at runtime). The
wizard resolves the chezmoi *source* dir via `chezmoi source-path`; set
`ADDKEYMAP_SOURCE=/path/to/dir` to override (used for testing).

## Help Overlays

Press `/` while in any layer to show its help overlay. Release to dismiss.

| Layer     | Trigger                     |
|-----------|-----------------------------|
| App       | Right Option, then `/`      |
| L1        | Shift+RightOpt, then `/`    |
| L2        | Ctrl+RightOpt, then `/`     |
| L3        | Cmd+RightOpt, then `/`      |
| Workspace | Left Option + `/`           |
| Hyper     | CapsLock + `/`              |

Comments in YAML files create `\n`-separated sections in the help overlay.

### Key search (Ctrl+Shift+/)

Press Ctrl+Shift+`/` to open a fuzzy search HUD over all layers. Type to
filter, press Esc to close. Press Ctrl+Shift+`/` again to toggle it off.

The HUD reads `data/keymap-index.tsv`. The build step (`generate.py`) writes
this file from all the layer YAML files and from `config/extras.yaml`.

The F-keys tab reads `data/fkey-index.tsv`. The build step writes it from the
shortcut rules in `karabiner.edn`, so it shows the F-keys that Karabiner sends.
Each labelled layer key appears once, with its modifiers. Keys with a direct
action (`open:` or a `!` combo) are left out, because they do not send an F-key.
A hyper key that sends F13 to F20 also appears, with the layer `hyper`.
The extras file lists the hand-written bindings from `karabiner.base.edn`.
It is for the search index only — it does not generate rules. When you add
a hand-written rule to `karabiner.base.edn`, mirror it in `extras.yaml`. The launcher
(`scripts/show-key-search.sh`) compiles `src/key-search-hud.swift` on the
first run and after a source change.

## Adding a New Layer

1. Add section to `config/shortcuts.yaml` (e.g., `l4:`)
2. Add layer definition to `lib/generator.py` `LAYERS` dict
3. Add trigger rule to `karabiner.base.edn` (modifier + right_option)
4. Add `/` help rule to `karabiner.base.edn`
5. Run `./build.sh`

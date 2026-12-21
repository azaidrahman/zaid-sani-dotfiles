"""EDN rule generation for app-launch, shortcut layers, workspace, and hyper."""
import re, yaml, os
from .parser import parse_entry, qwerty_pos, help_text, help_text_grouped, GOKU_NAMES
from .pool import slot_to_combo, get_or_assign, POOL_SIZE

# layer -> (from_modifier, condition_var, description)
LAYERS = {
    'l1': ('!S', 'shortcut-l1', 'Shortcut Layer 1 (Shift+RightOpt)'),
    # #O = left_option optional, so l2 keys fire from either trigger:
    # LeftCtrl+RightOpt or LeftCtrl+LeftOpt (see karabiner.base.edn).
    'l2': ('!T#O', 'shortcut-l2', 'Shortcut Layer 2 (Ctrl+Opt)'),
    'l3': ('!C', 'shortcut-l3', 'Shortcut Layer 3 (Cmd+RightOpt)'),
}


# -- App-launch rules ---------------------------------------------------------

def shifted_base(key):
    """Return the unshifted key of a shifted key, or None.

    An uppercase letter ("W") is a shifted letter. "⇧" before a key ("⇧1")
    is the shifted variant of keys that have no uppercase, such as digits.
    """
    if key.isalpha() and key.isupper():
        return key.lower()
    if len(key) == 2 and key[0] == '⇧':
        return key[1]
    return None


def make_rule(key, label, app):
    base = shifted_base(key)
    from_key = f":!S{GOKU_NAMES.get(base, base)}" if base else f":{GOKU_NAMES.get(key, key)}"
    if app and app.startswith('!'):
        to_part = f":{app}"
    elif app and app.startswith('sh:'):
        # sh: prefix runs the rest of the field as a shell command
        to_part = f'"{app[3:]}"'
    elif app:
        to_part = f'[:open "{app}"]'
    else:
        to_part = f'[:open "{label}"]'
    inner = f"[{from_key} {to_part}"
    return f"    {inner:<38s}:app-launch]"


def extract_edn_keys(existing_block):
    active = {}
    commented = {}
    if not existing_block:
        return active, commented
    for line in existing_block.split('\n'):
        stripped = line.strip()
        m = re.match(r'\[:(!S)?([a-z0-9])\s', stripped)
        if m:
            active[edn_key(m)] = stripped
            continue
        m = re.match(r';+\s*\[:(!S)?([a-z0-9])\s', stripped)
        if m:
            commented[edn_key(m)] = stripped.lstrip('; ')
    return active, commented


def edn_key(m):
    """Return the YAML key of an EDN rule match: "w", "W", "1", or "⇧1"."""
    key = m.group(2)
    if m.group(1) != '!S':
        return key
    return key.upper() if key.isalpha() else f'⇧{key}'


def generate_app_rules(entries, existing_block):
    warnings = []
    new_keys = set()
    shifted, unshifted = [], []

    for entry in entries:
        key, label, app = parse_entry(entry)
        new_keys.add(key)
        rule = make_rule(key, label, app)
        if shifted_base(key):
            shifted.append((key, rule))
        else:
            unshifted.append((key, rule))

    shifted.sort(key=lambda x: qwerty_pos(x[0]))
    unshifted.sort(key=lambda x: qwerty_pos(x[0]))

    active, commented = extract_edn_keys(existing_block)
    removed_shifted, removed_unshifted = [], []

    for key, rule_line in active.items():
        if key not in new_keys:
            warnings.append(f"  COMMENTING OUT: '{key}' active in EDN but missing from YAML -> {rule_line}")
            entry = (key, f"    ; {rule_line}")
            if shifted_base(key):
                removed_shifted.append(entry)
            else:
                removed_unshifted.append(entry)

    for key, rule_line in commented.items():
        if key not in new_keys:
            entry = (key, f"    ; {rule_line}")
            if shifted_base(key):
                removed_shifted.append(entry)
            else:
                removed_unshifted.append(entry)

    all_edn_keys = set(active) | set(commented)
    for key in sorted(new_keys - all_edn_keys, key=qwerty_pos):
        warnings.append(f"  NEW RULE: '{key}' in YAML but not yet in EDN -> will be added")

    removed_shifted.sort(key=lambda x: qwerty_pos(x[0]))
    removed_unshifted.sort(key=lambda x: qwerty_pos(x[0]))

    lines = ['    ;; Shifted shortcuts']
    lines += [r for _, r in shifted]
    lines += [r for _, r in removed_shifted]
    lines += ['']
    lines += ['    ;; Unshifted shortcuts']
    lines += [r for _, r in unshifted]
    lines += [r for _, r in removed_unshifted]
    return '\n'.join(lines), warnings


# -- Shortcut layer rules -----------------------------------------------------

def direct_to(action):
    """Goku `to` for a direct shortcut action, or None for an F-key pool entry.

    open:App          -> open -a (by app name)
    open-id:bundle.id -> open -b (by bundle id; works when the app name differs per Mac)
    sh:command        -> a shell command (Karabiner runs it with /bin/sh and a minimal PATH)
    !gokuCombo        -> the combo itself
    """
    if not action:
        return None
    if action.startswith('open:'):
        return f'[:open "{action[len("open:"):]}"]'
    if action.startswith('open-id:'):
        return f'[:open-id "{action[len("open-id:"):]}"]'
    if action.startswith('sh:'):
        cmd = action[len('sh:'):].strip().replace('\\', '\\\\').replace('"', '\\"')
        return f'"{cmd}"'
    if action.startswith('!'):
        return f':{action}'
    return None


def generate_layer(pool_map, layer_name, entries):
    """Generate a complete Goku rule block for a shortcut layer."""
    from_mod, condition, des = LAYERS[layer_name]
    n = layer_name[-1]

    pool_entries = []   # (key, label, action=None) — go through fkey pool
    direct_rules = []   # (key, label, goku_to) — emit directly without pool

    for entry in entries:
        key, label, action = parse_entry(entry)
        gk = GOKU_NAMES.get(key, key)
        from_str = f":{from_mod}{gk}"
        goku_to = direct_to(action)
        if goku_to:
            direct_rules.append((key, label, from_str, goku_to))
        else:
            pool_entries.append((key, label))

    # Pool-based entries
    parsed = []
    for key, label in pool_entries:
        slot = get_or_assign(pool_map, layer_name, key)
        parsed.append((slot, key, label))
    parsed.sort()

    rule_lines = []
    current_fkey = None
    for slot, key, label in parsed:
        fkey, human_mod, goku_mod = slot_to_combo(slot)

        if fkey != current_fkey:
            if rule_lines:
                rule_lines.append('')
            rule_lines.append(f'    ;; --- {fkey.upper()} ---')
            current_fkey = fkey

        gk = GOKU_NAMES.get(key, key)
        human = f"{human_mod}{fkey.upper()}"
        goku_to = f":{goku_mod}{fkey}" if goku_mod else f":{fkey}"
        from_str = f":{from_mod}{gk}"

        if len(gk) > 1:
            rule = f"    [{from_str:<28s}{goku_to:<15s}:{condition}]   ;; {key} -> {human} ({label})"
        else:
            rule = f"    [{from_str:<10s}{goku_to:<15s}:{condition}]   ;; {key} -> {human} ({label})"
        rule_lines.append(rule)

    # Direct-action entries (appended after pool entries)
    if direct_rules and rule_lines:
        rule_lines.append('')
        rule_lines.append('    ;; --- direct actions ---')
    elif direct_rules:
        rule_lines.append('    ;; --- direct actions ---')
    for key, label, from_str, goku_to in sorted(direct_rules, key=lambda x: qwerty_pos(x[0])):
        gk = GOKU_NAMES.get(key, key)
        if len(gk) > 1:
            rule = f"    [{from_str:<28s}{goku_to:<15s}:{condition}]   ;; {key} (direct: {label})"
        else:
            rule = f"    [{from_str:<10s}{goku_to:<15s}:{condition}]   ;; {key} (direct: {label})"
        rule_lines.append(rule)

    header = f';; BEGIN SHORTCUT-LAYER-{n} (auto-generated from config/shortcuts.yaml)'
    footer = f';; END SHORTCUT-LAYER-{n}'

    if not rule_lines:
        return f'{header}\n{footer}'

    lines = [header]
    lines.append(f'  {{:des "{des}"')
    lines.append('   :rules')
    lines.append(f'   [{rule_lines[0].lstrip()}')
    for rl in rule_lines[1:]:
        lines.append(rl)
    lines.append('   ]}')
    lines.append(footer)
    return '\n'.join(lines)


def print_mapping(pool_map, layer_name, entries):
    """Print a human-readable mapping table for a layer."""
    _, _, des = LAYERS[layer_name]
    parsed = []
    for entry in entries:
        key, label, desc = parse_entry(entry)
        slot = pool_map.get(f"{layer_name}:{key}")
        if slot is None:
            continue
        fkey, human_mod, _ = slot_to_combo(slot)
        human = f"{human_mod}{fkey.upper()}"
        parsed.append((slot, key, human, label, desc or ''))
    parsed.sort()

    if not parsed:
        return

    print(f"\n  {des}:")
    for _, key, human, label, desc in parsed:
        desc_str = f'  ({desc})' if desc else ''
        print(f"    {key:<6s} -> {human:<24s} {label}{desc_str}")


# -- Shortcut layer direct actions --------------------------------------------

def generate_shortcut_direct_rules(shortcut_sections):
    """Generate direct-action rules for shortcut layer entries with open:/! actions.

    These are injected into the Global app shortcut rule block, which appears
    before the static layer blocks in layers.edn — so they take precedence.
    """
    lines = []
    for ln in sorted(LAYERS.keys()):
        from_mod, condition, _ = LAYERS[ln]
        entries = shortcut_sections.get(ln, [])
        for entry in entries:
            key, label, action = parse_entry(entry)
            if not action:
                continue
            gk = GOKU_NAMES.get(key, key)
            from_str = f":{from_mod}{gk}"
            to_str = direct_to(action)
            if not to_str:
                continue
            w = 28 if len(gk) > 1 else 10
            lines.append(f'    [{from_str:<{w}s}{to_str:<19s} :{condition}]   ;; {ln}+{key} → {action}')

    header = ';; BEGIN SHORTCUT-DIRECT (auto-generated from config/shortcuts.yaml)'
    footer = ';; END SHORTCUT-DIRECT'
    if not lines:
        return f'{header}\n{footer}'
    return header + '\n' + '\n'.join(lines) + '\n' + footer


# -- Workspace rules (aerospace CLI) ------------------------------------------

def generate_workspace_rules(ws_entries, ws_shift_entries):
    """Generate workspace rules: opt+key -> aerospace CLI via :aero template."""
    lines = []

    if ws_entries:
        lines.append('    ;; opt+key')
        for entry in ws_entries:
            key, label, command = parse_entry(entry)
            gk = GOKU_NAMES.get(key, key)
            from_str = f":!O{gk}"
            to_str = f'[:aero "{command}"]'
            if len(gk) > 1:
                lines.append(f'    [{from_str:<28s}{to_str}]  ;; {label}')
            else:
                lines.append(f'    [{from_str:<10s}{to_str}]  ;; {label}')

    if ws_shift_entries:
        if lines:
            lines.append('')
        lines.append('    ;; opt+shift+key')
        for entry in ws_shift_entries:
            key, label, command = parse_entry(entry)
            gk = GOKU_NAMES.get(key, key)
            from_str = f":!OS{gk}"
            to_str = f'[:aero "{command}"]'
            if len(gk) > 1:
                lines.append(f'    [{from_str:<28s}{to_str}]  ;; {label}')
            else:
                lines.append(f'    [{from_str:<10s}{to_str}]  ;; {label}')

    return '\n'.join(lines)


# -- Help text block -----------------------------------------------------------

# -- Hyper navigation (declarative from YAML) ---------------------------------

# Modifier name -> goku prefix (added before QWER)
HYPER_MODS = {
    '-':          '',
    'shift':      '!S',
    'cmd':        '!C',
    'opt':        '!O',
    'ctrl':       '!T',
    'opt+cmd':    '!OC',
    'cmd+opt':    '!OC',
    'ctrl+shift': '!TS',
    'shift+ctrl': '!TS',
    'ctrl+cmd':   '!CT',
    'cmd+shift':  '!CS',
    'opt+shift':  '!OS',
}

# Modifier name -> symbol for help overlay
HYPER_MOD_SYMBOLS = {
    '-': '', 'shift': '⇧', 'cmd': '⌘', 'opt': '⌥', 'ctrl': '⌃',
    'opt+cmd': '⌥⌘', 'cmd+opt': '⌥⌘', 'ctrl+shift': '⌃⇧',
    'shift+ctrl': '⌃⇧', 'ctrl+cmd': '⌃⌘', 'cmd+shift': '⌘⇧',
    'opt+shift': '⌥⇧',
}


def load_hyperkeys(path):
    """Load hyperkeys.yaml with full YAML parser (nested structure)."""
    if not os.path.exists(path):
        return {}, {}, {}
    with open(path) as f:
        data = yaml.safe_load(f)
    # Also extract # comments for help labels and descriptions
    labels, descs = _extract_labels(path)
    return data or {}, labels, descs


def _extract_labels(path):
    """Extract inline # comments, keyed by (section, key, modifier).

    A comment is '# label' or '# label | description'. The short label goes on
    the keycap of the key search HUD (7 characters show). The description goes
    in the help overlay and in the action column of the key search HUD.
    Returns (labels, descs).
    """
    labels = {}
    descs = {}
    section = None
    current_key = None
    section_indent = None
    key_indent = None
    with open(path) as f:
        for line in f:
            raw = line.rstrip('\n')
            stripped = raw.strip()
            if not stripped or stripped.startswith('#'):
                continue
            indent = len(raw) - len(raw.lstrip())
            m_header = re.match(r'^"?(\w[\w-]*|[^\s":#])"?:\s*$', stripped)
            if m_header:
                if section_indent is None or indent <= section_indent:
                    # Section header (e.g., "hyper:")
                    section = m_header.group(1)
                    section_indent = indent
                    key_indent = None
                    current_key = None
                elif section and (key_indent is None or indent <= key_indent):
                    # Key header (e.g., "  h:" or "    h:")
                    current_key = m_header.group(1)
                    key_indent = indent
                continue
            # Modifier line with comment (e.g., '    -: left_arrow  # ←')
            m = re.match(r'^([\w+\-]+):\s*.+?#\s*(.+)$', stripped)
            if m and section and current_key:
                mod = m.group(1)
                label, sep, desc = m.group(2).partition(' | ')
                labels[(section, current_key, mod)] = label.strip()
                if sep:
                    descs[(section, current_key, mod)] = desc.strip()
    return labels, descs


def generate_hyper_rules(hyper_data, labels):
    """Generate Goku EDN rules from hyper YAML data."""
    hyper_keys = hyper_data.get('hyper', {})
    if not hyper_keys:
        return ''

    rule_lines = []
    for key, mappings in hyper_keys.items():
        gk = GOKU_NAMES.get(key, key)
        rule_lines.append(f'    ;; {key}')
        for mod, action in mappings.items():
            goku_prefix = HYPER_MODS.get(mod, '')
            from_str = f":{goku_prefix}QWER{gk}" if goku_prefix else f":!QWER{gk}"
            label = labels.get(('hyper', key, mod), '')
            comment = f'  ;; {label}' if label else ''

            if isinstance(action, list):
                to_str = '[' + ' '.join(f':{a}' if not a.startswith(':') else a for a in action) + ']'
            elif action.startswith('!') or action.startswith(':'):
                to_str = f':{action}' if not action.startswith(':') else action
            else:
                to_str = f':{action}'

            rule_lines.append(f'    [{from_str:<18s}{to_str}]{comment}')
        rule_lines.append('')

    # Wrap in EDN block
    header = ';; BEGIN HYPER-RULES (auto-generated from config/hyperkeys.yaml)'
    footer = ';; END HYPER-RULES'
    lines = [header]
    lines.append('  {:des "Hyper Navigation"')
    lines.append('   :rules')
    lines.append(f'   [{rule_lines[0].lstrip()}')
    for rl in rule_lines[1:]:
        lines.append(rl)
    # Add the / help trigger
    lines.append('    ;; / = show hyper help (hold to view, release to dismiss)')
    lines.append('    [:!QWERslash :show-hyper-help nil {:afterup :clear-hyper-help}]')
    lines.append('   ]}')
    lines.append(footer)
    return '\n'.join(lines)


def generate_hyper_help(hyper_data, labels, descs=None, km_hotkeys=()):
    """Generate concise help text: one line per key, modifiers inline.

    The overlay has space, so it shows the description when there is one.
    The hyper hotkeys of Keyboard Maestro macros follow the hyperkeys.yaml keys.
    """
    descs = descs or {}
    hyper_keys = hyper_data.get('hyper', {})
    misc_keys = hyper_data.get('misc', {})

    key_lines = []
    for key, mappings in hyper_keys.items():
        line = _help_key_line('hyper', key, mappings, labels, descs)
        if line:
            key_lines.append(line)
    for hk in km_hotkeys:
        if hk.kind == 'hyper':
            # Escape for the EDN string that holds the overlay text
            key = hk.key.replace('\\', '\\\\')
            name = hk.name.replace('\\', '\\\\').replace('"', '\\"')
            key_lines.append(f'{key}:{name} (KM)')

    # Misc keys on one line
    misc_parts = []
    for key, mappings in misc_keys.items():
        for mod, _ in mappings.items():
            label = labels.get(('misc', key, mod), '')
            if not label:
                continue
            sym = HYPER_MOD_SYMBOLS.get(mod, mod)
            short_key = key[:3] if len(key) > 3 else key
            if mod == '-':
                misc_parts.append(f'{short_key}:{label}')
            else:
                misc_parts.append(f'{sym}{short_key}:{label}')
    if misc_parts:
        key_lines.append('  '.join(misc_parts))

    # Ctrl keys (Tab held) on the last line
    ctrl_parts = [_help_key_line('ctrl', key, mappings, labels, descs)
                  for key, mappings in (hyper_data.get('ctrl') or {}).items()]
    ctrl_parts = [p for p in ctrl_parts if p]
    if ctrl_parts:
        key_lines.append('⌃(tab) ' + '  '.join(ctrl_parts))

    return '\\n'.join(key_lines)


def _help_key_line(section, key, mappings, labels, descs):
    """Return the help text of one key: the plain label, then each modifier variant."""
    # Escape backslash for EDN string embedding
    display_key = '\\\\' if key == '\\' else key
    parts = []
    for mod in mappings:
        label = descs.get((section, key, mod)) or labels.get((section, key, mod), '')
        if not label:
            continue
        if mod == '-':
            parts.append(f'{display_key}:{label}')
        else:
            parts.append(f'{HYPER_MOD_SYMBOLS.get(mod, mod)}{label}')
    # A key with only modifier variants still shows its name
    if parts and '-' not in mappings:
        parts[0] = f'{display_key}:{parts[0]}'
    return ' '.join(parts)


# A rule that starts with a hyper "from" key, e.g. "[:!QWERt" or "[:!CQWERspacebar".
# Mandatory modifiers come after "!", optional ones after "#".
HAND_HYPER_RULE = re.compile(r'^\s*\[+\s*:!([A-Z]*)(?:#[A-Z]+)?([a-z][a-z0-9_]*)\s', re.M)
MOD_LETTERS = {'C': 'cmd', 'T': 'ctrl', 'O': 'opt', 'S': 'shift'}


def hand_hyper_rules(base_text):
    """Return the hyper rules that are hand-written in karabiner.base.edn.

    Each rule is (goku key, frozenset of the added modifier names). The text
    between BEGIN/END markers is generated, so it is skipped.
    """
    text = re.sub(r';; BEGIN .*?;; END [A-Z-]+', '', base_text, flags=re.S)
    rules = set()
    for mods, key in HAND_HYPER_RULE.findall(text):
        if set('QWER') <= set(mods):
            rules.add((key, frozenset(MOD_LETTERS[m] for m in mods if m in MOD_LETTERS)))
    return rules


def check_hyper_misc(base_text, hyper_data):
    """Return a problem for each hand-written hyper rule with no "misc" help, and the reverse."""
    rules = hand_hyper_rules(base_text)
    declared = set()
    for key, mappings in (hyper_data.get('misc') or {}).items():
        goku_key = GOKU_NAMES.get(str(key), str(key))
        for mod in mappings:
            declared.add((goku_key, frozenset() if mod == '-' else frozenset(mod.split('+'))))

    def name(rule):
        key, mods = rule
        return 'hyper+' + ''.join(m + '+' for m in sorted(mods)) + key

    problems = [f'{name(r)} is a rule in karabiner.base.edn, but config/hyperkeys.yaml "misc" has no help for it'
                for r in sorted(rules - declared, key=name)]
    problems += [f'{name(r)} is in config/hyperkeys.yaml "misc", but karabiner.base.edn has no rule for it'
                 for r in sorted(declared - rules, key=name)]
    return problems


def generate_help_block(app_t, ws_t, layer_help_lines, hyper_help_line):
    """Generate the full HELP-TEXT EDN block."""
    return (
        ';; BEGIN HELP-TEXT (auto-generated from config/help-text.yaml)\n'
        ' :tos {:show-app-help {:noti {:id "org.pqrs.notificaion_message_global_shortcut"\n'
        '                              :text "' + app_t + '"}}\n'
        '       :clear-app-help {:noti {:id "org.pqrs.notificaion_message_global_shortcut"\n'
        '                               :text ""}}\n'
        '       :show-ws-help {:noti {:id "org.pqrs.notificaion_message_workspace"\n'
        '                             :text "' + ws_t + '"}}\n'
        '       :clear-ws-help {:noti {:id "org.pqrs.notificaion_message_workspace"\n'
        '                              :text ""}}\n'
        + '\n'.join(layer_help_lines) + '\n'
        + hyper_help_line
        + '}\n'
        ';; END HELP-TEXT'
    )


# -- Consolidated key index (for the searchable key-search HUD) ---------------

# Layer name -> trigger glyphs shown in the search HUD
INDEX_TRIGGERS = {
    'app': '⌥R',
    'workspace': '⌥L',
    'l1': '⇧⌥R',
    'l2': '⌃⌥R',
    'l3': '⌘⌥R',
    'hyper': '⇪',
}


def generate_key_index(app_entries, ws_entries, ws_shift_entries,
                       shortcut_sections, live_fkeys, hyper_data, hyper_labels,
                       extras_entries=(), hyper_descs=None,
                       km_hotkeys=(), km_labels=None):
    """Build the consolidated key index for the search HUD.

    km_hotkeys are the hotkeys of the Keyboard Maestro macros. A hyper hotkey
    goes in the hyper layer. Any other combo goes in the extra rows. An F-key
    hotkey has no row of its own, because its shortcut layer row shows it.
    km_labels maps a macro file name to a short label.

    Returns a list of TSV rows: layer, trigger, key, label, action.
    """
    km_labels = km_labels or {}
    rows = []

    def add(layer, key, label, action):
        rows.append((layer, INDEX_TRIGGERS[layer], key, label or '', action or ''))

    for entry in app_entries:
        key, label, extra = parse_entry(entry)
        disp = f'⇧{key.lower()}' if key.isalpha() and key.isupper() else key
        add('app', disp, label, extra)

    for entry in ws_entries:
        key, label, extra = parse_entry(entry)
        add('workspace', key, label, extra)
    for entry in ws_shift_entries:
        key, label, extra = parse_entry(entry)
        add('workspace', f'⇧{key}', label, extra)

    for ln in sorted(LAYERS.keys()):
        for entry in shortcut_sections.get(ln, []):
            key, label, extra = parse_entry(entry)
            # A description and the live F-key both show, joined by a dot
            action = ' · '.join(p for p in (extra, live_fkeys.get((ln, key))) if p)
            add(ln, key, label, action)

    for section in ('hyper', 'misc'):
        for key, mappings in (hyper_data.get(section) or {}).items():
            for mod, action in mappings.items():
                label = hyper_labels.get((section, key, mod), '')
                sym = HYPER_MOD_SYMBOLS.get(mod, mod)
                disp = f'{sym}{key}' if mod != '-' else key
                if isinstance(action, list):
                    action = ' '.join(str(a) for a in action)
                # The description says what the key does. The goku code is the fallback.
                desc = (hyper_descs or {}).get((section, key, mod))
                add('hyper', disp, label, desc or str(action))
    # The help key. generate_hyper_rules makes its rule, not hyperkeys.yaml.
    add('hyper', '/', 'guide (hold)', 'hyper help overlay')
    for hk in km_hotkeys:
        if hk.kind == 'hyper':
            add('hyper', hk.key, km_labels.get(hk.macro, hk.macro), f'{hk.name} (KM)')

    # Hand-written base.edn bindings, declared in config/extras.yaml
    for entry in extras_entries:
        combo, label, extra = parse_entry(entry)
        rows.append(('extra', '', combo, label or '', extra or ''))
    for hk in km_hotkeys:
        if hk.kind == 'extra':
            rows.append(('extra', '', hk.mods + hk.key,
                         km_labels.get(hk.macro, hk.macro), f'{hk.name} (KM)'))

    # Ctrl keys from hyperkeys.yaml (Tab held)
    for key, mappings in (hyper_data.get('ctrl') or {}).items():
        for mod, desc in mappings.items():
            label = hyper_labels.get(('ctrl', key, mod), '')
            sym = HYPER_MOD_SYMBOLS.get(mod, mod)
            rows.append(('extra', '', f'⌃{sym}{key}', label, str(desc)))

    return ['\t'.join(r) for r in rows]


# -- F-key index (for the F-keys tab of the search HUD) -----------------------

# Goku modifier code -> glyph. The right-side codes count as their side.
FKEY_MOD_GLYPHS = {'C': '⌘', 'Q': '⌘', 'T': '⌃', 'W': '⌃',
                   'O': '⌥', 'E': '⌥', 'S': '⇧', 'R': '⇧'}
FKEY_MOD_ORDER = '⌃⌘⌥⇧'
FKEY_MOD_NAMES = {'⌃': 'ctrl', '⌘': 'cmd', '⌥': 'opt', '⇧': 'shift'}
SHORTCUT_RULE = re.compile(r'^\s*\[(:\S+)\s+(:\S+)\s+:shortcut-l([123])\]')


def live_fkey_actions(fkey_rows):
    """Map (layer, key) to the action text the key search shows, e.g. 'cmd+F16 (via KM/Alfred)'."""
    actions = {}
    for row in fkey_rows:
        fkey, glyphs, ln, key, _ = row.split('\t')
        names = ''.join(FKEY_MOD_NAMES[g] + '+' for g in glyphs)
        actions[(ln, key)] = f'{names}{fkey} (via KM/Alfred)'
    return actions



def split_goku(token):
    """Split a goku token such as ':!CTOSf13' into (modifier codes, key name)."""
    m = re.match(r'^:([!#A-Z]*)(\S+)$', token)
    return m.group(1), m.group(2)


def generate_fkey_index(edn_text, shortcut_sections):
    """Build the F-key index from the shortcut rules in the built EDN.

    Reads the rules that Karabiner runs, so the rows match the live keys.
    Only labelled keys are listed. Returns TSV rows: fkey, mods, layer, key, label.
    """
    symbol = {goku: sym for sym, goku in GOKU_NAMES.items()}
    labels = {}
    for ln in LAYERS:
        for entry in shortcut_sections.get(ln, []):
            key, label, action = parse_entry(entry)
            # A direct rule (open: or !combo) runs first and shadows the F-key rule
            if direct_to(action):
                continue
            labels[(ln, key)] = label

    rows = []
    for line in edn_text.splitlines():
        m = SHORTCUT_RULE.match(line)
        if not m:
            continue
        from_token, to_token, n = m.groups()
        _, goku_key = split_goku(from_token)
        to_mods, fkey = split_goku(to_token)
        if not re.fullmatch(r'f\d+', fkey):
            continue
        ln = f'l{n}'
        key = symbol.get(goku_key, goku_key)
        label = labels.get((ln, key))
        if label is None:
            continue
        rows.append('\t'.join([fkey.upper(), fkey_glyphs(to_mods), ln, key, label]))
    return rows


def fkey_glyphs(goku_mods):
    """Turn goku modifier codes such as '!CS' into ordered glyphs such as '⌘⇧'."""
    sent = {FKEY_MOD_GLYPHS[c] for c in goku_mods if c in FKEY_MOD_GLYPHS}
    return ''.join(g for g in FKEY_MOD_ORDER if g in sent)


def generate_hyper_fkey_index(hyper_data, labels):
    """Build F-key index rows for the hyper keys that send a virtual F-key (F13 to F20).

    Returns TSV rows in the same shape as generate_fkey_index, with layer 'hyper'.
    """
    rows = []
    for key, mappings in (hyper_data.get('hyper') or {}).items():
        for mod, action in mappings.items():
            label = labels.get(('hyper', key, mod))
            if not label or not isinstance(action, str):
                continue
            to_mods, fkey = split_goku(':' + action.lstrip(':'))
            if not re.fullmatch(r'f1[3-9]|f20', fkey):
                continue
            disp = f'{HYPER_MOD_SYMBOLS.get(mod, mod)}{key}' if mod != '-' else key
            rows.append('\t'.join([fkey.upper(), fkey_glyphs(to_mods), 'hyper', disp, label]))
    return rows


# -- Media keys on fn+F-key ---------------------------------------------------

def generate_alt_layer_copies(profiles, app_rules, ws_rules):
    """Copy the app-launch rules and the workspace rules into other profiles.

    The default profile gets the rules with no profile tag. Goku cannot write
    one rule for two profiles. Thus each name in "profiles" gets its own copy
    of the two blocks. The triggers (Right Option and Left Option) are
    hand-written in karabiner.base.edn.
    """
    header = ';; BEGIN ALT-LAYER-COPIES (auto-generated from config/app.yaml and config/help-text.yaml)'
    footer = ';; END ALT-LAYER-COPIES'
    lines = [header]
    for profile in profiles:
        for des, rules in ((f'App launcher (Right Option) ({profile})', app_rules),
                           (f'Workspace shortcuts (Left Option) ({profile})', ws_rules)):
            if not rules.strip():
                continue
            lines.append(f'  {{:des "{des}"')
            lines.append('   :rules')
            lines.append(f'   [:{profile}')
            lines.append(rules.rstrip())
            lines.append('   ]}')
    lines.append(footer)
    return '\n'.join(lines)


def generate_fn_media_rules(data):
    """Make one rule block for each profile from config/fn-media.yaml.

    Goku cannot write one rule for two profiles. Thus the same "keys" list
    goes into one block for each name in "profiles".
    """
    header = ';; BEGIN FN-MEDIA-RULES (auto-generated from config/fn-media.yaml)'
    footer = ';; END FN-MEDIA-RULES'
    rules = []
    for key, action in (data.get('keys') or {}).items():
        to = action if action.startswith(('{', ':', '[')) else f':{action}'
        rules.append(f'[:!F{key:<4s}{to}]')
    if not rules:
        return header + '\n' + footer
    lines = [header]
    for profile in data.get('profiles') or []:
        lines.append(f'  {{:des "Media keys on fn+F-key ({profile})"')
        lines.append('   :rules')
        lines.append(f'   [:{profile}')
        lines.extend(f'    {r}' for r in rules[:-1])
        lines.append(f'    {rules[-1]}]}}')
    lines.append(footer)
    return '\n'.join(lines)

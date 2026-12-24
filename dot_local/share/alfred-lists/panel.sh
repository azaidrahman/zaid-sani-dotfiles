# shellcheck shell=bash
# Shared functions for the Alfred UI panels that show their lists by screen
# (monitor), from left to right: winpeek (Hyper+F) has one list for each
# screen, and the browser tabs (Hyper+=) have one list for each window. The two commands source this file. It works with bash 3.2.
#
# Before you source it, set:
#   PANEL_DIR     the directory for the files of the panel
#   PANEL_SCRIPT  the script of the .alfredui package, for example
#                 scripts/winpeek-ui
#
# To read the windows or the tabs takes much longer than to read a file. Thus
# the panel opens from the state file. Then the command reads them again in the
# background, and panel_show prints the changes.
#
# The state is JSON:
#   noun     "window" or "tab"
#   screens  [{id, name, group}], the lists from left to right. The lists that
#            follow each other with the same "group" are in one box, and the
#            group is its title. Without "group", each list has its own box.
#   rows     [{uid, pick, screen, title, line2, line3, match, focused, image}]
# "pick" is the argument for the workflow. "match" is the text that the search
# uses. "focused" is true for the window or the tab that is in front on its
# screen, so each screen can have one.

PANEL_STATE="$PANEL_DIR/state.json"
# The state that the panel shows now, and the words in its search field.
PANEL_SHOWN="$PANEL_DIR/panel-shown.json"
PANEL_QUERY="$PANEL_DIR/panel-query"

# A list has the id "screen_<id>". The variable "active" holds the id
# of the list that has the selection. The variable "<list id>_row" holds the
# selected row, so that a refresh keeps it. The other lists have no selection.
#
# The selected row has a blue background. The focused row of each screen has a
# thin green border. A cell is used again for other rows, so "init" removes both.
# shellcheck disable=SC2016
PANEL_JQ='
  def list_id: "screen_\(.)";
  # A web page can put a placeholder of Alfred UI in its title, for example
  # "{file:...}". The space makes it normal text.
  def plain: gsub("\\{(?=[a-z]+:)"; "{ ");
  def found($q): ($q | ascii_downcase | split(" ") | map(select(length > 0))) as $words
    | .rows |= map(select(.match | ascii_downcase
        | . as $text | all($words[]; . as $word | $text | contains($word))));
  def row: {
    uid, pick,
    "row_image.image": .image,
    "row_title.text": (.title | plain),
    "row_line2.text": (.line2 | plain),
    "row_line3.text": (.line3 | plain),
    "row_focus.text": (if .focused then "● Focused" else "" end)
  } + (if .focused then {"cell.border": {width: 1, colour: "#55bd72cc"}} else {} end);
  # The first row is the selection.
  def first_list: (.rows[0].screen // .screens[0].id) | list_id;
  def lists($query): . as $s | .screens | map(.id as $id
    | ($s.rows | map(select(.screen == $id))) as $r
    | {id: ($id | list_id), name: .name, group: .group, first: ($r[0].uid // ""), rows: ($r | map(row)),
       count: ($r | length | if . == 1 then "1 \($s.noun)" else "\(.) \($s.noun)s" end),
       placeholder: (if $query == "" then "No \($s.noun)s" else "No match" end)});
  def selection: first_list as $active | lists("")
    | {active: $active} + (map({("\(.id)_row"): (if .id == $active then .first else "" end)}) | add);
  def box: {type: "view", layout: "border", padding: 10, spacing: 8, cornerradius: 12,
    background: "#88888822"};
  # One list with its name and its count. $w is the width, and $n is the number
  # of rows that it shows.
  def column($sel; $script; $w; $n): {
      type: "view", layout: "border", spacing: 8,
      constraints: {size: {width: $w}},
      components: [
        {type: "view", layout: "border", constraints: {region: "top"}, components: [
          {type: "label", text: .name, font: {size: 13, weight: "semibold"},
           constraints: {region: "centre"}},
          {id: "\(.id)_count", type: "label", text: .count, textalign: "right",
           colour: "tertiaryLabelColor", font: {size: 12},
           constraints: {region: "right", size: {width: 90}}}
        ]},
        {
          id: .id, type: "dataview", placeholder: .placeholder, spacing: 2,
          constraints: {region: "centre", size: {width: $w, height: ($n * 122)}},
          behaviour: {selection: {allowempty: true}},
          select: $sel["\(.id)_row"],
          events: [
            {triggers: "changed", action: {type: "json",
              variables: {("\(.id)_row"): "{value:self.selected.uid}"}, src: {}}}
          ],
          cell: {
            height: 116,
            init: {"cell.background": null, "cell.border": {width: 0, colour: null}},
            selected: {"cell.background": "#0a84ff8c"},
            # A list sends no click event, so the row sends it.
            root: {id: "cell", type: "view", layout: "border", padding: 8, spacing: 12,
              cornerradius: 8,
              events: [{triggers: "clicked", action: {type: "script",
                src: $script, args: ["pick", "{data:pick}"]}}],
              components: [
                {id: "row_image", type: "imageview", resize: "fit", cornerradius: 5,
                 constraints: {region: "left", size: {width: 178, height: 100}}},
                {type: "view", layout: "inline", direction: "vertical", spacing: 4,
                 constraints: {region: "centre"}, components: [
                  {id: "row_title", type: "label", text: "", font: {size: 13, weight: "medium"}},
                  {id: "row_line2", type: "label", text: "", colour: "secondaryLabelColor", font: {size: 12}},
                  {id: "row_line3", type: "label", text: "", colour: "tertiaryLabelColor", font: {size: 12}},
                  {id: "row_focus", type: "label", text: "", colour: "#5cbf78",
                   font: {size: 12, weight: "medium"}}
                ]}
              ]}
          },
          data: {type: "basic", src: .rows}
        }
      ]
    };
  # The full lists. The height fits the longest list, from 2 to 5 rows. With
  # many lists, each list is narrower.
  def build($script): selection as $sel | lists("") as $lists
    | ([$lists[].rows | length] | max | if . < 2 then 2 elif . > 5 then 5 else . end) as $n
    | ([420, ([300, (1400 / ($lists | length) - 36 | floor)] | max)] | min) as $w
    | (reduce $lists[] as $l ([];
        if $l.group != null and .[-1][0].group == $l.group then .[-1] += [$l] else . + [[$l]] end)) as $boxes
    | {variables: $sel, replace: {ids: {screens: {
        type: "view", layout: "inline", direction: "horizontal", spacing: 16,
        components: ($boxes | map(length as $k
          | if .[0].group == null then
              .[0] | column($sel; $script; $w; $n) + box + {constraints: {size: {width: ($w + 20)}}}
            else box + {
              constraints: {size: {width: ($k * ($w + 16) + 4)}},
              components: [
                {type: "label", text: .[0].group, font: {size: 13, weight: "semibold"},
                 constraints: {region: "top"}},
                {type: "view", layout: "inline", direction: "horizontal", spacing: 16,
                 constraints: {region: "centre"},
                 components: map(column($sel; $script; $w; $n))}
              ]
            } end))
      }}},
      # Without this, Alfred uses the width of its theme and cuts the titles.
      window: {resize: {width: (($boxes | map(length * ($w + 16) + 4 + 16) | add) + 16), height: "auto"}}};
  # New rows for the lists that are there.
  def fill($query; $rows): {update: {ids: (lists($query) | map({
      (.id): {placeholder: .placeholder, select: $rows["\(.id)_row"], data: {type: "basic", src: .rows}},
      "\(.id)_count": {text: .count}
    }) | add)}};
'

# panel_screens: print the screens as [{id, ns, name}], from left to right.
# "id" is the AeroSpace monitor, and "ns" is the number of its NSScreen.
panel_screens() {
  local monitors
  monitors=$(aerospace list-monitors --json \
    --format '%{monitor-id} %{monitor-appkit-nsscreen-screens-id}' 2>/dev/null)
  jq -nc --arg monitors "$monitors" '
    ($monitors | fromjson? // []
      | map({id: ."monitor-id", ns: ."monitor-appkit-nsscreen-screens-id"}) | sort_by(.id)) as $m
    | (if $m == [] then [{id: 1, ns: 1}] else $m end)
    | length as $n | to_entries | map(.value + {
        name: (if $n == 1 then "Screen"
               elif $n <= 3 and .key == 0 then "Left screen"
               elif $n <= 3 and .key == $n - 1 then "Right screen"
               elif $n == 3 then "Middle screen"
               else "Screen \(.key + 1)" end)})'
}

# panel_save: write the state file from stdin. If stdin is empty, keep the old
# state.
panel_save() {
  local tmp
  tmp=$(mktemp "$PANEL_DIR/state.XXXXXX") || return 1
  if cat >"$tmp" && [ -s "$tmp" ]; then
    mv -f "$tmp" "$PANEL_STATE"
  else
    rm -f "$tmp"
    return 1
  fi
}

# panel_clean_shots <new file> <file>...: remove the old screenshots of one
# window or tab, after it got the new file. The other files are in the order
# of their age, oldest first.
# The panel shows a blank picture if its file is gone. A new state comes some
# time after a new screenshot, and an older process can write its state last.
# Thus keep each file that the state or the open panel names. Also keep a file
# for one minute after a newer file replaced it: "touch" starts that minute.
panel_clean_shots() {
  local new=$1 file last=""
  shift
  for file in "$@"; do
    [ "$file" != "$new" ] && [ -e "$file" ] && last=$file
  done
  [ -n "$last" ] || return 0
  touch "$last"
  for file in "$@"; do
    [ "$file" != "$new" ] && [ "$file" != "$last" ] && [ -e "$file" ] || continue
    [ $(($(date +%s) - $(stat -f %m "$file"))) -ge 60 ] || continue
    cat "$PANEL_STATE" "$PANEL_SHOWN" 2>/dev/null | grep -qF "${file##*/}" || rm -f "$file"
  done
}

# panel_message <text>: show one message in the place of the lists.
panel_message() {
  : >"$PANEL_SHOWN"
  jq -nc --arg text "$1" '{replace: {ids: {screens: {type: "view", layout: "border",
    components: [{type: "label", text: $text, textalign: "centre", colour: "secondaryLabelColor",
      constraints: {region: "centre", size: {width: 440, height: 120}}}]}}}}'
}

# panel_open <message>: Alfred shows the panel when this ends, so it must be
# fast. It reads only the state file. With no state, it shows the message.
panel_open() {
  local state=""
  : >"$PANEL_QUERY"
  [ -r "$PANEL_STATE" ] && state=$(<"$PANEL_STATE")
  if [ -z "$state" ]; then
    panel_message "$1"
    return
  fi
  printf '%s\n' "$state" >"$PANEL_SHOWN"
  jq -c --arg script "$PANEL_SCRIPT" "$PANEL_JQ"' build($script)' <<<"$state"
}

# panel_show: print the changes between the panel and the state file.
panel_show() {
  local shown="" state
  [ -r "$PANEL_SHOWN" ] && shown=$(<"$PANEL_SHOWN")
  state=$(<"$PANEL_STATE")
  if [ "$shown" = "$state" ]; then
    echo '{}'
    return
  fi
  printf '%s\n' "$state" >"$PANEL_SHOWN"
  # Alfred puts the values of the variables into the output. Thus the lists
  # keep the row that is selected at that time.
  jq -c --arg q "$(cat "$PANEL_QUERY" 2>/dev/null)" --arg shown "$shown" \
    --arg script "$PANEL_SCRIPT" "$PANEL_JQ"'
    if [$shown | fromjson? | .screens][0] != .screens then build($script)
    else (.screens | map("\(.id | list_id)_row" | {(.): "{var:\(.)}"}) | add) as $rows
      | found($q) | fill($q; $rows) end' <<<"$state"
}

# panel_search <words>: show the rows that contain all the words.
panel_search() {
  printf '%s' "$1" >"$PANEL_QUERY"
  [ -s "$PANEL_SHOWN" ] || { echo '{}'; return; }
  jq -c --arg q "$1" "$PANEL_JQ"' found($q) | selection as $sel
    | {variables: $sel} + fill($q; $sel)' "$PANEL_SHOWN"
}

# panel_move <left|right> <id of the active list>: go to the next list that
# has rows. After the last list comes the first.
panel_move() {
  [ -s "$PANEL_SHOWN" ] || { echo '{}'; return; }
  jq -c --arg q "$(cat "$PANEL_QUERY" 2>/dev/null)" --arg to "$1" --arg active "$2" "$PANEL_JQ"'
    found($q) | lists($q) | (map(.id) | index($active) // 0) as $i
    | (if $to == "left" then .[:$i] | reverse else .[$i + 1:] end) as $near
    | (if $to == "left" then .[$i + 1:] | reverse else .[:$i] end) as $far
    | ($near + $far | map(select(.first != ""))[0]) as $next
    | if $next == null then {} else {
        variables: {active: $next.id, "\($active)_row": "", "\($next.id)_row": $next.first},
        functions: {ids: {($active): "selectnone", ($next.id): "selectfirst"}}
      } end' "$PANEL_SHOWN"
}

# panel_value <value>...: print the value of the list that has the selection.
# Enter gives one value for each list. A list with no selection, or a screen
# that is not there, gives a value that is not a window or a tab.
panel_value() {
  local value
  for value in "$@"; do
    if [[ $value =~ ^[0-9]+([/\ ][0-9]+)?$ ]]; then
      printf '%s\n' "$value"
      return 0
    fi
  done
  return 1
}

# panel_pick [--new] <value>...: close the panel, and give the value to the
# workflow. With --new, the workflow gets the variable window=new.
panel_pick() {
  local value new=""
  if [ "${1:-}" = --new ]; then
    new=',"variables":{"window":"new"}'
    shift
  fi
  if value=$(panel_value "$@"); then
    printf '{"finish":{"args":"%s"%s}}\n' "$value" "$new"
  else
    echo '{}'
  fi
}

# panel_drop <value>...: remove the rows from the state and from the panel. The
# row after the first removed row gets the selection.
panel_drop() {
  local shown picks
  [ -s "$PANEL_SHOWN" ] || { echo '{}'; return; }
  shown=$(<"$PANEL_SHOWN")
  picks=$(printf '%s\n' "$@" | jq -Rnc '[inputs]')
  jq -c --argjson picks "$picks" '.rows |= map(select(.pick | IN($picks[]) | not))' "$PANEL_STATE" | panel_save
  jq -c --argjson picks "$picks" '.rows |= map(select(.pick | IN($picks[]) | not))' <<<"$shown" >"$PANEL_SHOWN"
  jq -c --arg q "$(cat "$PANEL_QUERY" 2>/dev/null)" --argjson picks "$picks" "$PANEL_JQ"'
    def left: map(select(.pick | IN($picks[]) | not));
    found($q) | [.rows[] | select(.pick == $picks[0])][0] as $old
    | if $old == null then .rows |= left | fill($q; selection) + {variables: selection} else
        [.rows[] | select(.screen == $old.screen)] as $same
        | ($same | map(.pick) | index($picks[0])) as $i
        | .rows |= left
        | (($same[$i + 1:] | left[0]) // ($same[:$i] | left | last) // .rows[0]) as $next
        | ((selection | map_values(""))
          + {active: ($next.screen // $old.screen | list_id)}
          + (if $next then {("\($next.screen | list_id)_row"): $next.uid} else {} end)) as $sel
        | {variables: $sel} + fill($q; $sel)
      end' <<<"$shown"
}

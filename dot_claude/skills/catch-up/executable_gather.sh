#!/usr/bin/env bash
# Read the open Jira tickets and Bitbucket pull requests that involve the user.
# Print one JSON object. This script reads only. It never writes to Jira or
# Bitbucket.
#
# The sources run at the same time. If one source fails, its name goes in
# "errors" and the other sources still print.
set -uo pipefail

WORKSPACE="${CATCH_UP_WORKSPACE:-get-rnd}"
HERE="$(cd "$(dirname "$0")" && pwd)"
TRACKER="$HERE/tracker.py"
[ -f "$TRACKER" ] || TRACKER="$HERE/executable_tracker.py" # The name in chezmoi.
START=$(date +%s)
REPOS=100
PER_REPO=20

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

jira() { # <name> <jql>
  twg jira workitem query --jql "$2" -n 100 -o json --output-summary none \
    --fields summary,status,priority,reporter,assignee,duedate,created,updated,comment \
    >"$tmp/$1.json" 2>"$tmp/$1.err"
}

# The default inbox reads one pull request for each repository and drops the
# rest without a warning. The limit is a total, so multiply it.
inbox() { # <name> <role>
  twg bb inbox -w "$WORKSPACE" --role "$2" --repo-limit "$REPOS" --concurrency 8 \
    -n $((REPOS * PER_REPO)) -o json --output-summary none \
    >"$tmp/$1.json" 2>"$tmp/$1.err"
}

jira mine 'assignee = currentUser() AND statusCategory != Done ORDER BY duedate ASC' &
jira delegated 'reporter = currentUser() AND assignee != currentUser() AND statusCategory != Done' &
inbox review reviewer &
inbox authored author &
wait

errors='[]'
for s in mine delegated review authored; do
  if ! jq -e 'has("data") or has("items")' "$tmp/$s.json" >/dev/null 2>&1; then
    errors=$(jq -c --arg s "$s" '. + [$s]' <<<"$errors")
    echo '{}' >"$tmp/$s.json"
  fi
done

python3 "$TRACKER" state >"$tmp/state.json" || exit 1

jq -n --argjson start "$START" --argjson errors "$errors" --argjson per "$PER_REPO" --arg today "$(date +%F)" \
  --argjson fallback "$(date -v-3d +%s)" \
  --slurpfile st "$tmp/state.json" --slurpfile m "$tmp/mine.json" \
  --slurpfile d "$tmp/delegated.json" --slurpfile r "$tmp/review.json" \
  --slurpfile a "$tmp/authored.json" '
  def name: sub("[ -]+$"; "");
  def text: [.. | objects | select(.type == "text") | .text] | join(" ") | .[0:400];
  ($st[0].last_run // $fallback) as $since
  | ($since | strflocaltime("%Y-%m-%d")) as $from
  | ($r[0].currentUser.displayName // $a[0].currentUser.displayName // "" | name) as $me
  | def ticket(ball; $from): {title: .summary, ball: ball, due: .duedate, from: $from,
      updated: .updated, activity: ([.created, ((.comment.comments // [])[]
        | select((.author.displayName | name) != $me) | .created)] | max),
      since: .created[0:10], new: (.created[0:10] >= $from),
      detail: "\(.status.name), \(.priority.name) priority.",
      links: [{label: .key, url: "https://getrnd.atlassian.net/browse/\(.key)"}]};
    def pr(verb; $from): {title: "\(verb)\(.title)", ball: "me", due: null, from: $from,
      updated: .updatedOn, activity: .updatedOn,
      since: .createdOn[0:10], new: (.createdOn[0:10] >= $from),
      detail: ([(if .draft then "Draft." else empty end),
        (.summary | (if .checks.failed > 0 then "\(.checks.failed) failed checks." else empty end),
          (if .tasks.open > 0 then "\(.tasks.open) open tasks." else empty end),
          (if .comments.total > 0 then "\(.comments.total) comments." else empty end))]
        | join(" ")),
      links: [{label: "\(.repo | split("/")[1]) #\(.id)", url: .link}]};
    ($m[0].data.issues // []) as $mine
  | {today: $today, me: $me, since: ($since | strflocaltime("%A %-d %B, %H:%M")),
     since_unix: $since, slug: ($st[0].slug // null), errors: $errors,
     capped_repos: ([$r[0], $a[0]] | map((.items // []) | group_by(.repo)[]
       | select(length >= $per) | .[0].repo) | unique),
     comments: [$mine[] | .key as $key | (.comment.comments // []) | last | select(.)
       | select((.author.displayName | name) != $me and .created[0:10] >= $from)
       | {key: $key, by: (.author.displayName | name), text: (.body | text)}],
     people: ([($mine[] | select((.reporter.displayName | name) != $me)
           | (.reporter.displayName | name) as $n | {name: $n, item: ticket("me"; $n)}),
         (($d[0].data.issues // [])[]
           | ((.assignee.displayName // "Nobody assigned") | name) as $n
           | {name: $n, item: ticket("them"; $n)}),
         (($r[0].items // [])[] | select(.attention.approved != true)
           | (.author.displayName | name) as $n | {name: $n, item: pr("Review: "; $n)})]
       | group_by(.name) | map({name: .[0].name, note: "", items: map(.item)})),
     own: ([$mine[] | select((.reporter.displayName | name) == $me) | ticket("me"; null)]
       + [($a[0].items // [])[] | pr("Your PR: "; null)]),
     pr_branches: [($a[0], $r[0]) | (.items // [])[].sourceBranch], gathered_unix: $start}' |
  python3 "$TRACKER" refresh

#!/usr/bin/env bash
# Open a local URL in the browser of the Mac where you use Rex.
#
#   open-url.sh <client id> <url>
#
# markdown-preview.nvim calls this script (mkdp_browserfunc). The preview
# server listens on 127.0.0.1 of the host that runs nvim. md-preview.sh gives
# nvim the ID of the Rex app where you pressed prefix+t.
#
# If that app runs on this host, the script opens the URL here. If the app
# connects from another host over tailscale, the script does these steps:
#
#   1. Find the Rex server of that host in `rex hosts`.
#   2. Forward the same port on that host to this host (rex forward -R).
#   3. Tell the app to open the URL (client.url.open).
#
# The forward stays until the script stops. nvim stops the script when it
# exits. A second call for the same port opens the URL again, and makes no
# second forward.
set -euo pipefail

client=${1:?client id required}
url=${2:?url required}

# The forward is ready when its log has this line. Wait this number of tenths
# of a second for it.
READY_TENTHS=50

# open_there tells the Rex app to open the URL on its own Mac. "do" is in
# quotes, because shellcheck reads a bare do as the shell keyword.
open_there() {
  rex -C "$client" "do" client.url.open url="$remote_url" >/dev/null
}

fail() {
  printf 'open-url.sh: %s\n' "$1" >&2
  exit 1
}

[[ -n $client ]] || exec open "$url"

info=$(rex client inspect "$client" --json 2>/dev/null) || exec open "$url"
kind=$(jq -r '.client.principal.kind // empty' <<<"$info")
node=$(jq -r '.client.principal.node // empty' <<<"$info")
# macOS ships bash 3, which has no ${var,,}.
node=$(tr '[:upper:]' '[:lower:]' <<<"$node")
here=$(hostname -s | tr '[:upper:]' '[:lower:]')
if [[ $kind != tailscale || -z $node || $node == "$here" ]]; then
  exec open "$url"
fi

re='^https?://[^/]+:([0-9]+)(/.*)?$'
[[ $url =~ $re ]] || fail "no port in $url"
port=${BASH_REMATCH[1]}
# The forward listens on 127.0.0.1. "localhost" can resolve to ::1 first.
remote_url="http://127.0.0.1:$port${BASH_REMATCH[2]}"

# Find the server of the host of the app: a host with the same label, or an
# endpoint whose name starts with "<node>-rex." or "<node>.".
server=$(rex hosts --json | jq -r --arg n "$node" '
  [.hosts[].host
   | select((.label | ascii_downcase) == $n
            or any(.endpoints[]; test("^[a-z]+://" + $n + "(-rex)?\\.")))
   | .endpoints[0]] | first // empty')
[[ -n $server ]] || fail "no Rex host for $node in rex hosts"

state=${TMPDIR:-/tmp}/rex-open-url-$node-$port.pid
if [[ -f $state ]] && kill -0 "$(cat "$state")" 2>/dev/null; then
  open_there
  exit 0
fi

# The forward is a detached block. It needs a session on that host, and any
# session works.
session=$(rex -S "$server" ls --json | jq -r '.sessions[0].session_id // empty') ||
  fail "cannot reach the Rex server on $node"
[[ -n $session ]] || fail "no session on $node for the forward"

log=$(mktemp -t rex-open-url)
rex -S "$server" forward new -v -s "$session" \
  -R "127.0.0.1:$port:127.0.0.1:$port" >"$log" 2>&1 &
fwd=$!
echo $$ >"$state"
# Stop the forward when the script stops. rex forward then removes its block.
trap 'kill "$fwd" 2>/dev/null; rm -f "$log" "$state"' EXIT
trap 'exit 0' TERM HUP INT

for ((i = 0; i < READY_TENTHS; i++)); do
  grep -q 'forwarding listen=' "$log" && break
  if ! kill -0 "$fwd" 2>/dev/null; then
    # A Rex server from before the forward feature has no listen block.
    grep -q 'flavor not found' "$log" &&
      fail "the Rex server on $node is too old to forward ports. Restart it to update it."
    fail "forward to $node failed: $(tail -n 1 "$log")"
  fi
  sleep 0.1
done
grep -q 'forwarding listen=' "$log" || fail "forward to $node did not start"

open_there
wait "$fwd"

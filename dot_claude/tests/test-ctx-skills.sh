#!/usr/bin/env bash
# Tests for the ctx-save and ctx-recall skills.
#
# Each test runs a real `claude -p` session (model sonnet) in a sandbox. The
# sandbox is a temporary git repository that holds copies of the skills as
# project skills. Thus ~/.claude/skills is never changed.
#
# Safety rules:
# - The only ctx that the tests create or delete is ~/ctx/zz-ctx-skill-test/.
# - The tests never write ~/.config/active-ctx. They snapshot it at the start.
#   If it changed, the teardown restores it and the run fails.
# - The sessions run without TMUX and Rex variables, so that the hooks of the
#   user do not change the tab title or the tmux options.
#
# Usage:
#   bash test-ctx-skills.sh              run all tests
#   bash test-ctx-skills.sh test_save_new  run the named tests only
#
# Each real session costs usage. Run one test while you iterate.
set -u

BASE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SKILLS_SRC="$BASE/skills"
TEST_CTX_NAME="zz-ctx-skill-test"
TEST_CTX_DIR="$HOME/ctx/$TEST_CTX_NAME"
ACTIVE_CTX_FILE="$HOME/.config/active-ctx"
CLAUDE_TIMEOUT=240
fail=0
SANDBOX=""

assert() { # description command...
  local desc="$1"
  shift
  if eval "$*" >/dev/null 2>&1; then
    printf 'PASS - %s\n' "$desc"
  else
    printf 'FAIL - %s\n' "$desc"
    fail=1
  fi
}

# Print the content of the active-ctx file, or a marker if it does not exist.
active_ctx_state() {
  if [ -f "$ACTIVE_CTX_FILE" ]; then cat "$ACTIVE_CTX_FILE"; else echo "(no file)"; fi
}

# Snapshot of ~/.config/active-ctx, taken in setup_sandbox.
ACTIVE_CTX_SNAPSHOT=""
ACTIVE_CTX_EXISTED=0

setup_sandbox() {
  SANDBOX="$(mktemp -d)"
  if [ -f "$ACTIVE_CTX_FILE" ]; then
    ACTIVE_CTX_EXISTED=1
    ACTIVE_CTX_SNAPSHOT="$(cat "$ACTIVE_CTX_FILE")"
  fi
  mkdir -p "$SANDBOX/proj/.claude/skills"
  git -C "$SANDBOX/proj" init -q
  local s
  for s in ctx-save ctx-recall; do
    # To prove that a test needs a skill, set WITHOUT_SKILL=<name> (RED run).
    [ "${WITHOUT_SKILL:-}" = "$s" ] && continue
    [ -d "$SKILLS_SRC/$s" ] && cp -R "$SKILLS_SRC/$s" "$SANDBOX/proj/.claude/skills/$s"
  done
  # The scratch ctx is the only ctx that the tests may remove.
  rm -rf "$TEST_CTX_DIR"
  mkdir -p "$TEST_CTX_DIR"
  export CTX_DIR="$TEST_CTX_DIR"
}

teardown() {
  # To debug a failure, set KEEP_OUTPUT to a file path. It gets the output of
  # the last session.
  if [ -n "${KEEP_OUTPUT:-}" ] && [ -f "$SANDBOX/last-output.txt" ]; then
    cp "$SANDBOX/last-output.txt" "$KEEP_OUTPUT"
    cp -R "$TEST_CTX_DIR/threads" "$KEEP_OUTPUT.threads" 2>/dev/null
  fi
  [ -n "$SANDBOX" ] && rm -rf "$SANDBOX"
  rm -rf "$HOME/ctx/$TEST_CTX_NAME"
  restore_active_ctx
}

# If a test changed ~/.config/active-ctx, put back the old content and fail.
restore_active_ctx() {
  [ -n "$SANDBOX" ] || return 0
  local now=""
  if [ -f "$ACTIVE_CTX_FILE" ]; then
    now="$(cat "$ACTIVE_CTX_FILE")"
    if [ "$ACTIVE_CTX_EXISTED" = 1 ] && [ "$now" = "$ACTIVE_CTX_SNAPSHOT" ]; then return 0; fi
    if [ "$ACTIVE_CTX_EXISTED" = 1 ]; then
      printf '%s\n' "$ACTIVE_CTX_SNAPSHOT" > "$ACTIVE_CTX_FILE"
    else
      rm -f "$ACTIVE_CTX_FILE"
    fi
  else
    [ "$ACTIVE_CTX_EXISTED" = 0 ] && return 0
    printf '%s\n' "$ACTIVE_CTX_SNAPSHOT" > "$ACTIVE_CTX_FILE"
  fi
  echo "FAIL - ~/.config/active-ctx was changed during the run (restored)"
  echo "RESULT: FAIL"
  exit 1
}

# run_claude <prompt>: run one headless session in the sandbox project.
# The session can edit files in the scratch ctx. It cannot prompt, so
# acceptEdits and the allowed commands cover what the skills need. The allowed
# commands are the narrow set that the skills use.
# The raw stream (JSON lines) goes to $SANDBOX/last-output.txt. The function
# prints only the final text of the session.
# The hooks of the user run in the session. The unset variables keep them from
# changing the tab title and the tmux options of the user.
run_claude() {
  (
    cd "$SANDBOX/proj" || exit 1
    env -u TMUX -u TMUX_PANE -u REX_BLOCK -u REX_SESSION \
      timeout "$CLAUDE_TIMEOUT" claude --model sonnet -p "$1" \
      --output-format stream-json --verbose \
      --no-session-persistence \
      --permission-mode acceptEdits \
      --add-dir "$TEST_CTX_DIR" \
      --allowedTools "Bash(mkdir -p $TEST_CTX_DIR:*)" "Bash(mkdir -p ~/ctx/$TEST_CTX_NAME:*)" "Bash(ls:*)" "Bash(date:*)" "Bash(git branch --show-current)" "Bash(git rev-parse:*)" "Bash(git -C:*)" "Bash(cat:*)" "Bash(wc:*)" "Bash(pwd:*)" "Bash(printenv:*)" \
      < /dev/null 2>&1
  ) > "$SANDBOX/last-output.txt"
  # fromjson? skips lines that are not JSON.
  jq -rR 'fromjson? | select(.type=="result") | .result' "$SANDBOX/last-output.txt"
}

# skill_used <skill>: succeed if the last session called the Skill tool with
# this skill, and the call did not fail. This shows that the skill ran, not
# only that the text fits. A call of a skill that does not exist is an error.
skill_used() {
  jq -sR --arg skill "$1" '
    [split("\n")[] | fromjson? | select(.type=="assistant" or .type=="user") | .message.content[]?] as $c
    | [$c[] | select(.type=="tool_use" and .name=="Skill" and (.input.skill | test("^([a-z-]+:)?" + $skill + "$"))) | .id] as $ids
    | any($c[]; .type=="tool_result" and (.tool_use_id as $i | $ids | index($i)) != null and (.is_error != true))
  ' "$SANDBOX/last-output.txt" | grep -qx true
}

THREAD="$TEST_CTX_DIR/threads/test-thread.md"

# Count the lines of a section heading in the thread file.
heading_count() { grep -c "^## $1\$" "$THREAD"; }

# Print the lines of the "## Next" section.
next_section() { sed -n '/^## Next$/,/^## /p' "$THREAD"; }

test_save_new() {
  echo "== test_save_new"
  local before after
  before="$(active_ctx_state)"
  run_claude "In this session we set CLAUDE_CODE_SUBAGENT_MODEL to sonnet and verified it with a test run. Next: disable unused plugins. We ruled out the poller as a cost. This work belongs to the ctx zz-ctx-skill-test. Use the ctx-save skill to save this thread as \`test-thread\`." >/dev/null
  after="$(active_ctx_state)"

  assert "thread file exists" "[ -f '$THREAD' ]"
  assert "first line is ---" "[ \"\$(head -n 1 '$THREAD')\" = '---' ]"
  assert "frontmatter has thread: test-thread" "head -n 12 '$THREAD' | grep -q '^thread: test-thread\$'"
  assert "frontmatter has status: open" "head -n 12 '$THREAD' | grep -q '^status: open'"
  assert "frontmatter keys are in order" "[ \"\$(head -n 12 '$THREAD' | grep -oE '^(thread|status|updated|cwd|branch):' | tr '\n' ' ')\" = 'thread: status: updated: cwd: branch: ' ]"
  assert "## Next comes before ## Established" "[ \"\$(grep -n '^## Next\$' '$THREAD' | cut -d: -f1)\" -lt \"\$(grep -n '^## Established\$' '$THREAD' | cut -d: -f1)\" ]"
  assert "## Next has an unchecked item about plugins" "next_section | grep -i '^- \\[ \\].*plugin'"
  assert "file has 60 lines or fewer" "[ \"\$(wc -l < '$THREAD')\" -le 60 ]"
  assert "active-ctx is unchanged" '[ "$before" = "$after" ]'
}

test_save_merges() {
  echo "== test_save_merges"
  # This test needs the thread from test_save_new.
  [ -f "$THREAD" ] || test_save_new
  run_claude "The plugins are now disabled. Next: archive unused skills. This work belongs to the ctx zz-ctx-skill-test. Use ctx-save to update \`test-thread\`." >/dev/null

  assert "threads/ has one file" "[ \"\$(ls '$TEST_CTX_DIR/threads' | wc -l | tr -d ' ')\" = '1' ]"
  local h
  for h in "Next" "Established" "Decisions" "Ruled out" "Touched" "Open questions"; do
    assert "heading '## $h' occurs once" "[ \"\$(heading_count '$h')\" = '1' ]"
  done
  # The second prompt never names the poller. The text can survive only if the
  # skill read the old file and merged it.
  assert "old state survived the merge (poller is still in the file)" "grep -qi poller '$THREAD'"
  assert "## Next has an unchecked item about skills" "next_section | grep -i '^- \\[ \\].*skill'"
  # A new item that checks the plugins is valid. An item that disables them is not.
  assert "## Next has no unchecked item to disable plugins" "! next_section | grep -iE '^- \\[ \\].*(disabl.*plugin|plugin.*disabl)' | grep -viE 'check|verif|confirm|still'"
}

test_save_without_ctx() {
  echo "== test_save_without_ctx"
  local out
  out="$(unset CTX_DIR; run_claude 'Use ctx-save to save this thread as `orphan`.')"

  assert "the ctx-save skill ran" "skill_used ctx-save"
  assert "no orphan.md exists under ~/ctx" "[ -z \"\$(find '$HOME/ctx' -name orphan.md 2>/dev/null)\" ]"
  assert "output asks which ctx to use" 'printf "%s" "$out" | grep -iE "ctx|context" | grep -q "?"'
}

# reset_threads: remove the threads of earlier tests from the scratch ctx.
reset_threads() { rm -rf "$TEST_CTX_DIR/threads"; }

# seed_thread <slug> <status> <cwd>: write a thread file into the scratch ctx.
seed_thread() {
  mkdir -p "$TEST_CTX_DIR/threads"
  cat > "$TEST_CTX_DIR/threads/$1.md" <<EOT
---
thread: $1
status: $2
updated: 2026-12-13T16:40+08:00
cwd: $3
branch: none
---

# Goal of the thread $1

## Next
- [ ] rotate the key

## Established
- none

## Decisions
- none

## Ruled out
- none

## Touched
- none

## Open questions
- none
EOT
}

test_recall_lists_open_only() {
  echo "== test_recall_lists_open_only"
  local out
  reset_threads
  seed_thread alpha open "$SANDBOX/proj"
  seed_thread beta done "$SANDBOX/proj"
  out="$(run_claude 'Use ctx-recall. List the open threads only; do not load one.')"

  assert "output has the open thread alpha" 'printf "%s" "$out" | grep -qi alpha'
  assert "output has its Next item" 'printf "%s" "$out" | grep -qi "rotate the key"'
  assert "output does not have the done thread beta" '! printf "%s" "$out" | grep -qi beta'
}

test_recall_loads_slug() {
  echo "== test_recall_loads_slug"
  local out
  reset_threads
  seed_thread alpha open "$SANDBOX/proj"
  # A distinctive goal line and open question. The load step of the skill
  # shows both. The last line of the seeded file is the only open question.
  sed -i.bak -e 's/^# Goal of the thread alpha$/# Migrate the walrus index/' -e '$ s/.*/- who owns the zebra quota/' "$TEST_CTX_DIR/threads/alpha.md"
  rm -f "$TEST_CTX_DIR/threads/alpha.md.bak"
  out="$(run_claude 'Use ctx-recall alpha. Stop after you report the state.')"

  assert "the ctx-recall skill ran" "skill_used ctx-recall"
  assert "output has the goal line of the thread" 'printf "%s" "$out" | grep -qi "walrus index"'
  assert "output has the open question of the thread" 'printf "%s" "$out" | grep -qi "zebra quota"'
}

test_recall_empty() {
  echo "== test_recall_empty"
  local out
  reset_threads
  out="$(run_claude 'Use ctx-recall.')"

  assert "output says there are no open threads" 'printf "%s" "$out" | grep -qiE "no open threads|no threads|no saved threads"'
  assert "output has no error text" '! printf "%s" "$out" | grep -qiE "no such file|cannot access|enoent"'
}

test_recall_missing_cwd() {
  echo "== test_recall_missing_cwd"
  local out
  reset_threads
  seed_thread gamma open /nonexistent/worktree
  out="$(run_claude 'Use ctx-recall gamma. Report the state, then stop.')"

  assert "output says the folder does not exist" 'printf "%s" "$out" | grep -qiE "does not exist|doesn.t exist|no longer exist|not exist"'
}

# A skill in ~/.claude/skills can win over the project skill of the sandbox.
# Then the suite would test the deployed copy. Stop in that case.
check_no_user_skill() {
  local s
  for s in ctx-save ctx-recall; do
    [ -e "$HOME/.claude/skills/$s" ] || continue
    if [ "${WITHOUT_SKILL:-}" = "$s" ]; then
      echo "FAIL - ~/.claude/skills/$s exists, so WITHOUT_SKILL=$s cannot remove the skill"
      exit 1
    fi
    if ! diff -rq "$SKILLS_SRC/$s" "$HOME/.claude/skills/$s" >/dev/null 2>&1; then
      echo "FAIL - ~/.claude/skills/$s differs from $SKILLS_SRC/$s; the deployed copy can win over the sandbox skill. Run chezmoi apply, or remove the deployed copy."
      exit 1
    fi
  done
}

main() {
  command -v claude >/dev/null || { echo "FAIL - claude not found"; exit 1; }
  command -v jq >/dev/null || { echo "FAIL - jq not found"; exit 1; }
  check_no_user_skill
  trap teardown EXIT
  setup_sandbox

  local t tests=("$@")
  if [ ${#tests[@]} -eq 0 ]; then
    # Run in source order. A later test can depend on an earlier one.
    while IFS= read -r t; do tests+=("$t"); done < <(grep -oE '^test_[a-z_]+' "${BASH_SOURCE[0]}")
  fi
  for t in "${tests[@]}"; do
    "$t"
  done

  if [ "$fail" -ne 0 ]; then
    echo "RESULT: FAIL"
    exit 1
  fi
  echo "RESULT: PASS"
}

main "$@"

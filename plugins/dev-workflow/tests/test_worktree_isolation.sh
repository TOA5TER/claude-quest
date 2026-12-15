#!/usr/bin/env bash
# Tests that the developer works in a linked worktree, that the develop message says so, and that the hand-off check detects the primary checkout.
set -uo pipefail

PLUGIN_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPT="$PLUGIN_ROOT/scripts/worktree-state.sh"
FIXTURES="$PLUGIN_ROOT/tests/fixtures/worktree-state"
DEVELOPER="$PLUGIN_ROOT/agents/developer.md"
READER="$PLUGIN_ROOT/agents/pr-state-reader.md"
FULL_CYCLE="$PLUGIN_ROOT/skills/full-cycle/SKILL.md"
ROLE_SESSIONS="$PLUGIN_ROOT/skills/shared/role-sessions.md"
STANDARDS="$PLUGIN_ROOT/skills/shared/standards.md"
BRANCH="feature/sc-1-demo"

FAILURES=0
fail() {
  echo "FAIL: $*" >&2
  FAILURES=$((FAILURES + 1))
}

normalise() {
  sed -e 's/^[[:space:]]*>[[:space:]]*//' -e 's/^[[:space:]]*//' -e 's/`//g' | tr '\n' ' ' | sed -e 's/  */ /g'
}

# region FILE START_REGEX STOP_KIND : prints the normalised region. STOP_KIND is blank, quote or h2.
region() {
  awk -v start="$2" -v kind="$3" '
    !on && $0 ~ start { on = 1; print; next }
    on {
      if (kind == "blank" && $0 ~ /^[[:space:]]*$/) exit
      if (kind == "quote" && $0 !~ /^>/) exit
      if (kind == "h2" && $0 ~ /^## /) exit
      print
    }
  ' "$1" | normalise
}

between() {
  awk -v start="$2" -v stop="$3" '
    !on && $0 ~ start { on = 1 }
    on && $0 ~ stop { exit }
    on { print }
  ' "$1" | normalise
}

has() {
  case "$1" in *"$2"*) return 0 ;; *) return 1 ;; esac
}

expect_has() {
  local label="$1" text="$2"
  shift 2
  local needle
  for needle in "$@"; do
    has "$text" "$needle" || fail "$label is missing: $needle"
  done
}

# T-1: the script answers each fixture.
[ -x "$SCRIPT" ] || fail "scripts/worktree-state.sh is missing or not executable"

run_fixture() {
  local name="$1" expected="$2" out rc
  out="$(bash "$SCRIPT" --repo /unused --branch "$BRANCH" --porcelain-file "$FIXTURES/$name.txt" 2>&1)"
  rc=$?
  [ "$rc" -eq 0 ] || fail "$name: exit $rc, expected 0"
  [ "$out" = "$expected" ] || fail "$name: printed '$out', expected '$expected'"
}

run_fixture primary-holds "primary"
run_fixture linked-holds "linked /repo/.worktrees/one"
run_fixture absent "absent"
run_fixture detached "absent"

# T-2: bad input is an error line and exit 2.
out="$(bash "$SCRIPT" --repo /unused --porcelain-file "$FIXTURES/absent.txt" 2>&1)"
rc=$?
[ "$rc" -eq 2 ] || fail "missing --branch: exit $rc, expected 2"
case "$out" in "error: "*) ;; *) fail "missing --branch: printed '$out', expected an error: line" ;; esac

out="$(bash "$SCRIPT" --repo /unused --branch "$BRANCH" --porcelain-file "$FIXTURES/does-not-exist.txt" 2>&1)"
rc=$?
[ "$rc" -eq 2 ] || fail "missing porcelain file: exit $rc, expected 2"
case "$out" in "error: "*) ;; *) fail "missing porcelain file: printed '$out', expected an error: line" ;; esac

out="$(bash "$SCRIPT" --branch "$BRANCH" --porcelain-file "$FIXTURES/absent.txt" 2>&1)"
rc=$?
[ "$rc" -eq 2 ] || fail "missing --repo: exit $rc, expected 2"

out="$(bash "$SCRIPT" --repo /unused --branch "$BRANCH" --porcelain-file "$FIXTURES" 2>&1)"
rc=$?
[ "$rc" -eq 2 ] || fail "directory as porcelain file: exit $rc, expected 2"

# T-3: the developer's story mode carries the pre-edit gate.
story="$(region "$DEVELOPER" '^## Story mode' h2)"
expect_has "developer story mode" "$story" \
  "Pre-edit worktree gate" "scripts/worktree-state.sh" ".worktrees/" "blocked" "step blocked: Worktree Isolation:"

# T-4: the develop template and the Develop scope paragraph name the skill, the worktree and the repo-root rule.
template="$(region "$FULL_CYCLE" '^> Story ID: .{story-id}.\. Repo path:' quote)"
scope="$(region "$ROLE_SESSIONS" '^\*\*Develop scope\.\*\*' blank)"
for pair in "full-cycle develop template:$template" "role-sessions Develop scope:$scope"; do
  expect_has "${pair%%:*}" "${pair#*:}" \
    "dev-workflow:developing" "<repo root>/.worktrees/<story-id>" "The repo path is the repo root, not the place to edit."
done

# T-5: the hand-off check reports where the branch is checked out, and row 2 acts on it.
job4="$(between "$READER" '^\*\*4\. Hand-off check' '^\*\*6\. Push read')"
expect_has "pr-state-reader job 4" "$job4" "checkout=<linked|primary|absent|unknown>" "scripts/worktree-state.sh"
row2_condition="$(grep -E '^\| 2 \|.*skipped-steps' "$FULL_CYCLE" | head -n 1 | awk -F'|' '{ print $3 }' | normalise)"
expect_has "hand-off row 2 condition" "$row2_condition" "checkout=primary"

# T-6: no checkout fallback in the primary checkout remains, and rework mode has the landing procedure.
for f in "$DEVELOPER" "$STANDARDS" "$FULL_CYCLE"; do
  ! grep -q 'gh pr checkout' "$f" || fail "$(basename "$(dirname "$f")")/$(basename "$f") still mentions gh pr checkout"
done
! grep -q 'accepted trade-off' "$STANDARDS" || fail "standards still says accepted trade-off"
rework="$(region "$DEVELOPER" '^## Rework mode' h2)"
expect_has "developer rework mode" "$rework" "Landing procedure" "status --porcelain --untracked-files=no"

if [ "$FAILURES" -gt 0 ]; then
  echo "$FAILURES check(s) failed" >&2
  exit "$FAILURES"
fi
echo "ok"

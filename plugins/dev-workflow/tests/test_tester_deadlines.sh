#!/usr/bin/env bash
# Tests that testing-prs bounds installs, background commands and browser checks, and reports what did not run.
set -uo pipefail

PLUGIN_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SKILL="$PLUGIN_ROOT/skills/testing-prs/SKILL.md"
TESTER_AGENT="$PLUGIN_ROOT/agents/tester.md"
PLUGIN_CLAUDE="$PLUGIN_ROOT/CLAUDE.md"
HEADING='### Deadlines: Installs, Background Commands and Browsers'

FAILURES=0
fail() {
  echo "FAIL: $*" >&2
  FAILURES=$((FAILURES + 1))
}

# need TEXT LABEL LITERAL... : fails once per missing literal.
need() {
  local text="$1" label="$2" lit
  shift 2
  for lit in "$@"; do
    case "$text" in *"$lit"*) ;; *) fail "$label is missing: $lit" ;; esac
  done
}

PHASE5="$(awk '/^## Phase 5: Execute Tests$/{f=1;next} /^## Phase 5\.5/{f=0} f' "$SKILL")"
PHASE6="$(awk '/^## Phase 6: Write Test Report$/{f=1;next} /^## Phase 7: Submit Review$/{f=0} f' "$SKILL")"
PHASE7="$(awk '/^## Phase 7: Submit Review$/{f=1} f' "$SKILL")"
SECTION="$(printf '%s\n' "$PHASE5" | awk -v h="$HEADING" '$0 == h {f=1;next} /^### /{f=0} f')"
[ -n "$SECTION" ] || fail "testing-prs Phase 5 has no '$HEADING' subsection"

order="$(printf '%s\n' "$PHASE5" | awk -v h="$HEADING" '/^\*\*During execution:\*\*/{print "during"} $0 == h {print "deadlines"} $0 == "### Test Integrity" {print "integrity"}' | tr '\n' ' ')"
[ "$order" = "during deadlines integrity " ] || fail "deadlines subsection is not between 'During execution' and 'Test Integrity': $order"

# Why: without exact numbers and strings each tester picks its own wait, which is how a session stalls.
need "$SECTION" "deadlines subsection" \
  "playwright install" "timeout 180" "200000" "timeout 600" "620000" \
  "npm ci" "pip install" "uv sync" "poetry install" "bundle install" "apt-get install" "npx playwright install-deps" \
  "30 seconds" "exit code" "last lines of its output" "last output line" \
  "at most one recovery attempt" "5 minutes" "not run: browser unavailable: <first error line>" "Browser is already in use" \
  "Never kill another session's browser process" "lock file" "browser install directory" \
  "stop and investigate"

# Why: the open-ended investigate rule must itself name the exception, or the two rules contradict each other.
during="$(printf '%s\n' "$PHASE5" | grep -F -- '**During execution:**')"
need "$during" "During execution paragraph" "unavailable browser" "Deadlines"

for section in "Happy Path" "Error Scenarios" "UX Verification"; do
  bullet="$(printf '%s\n' "$PHASE6" | awk -v h="### $section" '$0 == h {getline; print; exit}')"
  need "$bullet" "Phase 6 $section bullet" "[NOT RUN]"
done
summary="$(printf '%s\n' "$PHASE6" | grep -F -- '{X}/{Y} tests passed' | head -1)"
need "$summary" "Phase 6 Summary line" "{N} not run"
counting="$(printf '%s\n' "$PHASE6" | grep -F -- '**Not-run counting.**')"
need "$counting" "Not-run counting paragraph" \
  "[NOT RUN]" "{X}/{Y} tests passed" "{N} not run" "acceptance criterion" "REQUEST_CHANGES" \
  "## Failures" "[Test: <section>]" "not run: browser unavailable"

# Why: an APPROVE condition that ignores not-run scenarios would ship an unchecked criterion as tested.
for line in "$(printf '%s\n' "$PHASE6" | grep -F -- 'necessary precondition for an APPROVE')" \
  "$(printf '%s\n' "$PHASE7" | grep -F -- '- **APPROVE**')" \
  "$(printf '%s\n' "$PHASE7" | grep -F -- '- **REQUEST_CHANGES**')"; do
  need "$line" "APPROVE/REQUEST_CHANGES condition" "acceptance criterion"
done

# Why: the aggressive-failure rules sit far above Phase 5, so the exception must be stated before a tester reads them.
accountability="$(awk '/^### Your Accountability as Tester$/{f=1;next} /^- \*\*If you see an error/{f=0} f' "$SKILL")"
need "$accountability" "text above the error-is-a-failure rules" \
  "unavailable browser" "Deadlines" "NOT RUN" "no open-ended investigation" "recovery attempt" "not an intermittent FAIL"

# Why: a criterion that never had a scenario has no not-run scenario to take a section tag or text from.
need "$counting" "Not-run counting paragraph" \
  "never had any scenario" "having no scenario" "section that should have covered it"

# Why: with no stated criteria, "every criterion has a scenario that ran" is true even when nothing ran.
need "$counting" "Not-run counting paragraph" \
  "no story acceptance criteria" "PR description's expected behaviors are the criteria" "at least one functional scenario"
for line in "$(printf '%s\n' "$PHASE6" | grep -F -- 'necessary precondition for an APPROVE')" \
  "$(printf '%s\n' "$PHASE7" | grep -F -- '- **APPROVE**')"; do
  need "$line" "APPROVE condition" "at least one functional scenario"
done
need "$(printf '%s\n' "$PHASE7" | grep -F -- '- **REQUEST_CHANGES**')" "REQUEST_CHANGES condition" "no functional scenario ran"

# Why: a timed-out install with no stated outcome gets retried forever.
need "$SECTION" "timed-out install rule" \
  "A timed-out non-browser install is not retried" "each scenario that depends on it is FAIL" \
  "revert-check Project Setup" "not possible"

# Why: a down app must stay a FAIL, not be excused as a missing browser.
need "$SECTION" "browser rule scope" \
  "Installs, background commands and browser checks each have a deadline." \
  "fails to launch or acquire the browser" "navigation error because the app is down" "is FAIL"
case "$SECTION" in *"Every wait in a test run"*) fail "deadlines subsection claims every wait has a deadline" ;; esac

need "$(awk '/^## The test round$/{f=1;next} /^##/{f=0} f' "$TESTER_AGENT")" "tester.md test round" \
  "Deadlines: Installs, Background Commands and Browsers" "testing-prs"
need "$(cat "$PLUGIN_CLAUDE")" "plugin CLAUDE.md" "tests/test_tester_deadlines.sh"

if [ "$FAILURES" -eq 0 ]; then
  echo "PASS: test_tester_deadlines.sh"
  exit 0
fi
echo "$FAILURES failure(s)" >&2
exit 1

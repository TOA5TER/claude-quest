#!/usr/bin/env bash
# Reports where a branch is checked out: primary, linked <path>, or absent.
# Usage: worktree-state.sh --repo <repo root> --branch <name> [--porcelain-file <path>]
set -uo pipefail

repo=""
branch=""
porcelain_file=""

fail() {
  echo "error: $1"
  exit 2
}

while [ $# -gt 0 ]; do
  case "$1" in
    --repo) [ $# -ge 2 ] || fail "--repo needs a value"; repo="$2"; shift 2 ;;
    --branch) [ $# -ge 2 ] || fail "--branch needs a value"; branch="$2"; shift 2 ;;
    --porcelain-file) [ $# -ge 2 ] || fail "--porcelain-file needs a value"; porcelain_file="$2"; shift 2 ;;
    *) fail "unknown argument: $1" ;;
  esac
done

[ -n "$branch" ] || fail "--branch is required"
if [ -z "$porcelain_file" ]; then
  [ -n "$repo" ] || fail "--repo is required"
  listing=$(git -C "$repo" worktree list --porcelain 2>&1) || fail "git worktree list failed: $listing"
else
  [ -r "$porcelain_file" ] || fail "cannot read porcelain file: $porcelain_file"
  listing=$(cat "$porcelain_file")
fi

printf '%s\n' "$listing" | awk -v want="refs/heads/$branch" '
  function finish() {
    if (n > 0 && held) {
      if (n == 1) { print "primary" } else { print "linked " path }
      found = 1
      exit
    }
  }
  /^worktree / { if (seen) finish(); seen = 1; n++; path = substr($0, 10); held = 0; next }
  /^branch / { if ($2 == want) held = 1; next }
  END { if (!found) { if (seen && held) { if (n == 1) print "primary"; else print "linked " path } else print "absent" } }
'
exit 0

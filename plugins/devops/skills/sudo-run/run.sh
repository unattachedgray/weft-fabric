#!/usr/bin/env bash
# One command for a root script: check it, open the terminal, wait, report.
#
# Usage: run.sh <root_script> [title]
#
# <root_script> is plain bash that runs AS ROOT: no `sudo` inside it. The whole
# script runs under one `sudo bash`, with stdin closed, so it must not ask
# questions. For a job that needs a keyboard (ssh passphrase, LUKS, a login
# URL), write a cmd.sh and use launch.sh + wait.sh instead: see SKILL.md.
#
# Blocks until the job ends, prints the full log and a footer, and exits with
# the script's exit code (130 cancelled or window closed, 75 stalled: wait.sh).
# The job dir and its log are kept.
set -euo pipefail

if [ $# -lt 1 ] || [ $# -gt 2 ]; then
  echo "usage: $0 <root_script> [title]" >&2
  exit 2
fi
SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ -f "$1" ] || { echo "script not found: $1" >&2; exit 2; }
SCRIPT="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
if ! bash -n "$SCRIPT"; then
  echo "syntax check failed: $SCRIPT (no terminal was opened)" >&2
  exit 2
fi

NAME="$(basename "$SCRIPT" .sh | tr -c 'A-Za-z0-9._-' '-' | cut -c1-40)"
JOB="${XDG_STATE_HOME:-$HOME/.local/state}/sudo-jobs/${NAME%-}-$(date +%s)"
mkdir -p "$(dirname "$JOB")"
JOB="$(mktemp -d "$JOB-XXXXXXXX")"

# Run a private copy, so what the owner reviews in the window is what runs.
install -m 600 "$SCRIPT" "$JOB/root.sh"
printf '%s\n' "${2:-$(basename "$SCRIPT")}" > "$JOB/title"
cat > "$JOB/cmd.sh" <<EOF
sudo bash "$JOB/root.sh" </dev/null
EOF

if [[ -n "${RK_ELEVATION_PROJECT:-}" ]]; then
  # The waiting terminal owns the job. The dashboard has no command or script endpoint.
  rk -p "$RK_ELEVATION_PROJECT" ask "Review an administrator task on this machine?" \
    --elevation --finding "${2:-An RK worker needs a local administrator review.}" --timeout 180 \
    >/dev/null || { echo "Local review unavailable or declined." >&2; exit 130; }
  touch "$JOB/local-review"
  bash "$SKILL_DIR/launch.sh" "$JOB" >/dev/null 2>&1 || { echo "Terminal could not open." >&2; exit 1; }
  rk -p "$RK_ELEVATION_PROJECT" report "Review the proposed administrator action in the local terminal." >/dev/null || true
  code=0
  bash "$SKILL_DIR/wait.sh" "$JOB" >/dev/null 2>&1 || code=$?
  rk -p "$RK_ELEVATION_PROJECT" report "Local administrator review ended with exit code $code." >/dev/null || true
  echo "Local review exit code $code"
  exit "$code"
fi
bash "$SKILL_DIR/launch.sh" "$JOB" >&2
exec bash "$SKILL_DIR/wait.sh" "$JOB"

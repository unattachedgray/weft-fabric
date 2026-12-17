#!/usr/bin/env bash
# Runs INSIDE the newly-opened terminal window.
# Shows what will run, authenticates sudo interactively (visible password
# prompt), runs the job's cmd.sh, tees all output to output.log, and writes
# exit_code when finished.
#
# Usage: runner.sh <job_dir>
#   <job_dir>/cmd.sh      -> the commands to run (may use `sudo` freely)
#   <job_dir>/root.sh     -> optional: the root script cmd.sh runs (run.sh mode);
#                            shown for review instead of cmd.sh
#   <job_dir>/title       -> optional one-line description for the header
#   <job_dir>/output.log  <- live combined stdout+stderr (created here)
#   <job_dir>/runner.pid  <- this process; wait.sh uses it to see a closed window
#   <job_dir>/state       <- auth | running | done
#   <job_dir>/stalled     <- present while a job process sits in state T
#   <job_dir>/exit_code   <- created ONLY when finished; contains the code
set -u

JOB_DIR="${1:?usage: runner.sh <job_dir>}"
# The password prompt and the closing prompt need a keyboard: refuse without one.
if ! [ -t 0 ]; then
  echo "runner.sh must run inside a terminal window (launch.sh opens one)." >&2
  [ -d "$JOB_DIR" ] && echo 126 > "$JOB_DIR/exit_code"
  exit 126
fi
LOG="$JOB_DIR/output.log"
CMD="$JOB_DIR/cmd.sh"
: > "$LOG"
echo "$$" > "$JOB_DIR/runner.pid"
echo auth > "$JOB_DIR/state"
rm -f "$JOB_DIR/stalled"

finish() { # finish <code>: write exit_code LAST and atomically
  echo done > "$JOB_DIR/state"
  printf '%s\n' "$1" > "$JOB_DIR/exit_code.tmp" && mv "$JOB_DIR/exit_code.tmp" "$JOB_DIR/exit_code"
}

SHOW="$CMD"
[ -f "$JOB_DIR/root.sh" ] && SHOW="$JOB_DIR/root.sh"
TITLE="$(head -n 1 "$JOB_DIR/title" 2>/dev/null || true)"

clear 2>/dev/null || true
echo "==============================================="
echo "  sudo runner${TITLE:+: $TITLE}"
echo "  Job dir : $JOB_DIR"
echo "  Log     : $LOG"
echo "==============================================="
echo
nl -ba "$SHOW"
echo
echo "-----------------------------------------------"
echo "  Review the commands above. Enter your sudo"
echo "  password to run them, or press Ctrl+C to cancel."
echo "-----------------------------------------------"
echo

if [ -f "$JOB_DIR/local-review" ]; then
  echo "RK requested review only. Type RUN then Enter here (input hidden) to authorize this script, or press Enter to cancel."
  if ! IFS= read -rs answer || [ "$answer" != RUN ]; then
    finish 130
    exit 130
  fi
  unset answer
fi

# Authenticate (the prompt is visible in this window only). A password prompt
# times out after a few minutes; an owner who is away is not a failure, so ask
# again until a password is accepted or the owner cancels.
trap 'echo; echo "Cancelled." | tee -a "$LOG"; finish 130; exit 130' INT
until sudo -v; do
  echo "No password accepted. Asking again (Ctrl+C cancels)."
  sleep 1
done
trap - INT

# NOTE: Do NOT add a `sudo -n true` keepalive loop here.
# Ubuntu 25.10+ ships sudo-rs, which allocates a pty and seizes terminal state on
# EVERY invocation. A periodic sudo in this process group hands the terminal back
# and forth; the relaying sudo eventually lands in a background process group,
# takes SIGTTOU on its next write, stops, and forwards the stop down to the job.
# The symptom is a job frozen in state T that a plain SIGCONT resumes to a clean
# exit. If a long job outlives the sudo timestamp, sudo just reprompts in this
# visible window, which is the behaviour we want anyway.
#
# The same frozen-in-T symptom was also seen with no keepalive at all
# (2026-12-11: apt-get stopped right after dpkg finished and sat for three
# hours). The trigger is not known, so the watchdog below does not try to
# prevent it: it reports it and tries to resume it.

# Watchdog: a job process in state T (stopped) never finishes on its own.
# Record it in <job>/stalled for wait.sh, and try to resume it. The stopped
# process belongs to root in another session, so a plain kill is refused, and
# SIGCONT sent to the relaying sudo is not passed on (tested 2026-12-11). What
# is left is one `sudo -n kill -CONT`, which works while this terminal's sudo
# timestamp is valid and fails harmlessly after that. It runs only when the job
# is already frozen, at most once every 30 s: this is not a keepalive.
descendants() { # print "pid stat comm" for every descendant of this runner
  ps -eo pid=,ppid=,stat=,comm= | awk -v root="$$" '
    { pp[$1]=$2; st[$1]=$3; cm[$1]=$4 }
    END { for (p in pp) { q=p; n=0
            while ((q in pp) && q!=root && q!=1 && n++<64) q=pp[q]
            if (q==root && p!=root) print p, st[p], cm[p] } }'
}
watchdog() {
  local seen=0 stopped
  while sleep 5; do
    stopped=$(descendants | awk '$2 ~ /^T/ {printf "%s:%s ", $1, $3}')
    if [ -z "$stopped" ]; then
      seen=0; rm -f "$JOB_DIR/stalled"; continue
    fi
    seen=$((seen + 1))
    echo "$stopped" > "$JOB_DIR/stalled"
    if [ "$seen" -eq 2 ] || [ $((seen % 6)) -eq 0 ]; then
      echo "[runner] stopped (state T): ${stopped}- trying SIGCONT" >> "$LOG"
      # shellcheck disable=SC2046
      sudo -n kill -CONT $(descendants | awk '$2 ~ /^T/ {print $1}') </dev/null >/dev/null 2>&1 \
        || echo "[runner] could not resume it (sudo timestamp expired?)" >> "$LOG"
    fi
  done
}

echo running > "$JOB_DIR/state"
echo "### START $(date '+%Y-%m-%dT%H:%M:%S%z')" | tee -a "$LOG"
watchdog &
WATCHDOG=$!
set -o pipefail
bash "$CMD" 2>&1 | tee -a "$LOG"
ec=${PIPESTATUS[0]}
kill "$WATCHDOG" 2>/dev/null; wait "$WATCHDOG" 2>/dev/null
rm -f "$JOB_DIR/stalled"
echo "### END $(date '+%Y-%m-%dT%H:%M:%S%z') (exit code: $ec)" | tee -a "$LOG"

finish "$ec"

echo
if [ "$ec" -eq 0 ]; then
  echo "Finished with exit code 0 (already reported). This window closes in 5 seconds."
  sleep 5
else
  echo "Finished with exit code $ec (already reported)."
  read -rp "Press Enter to close this window... "
fi
exit "$ec"

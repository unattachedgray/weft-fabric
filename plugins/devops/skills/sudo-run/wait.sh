#!/usr/bin/env bash
# Blocks until a sudo-run job ends, then prints its log and exits with its code.
# Run it in the background: your CLI wakes you when it returns. It never waits
# silently on a job that cannot finish.
#
# Usage: wait.sh <job_dir>
# Exit code:
#   the job's own code   the job ran to its end
#   130                  the terminal was closed or the owner cancelled
#   75                   a job process has sat in state T (stopped) for 90 s and
#                        the runner's SIGCONT did not resume it; the job is still
#                        alive. Read the message, resume it, run wait.sh again.
set -u

JOB_DIR="${1:?usage: wait.sh <job_dir>}"
LOG="$JOB_DIR/output.log"
START=$(date +%s)
stalled_for=0

print_log() {
  [ ! -f "$JOB_DIR/local-review" ] || return 0
  [ -s "$LOG" ] || return 0
  cat "$LOG"
  [ "$(tail -c 1 "$LOG" | wc -l)" -eq 0 ] && echo
  return 0
}
footer() { echo "[sudo-run] $1 (exit $2, $(( $(date +%s) - START ))s) — $JOB_DIR"; }

while [ ! -f "$JOB_DIR/exit_code" ]; do
  pid=$(cat "$JOB_DIR/runner.pid" 2>/dev/null || true)
  if [ -n "$pid" ] && ! kill -0 "$pid" 2>/dev/null; then
    sleep 1 # the runner writes exit_code just before it exits
    [ -f "$JOB_DIR/exit_code" ] && break
    print_log
    footer "Terminal closed before completion; the job did not finish" 130 >&2
    exit 130
  fi
  if [ -f "$JOB_DIR/stalled" ]; then
    stalled_for=$((stalled_for + 2))
    if [ "$stalled_for" -ge 90 ]; then
      print_log
      {
        echo "[sudo-run] STALLED: stopped process(es) $(cat "$JOB_DIR/stalled" 2>/dev/null)"
        echo "[sudo-run] The job is alive but frozen in state T, and the runner could not resume it."
        echo "[sudo-run] Resume it with a second job whose root script runs: kill -CONT <pid>"
        echo "[sudo-run] Then run wait.sh on this job dir again. Do not start the same work twice."
      } >&2
      footer "Stalled" 75 >&2
      exit 75
    fi
  else
    stalled_for=0
  fi
  sleep 2
done

ec=$(cat "$JOB_DIR/exit_code")
print_log
case "$ec" in
  0)   footer "Finished" "$ec" ;;
  130) footer "Cancelled by the owner" "$ec" >&2 ;;
  *)   footer "Failed" "$ec" >&2 ;;
esac
exit "$ec"

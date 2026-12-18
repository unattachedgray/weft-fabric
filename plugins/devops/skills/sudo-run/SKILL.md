---
name: sudo-run
description: Run commands that need sudo (or any interactive password) by spawning a real terminal window for the password prompt, logging all output to a file, and watching for completion. Built for native Ubuntu Linux (ptyxis, gnome-terminal, x-terminal-emulator) with WSL/Windows fallback. Use whenever a task needs sudo or interactive credentials.
clis: claude, codex, gemini, dsh, pi
clis-why: Spawns a real terminal for the password prompt — works anywhere with a desktop session.
---
# sudo-run

The Bash tool runs non-interactively, so any `sudo` that needs a password hangs or
fails. This skill opens a **real terminal window** on Ubuntu (or WSL/Windows) where the
user reviews the commands and types their password, runs them, and **reports the
full log and exit code back to you** when the job ends.

## When to use
- Any command needing `sudo` with a password (`apt`, `systemctl`, `mount`, `dd`, `chmod` on system files, etc.).
- Any other interactive secret prompt (`ssh` passphrase, LUKS, etc.): use the `cmd.sh` form below.
- NOT needed if passwordless sudo (`NOPASSWD`) is configured — just use the Bash tool then.

## Files in this skill
- `run.sh` — the one command for a root script: syntax check, open the window, wait, print the log, exit with the script's code.
- `launch.sh` — opens the new terminal window (native Linux: `ptyxis`, `gnome-terminal`, `alacritty`, `konsole`, `x-terminal-emulator`, `xterm`; macOS: `Terminal.app` via `open` on a `.command` file; WSL fallback: `wt.exe`, `cmd.exe`).
- `runner.sh` — runs inside the window: shows the commands with line numbers, authenticates sudo, runs the job, tees to `output.log`, writes `exit_code`. A watchdog in it reports and tries to resume a job process that froze.
- `wait.sh` — blocks until a job ends and reports it. It also returns when the window was closed or the job froze, so you never wait on a job that cannot finish.

## RK dashboard review

RK-managed workers set `RK_ELEVATION_PROJECT`. An external CLI can set it to the registered project name for a single invocation of run.sh. Use a short, non-sensitive title describing the target, reason and impact. Keep all credentials out of the title and script. The dashboard can request local review or decline. A failed request stops before launch. Review the script and type RUN in the separate local terminal to proceed. Only sudo handles authentication. RK receives the exit status and no job log. Verify results separately using non-sensitive checks. Outside this mode the normal procedure below applies.

## Procedure: a root script (the normal case)

### 1. Write one self-contained root script
```bash
cat > "$SCRATCH/fix-thing.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "run as root"; exit 1; }
cp -a /etc/thing.conf /etc/thing.conf.bak-$(date +%Y%m%d)   # back up what you edit
apt-get install -y <pkg>
systemctl restart thing
systemctl is-active thing                                    # read the result back
echo "RESULT: done"
EOF
```
- It runs **as root under one `sudo bash`**: do not put `sudo` inside it. One
  sudo call per job is deliberate; every extra call is another terminal handoff.
- Its stdin is closed. It must not ask questions (`apt-get -y`, `DEBIAN_FRONTEND=noninteractive`).
- End with read-back lines, so the returned log proves the change.
- Make it idempotent: a job that stopped part-way is repaired by running it again.

### 2. Run it, in the background
```bash
SKILL="$HOME/dev/weft-fabric/plugins/devops/skills/sudo-run"
bash "$SKILL/run.sh" "$SCRATCH/fix-thing.sh" "Fix thing: install pkg, restart"
```
Start this as a **background command** and end your turn (or carry on with other
work). **Tell the user a terminal window has opened and to enter their password
there.** Do not poll: the command returns by itself, prints the whole log and
one footer line, and exits with the script's exit code.

`run.sh` refuses a script that fails `bash -n`, before any window opens. It runs
a private copy of the script, so what the user reviewed is what runs.

### 3. Read the result
| Exit code | Meaning | Do |
|---|---|---|
| the script's own code | the job ran to its end | read the log; verify on the live system |
| `130` | the user cancelled with Ctrl+C, or closed the window | nothing ran to completion; read state back before you retry |
| `75` | a job process sat in state `T` (stopped) for 90 s and did not resume | the job is still alive: see *A frozen job* |
| `2` | bad arguments or a syntax error | fix the script |

The job dir (printed in the footer, under `~/.local/state/sudo-jobs/`) keeps
`output.log`; job dirs older than a day are pruned at the next launch.

## Procedure: a job that needs a keyboard
For an ssh passphrase, a LUKS prompt, or several separate privileged steps,
write a `cmd.sh` (it may call `sudo` itself), then launch and wait:
```bash
SKILL="$HOME/dev/weft-fabric/plugins/devops/skills/sudo-run"
JOB="${XDG_STATE_HOME:-$HOME/.local/state}/sudo-jobs/<short-name>-$(date +%s)"
mkdir -p "$JOB"
cat > "$JOB/cmd.sh" <<'EOF'
set -e
ssh -t host 'sudo systemctl restart thing'
echo "RESULT: done"
EOF
bash "$SKILL/launch.sh" "$JOB"      # must print: runner handshake verified
bash "$SKILL/wait.sh" "$JOB"        # background; same exit codes as run.sh
```
Any launcher result other than `runner handshake verified` is a launch failure;
`launcher.log` in the job dir holds the terminal diagnostics.

## What the user sees
The window prints the script with line numbers, then the password prompt.
Ctrl+C cancels. The prompt does not give up: when it times out because the
user is away, it asks again, so the window is still ready when they return. On
success the window closes after five seconds; on failure it stays open.

## A frozen job
A job can freeze in state `T` (stopped) with no error, and would otherwise sit
for hours. Known cases on Ubuntu 25.10+ (sudo-rs): a repeated `sudo` in the
runner's process group, and once an `apt-get` that stopped right after `dpkg`
finished, with no known trigger.
- The runner's watchdog writes the stopped pids to `<job>/stalled` and tries one
  `sudo -n kill -CONT` from inside the window, which works while the window's
  sudo timestamp is valid. A job that resumes just carries on, and its log has
  a `[runner] stopped` line.
- If it does not resume, `wait.sh` returns `75` and names the pids. Resume with
  a second job whose root script is `kill -CONT <pid>`, then run `wait.sh` on the
  first job dir again. A resumed job exits cleanly. Do not start the same work
  a second time while the first job is alive.

## Rules
- Never ask for a password in chat, and never pass one by stdin or environment.
- Never add a keepalive that calls `sudo` on a timer (see the note in `runner.sh`).
- One job at a time per piece of work. Wait for the result before you decide the next step.

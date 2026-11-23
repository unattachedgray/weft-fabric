# How the trainers were built, and what they taught

SKILL.md holds the rules. This file holds the evidence behind them: how each trainer in `~/Games` actually works, which practices each one has, and the recipes and traps that came out of building them. Read the card for the trainer closest to your game, then the recipe for the part you are building.

Surveyed 2026-11-05. Each card names files relative to its trainer folder.

## The trainers

### Bannerlord (`Bannerlord Trainer`) — managed module and leased bridge

- **Attach.** A C# module (`SubModule.cs`) runs inside the game. The panel talks to it through files: `bridge.py` writes `command.txt` and reads `status.txt`. A status older than 3 s is stale, and every command carries a protocol number, a client UUID, a revision and a session-bound action id. The build is locked by the SHA-256 of the TaleWorlds DLLs.
- **Launch.** The panel button and the game's own menu entry both run `launch.py`: `flock` on `launch.lock`, `notify-send` if the game already runs, then `flatpak run --unshare=network --command=bottles-cli … --program-id …`. `BANNERLORD_TEST_PREFIX` and `BANNERLORD_TEST_ARGS` are test hooks.
- **Load timing.** `loadwatch.py` shows a countdown and records process, window, module, campaign and map stages in `~/.local/state/bannerlord-trainer/load-times.jsonl`. `loadtimes.py` estimates from the median of recent runs.
- **Placement.** `loadwatch.py` `Watch.place()` is the reference implementation of hide-move-show (see the recipe below).
- **Panel.** `Gtk.Application` for single instance, command-line actions through `HANDLES_COMMAND_LINE`, presets saved atomically at mode 0600, "Open games on" menu.
- **Install.** `tools/install-on-exit.py` waits for the game to exit, then installs atomically. `releases/before-*` keep sources and binaries.

### GTA San Andreas (`GTA SA Trainer`) — `/proc/<pid>/mem` with re-applied switches

- **Attach.** SHA-256 plus a marker dword, mapped-executable identity at `00400000-`, start time from `/proc/<pid>/stat`. Switches are re-applied every 250 ms. The ASI export is resolved in the image the game loaded, not the file on disk.
- **Launch.** `launcher/gta-sa-launch` (bash) runs bottles-cli and corrects placement for two minutes. No lock, no countdown. `GTA_SA_LAUNCH_CMD` is the test hook.
- **Panel.** Native Wayland on purpose: as an X11 window it shared the game's XWayland server, and a click on the panel made CJ punch. No hotkeys. Effects stay insensitive until the player pointer is ready.

### StarCraft (`StarCraft Trainer`) — stopped-thread code patches through gdb

- **Attach.** Each code change is a gdb transaction: stop all threads, check program counters, offline mode, expected bytes and identity, write, read back, roll back on any failure. Hooks live in `.rdata` padding after a live permission check.
- **Launch.** `gtk-launch starcraft-classic`. No placement, no lock.
- **Panel.** Patches suspend outside offline gameplay and re-apply when it returns; the selection is kept separate from what is active. `MODLOG.md` records the stop rule: three failed rounds on one phenomenon means change approach.

### Dune Awakening (`Dune Trainer`) — Unreal under Proton

- **Attach.** Builds are identified by PE timestamp and image size (`builds.py`) because the version string lies. Unreal signatures are checked against live structures, with gates for BattlEye, authority and network. `game_access.c` is an LD_PRELOAD that permits same-user ptrace.
- **Launch.** `launch.py` from the solo menu entry starts the panel, then Proton directly with `-nobattleye`. Output in `evidence/solo-launch.log`.
- **Panel.** Attaches every 3 s, rolls back a failed apply and leaves it pending with the reason in a tooltip, and shows "N applied · M waiting". Never retries an uncertain one-time grant.

### SuperPower 2 (`SuperPower 2 Trainer`) — simulation state with preview and undo

- **Attach.** A process table scoped to the bottle: the Wine preloader, `WINEPREFIX` in the environment, and the maps, with server and client roles told apart. Transactions pause the game with SIGSTOP.
- **Launch.** `game_launcher.launch()` takes two locks, refuses with more than one client, cleans stale processes by pidfd plus a start token, checks that ports 5555 and 5556 are free, then waits 60 s for a client.
- **Placement.** A Bottles `pre_script` starts `scripts/place-window.py` inside the game's Flatpak namespace. HDMI-1 is hardcoded rather than read from `game_monitor`.

### Ghost of Tsushima (`Ghost Trainer`) — validated code caves

- **Attach.** SHA-256, mapped-executable identity checked through `/proc/<pid>/root` as well, exactly one candidate, start time. Hooks are player-only and go through the gdb thread check. The disk executable is never patched.
- **Launch (2026-11-05).** "Launch game" in the panel, `ghost-trainer launch`, or the menu entry's "Launch game with trainer" action. `launch.py` locks, refuses a second copy, starts bottles-cli and logs each stage. The panel polls every second for five minutes, waits until the process is eight seconds old, then applies every saved selection. Measured: process at 6.9 s, attached at 16.1 s.
- **Placement.** The bottle runs Wine's native Wayland driver, so X11 placement cannot reach the window; `launch.py` detects `wayland: true` and logs that it skipped placement. Its X11 path was verified on a stand-in window.
- **Panel.** X11 window at 88 % opacity, keep-above, no focus on map, coloured light, Unix datagram socket for commands, tones for on, off and error, preferences at mode 0600.
- **Gait speed (2026-11-05).** The one movement hook scales every gait alike, so "walk 2×, run 3×" (first 3× and 8×) is done in the panel: `gait.py` divides Jin's measured horizontal speed by the factor active for the whole window to get his natural speed, classifies walk or run with hysteresis, and rewrites the hook's factor. Windows in which the factor changed are discarded, and teleport-sized jumps are ignored. The general lesson: when a hook cannot see the state you need, infer it from a quantity you already read, and divide out your own effect first.

## Practice matrix

B Bannerlord · G GTA SA · S StarCraft · D Dune · P SuperPower 2 · Gh Ghost. "partial" means the check exists only in one path.

| Practice | B | G | S | D | P | Gh |
|---|---|---|---|---|---|---|
| Launch button in the panel | yes | yes | yes | no | yes | yes |
| Launch lock (`flock`) | yes | no | no | no | yes | yes |
| Refuses to launch a second copy | yes | partial | partial | yes | yes | yes |
| The game's own menu entry goes through the trainer launcher | yes | yes | no | solo entry | wrapper | no |
| `--unshare=network` | yes | no | no | n/a | lab only | no |
| Launch log | yes | yes | no | yes | yes | yes |
| Load countdown from timing history | yes | no | no | no | no | no |
| Monitor from `game_monitor` | yes | yes | no | no | hardcoded | yes, X11 only |
| Hide-move-settle-show placement | yes | no | no | no | no | yes, X11 only |
| Monitor choice in the panel | yes | no | no | no | no | yes |
| Attaches on its own | bridge | no | no | 3 s | 4 s | 1 s after launch, else 5 s |
| Playable-state gate before effects | yes | yes | yes | yes | yes | values only; code patches apply at attach |
| Single panel instance | GApplication | flock | flock | GApplication | no | flock and socket |
| Persistent selections | yes | no | no | yes | no | yes |
| Global hotkeys through the router | yes | no | no | yes | no | yes |
| Effects expire when the panel dies (lease) | yes | no | no | no | no | patches restore on close only |
| `releases/before-<feature>/` | yes | no | no | backups | `upgrade/` | backups |
| Install on game exit | yes | no | no | no | no | no |
| `MODLOG.md` | no | no | yes | yes | yes | no |
| Behaviour tests on a private display | yes | `:94` | `:93` | live | `:93` | Xvfb unit tests |

## Recipe: launch from the trainer and connect automatically

1. Put the launch in its own script (`launch.py`), not in the panel. The panel starts it with `start_new_session=True` and no inherited pipes, so closing the panel never takes the game down.
2. In the script, take a `flock`, and refuse when `mapped_pids()` already finds the game. Two clicks must not start two copies.
3. Use the Bottles program id the bottle already has (`bottles-cli run -b <bottle> --program-id <id>`). Read it from `bottle.yml`, never invent one.
4. Offer a test hook (`<GAME>_LAUNCH_CMD`) that replaces the game with a stand-in, so placement and logging can be tested without starting the game.
5. In the panel, poll for the process quickly for a bounded time after a launch (1 s for five minutes on Ghost), then fall back to the normal interval. Say what you are waiting for: process, age, or a playable save.
6. Do not attach the instant the executable maps. Wait until the process has run a few seconds (eight on Ghost), then run the full attach with its version and signature checks. Apply saved selections through the same path a reconnect uses, so there is one code path to test.
7. Log the launch and the attach time to `~/.local/state/<trainer>/launch.log`. That number is the start of a load-time history.
8. Give the menu entry a "Launch game with trainer" desktop action that runs `<trainer> launch`, and let that command open the panel when none is running.

## Recipe: put the game on the chosen monitor

Read the choice from `~/Games/trainer_common/game_monitor.py`; offer `game_monitor.options()` in the panel and save with `game_monitor.choose()`. Move windows with `trainer_common/xplace.py`, which sends `_NET_MOVERESIZE_WINDOW` from a pager source and carries fullscreen across the move.

For each new game window: set `_NET_WM_WINDOW_OPACITY` to 0, move it once, and wait. Move again only when Wine has moved it back or a move was ignored for a few seconds, with a cap on attempts. Show it once its geometry has held still on the target for about 1.5 s. Decide which monitor a window is on by its centre point. Keep watching for a couple of minutes because Wine re-creates or re-maps windows on video-mode changes, and always restore opacity at the end even if the window never settled.

**Check the Wine display driver first.** A bottle with `wayland: true` in `bottle.yml` runs Wine's native Wayland driver. Its windows do not exist in X11: `xdotool`, `xprop` and `_NET_CLIENT_LIST` cannot see them, and GNOME 50 refuses `org.gnome.Shell.Eval`, so nothing outside the shell can move them. The options are to switch that bottle to X11, which changes the rendering path and needs a performance check, or to place the window from inside GNOME Shell with an extension. Detect the driver and log that placement was skipped; never report a placement that could not happen.

## Traps, by trainer

- **Bannerlord.** Replacing the whole `bottle.yml` reverts newer bottle edits; make targeted changes. Pinning the game to seven cores from launch was measured and rejected, because it limits every battle. `install-on-exit.py` still finds the panel with `pgrep -f`, the pattern SKILL.md warns about.
- **GTA SA.** GNOME Shell kept running a cached command for a renamed launcher, so the game opened on the wrong monitor and the new launcher never ran; renaming the `.desktop` file fixed it. `UseTakeFocus=N` stops Wine using the first click only to focus the window.
- **StarCraft.** Assemblers can choose different encodings of one instruction (Keystone's five-byte `A0` against a six-byte `8A05`), which shifted a branch into another instruction. Run the game and its Xvfb in persistent sessions, not orphaned shell jobs.
- **Dune.** The binary reports an old version string after updates; identify the build by Steam build id and PE fields. A guessed constant that did not match live values was discarded rather than tuned.
- **SuperPower 2.** Game time pauses when the window loses focus, which looks like a failed write. The server is `Joshua.exe` and the client `joshua.exe`. The game process survived `xdotool windowclose`. Broad startup breakpoints masked the race they were meant to catch. A sandbox cannot inspect the game's pid.
- **Ghost.** Do not "fix" a hook from a static reading alone. The speed hook pushes Jin back off obstacles above 1×; a hook that scaled the step in both copies of the movement request looked consistent statically, but one copy starts from the stored velocity, so the extra speed compounded and Jin skipped into walls. It was reverted the same day. Localize with per-frame instrumentation first. To replace a live hook, put new code in unused cave bytes and accept only the exact old layout, so a thread still inside the old code can finish, and keep the old code so a revert is just a jump target.
- **Ghost.** Synthetic X11 key injection did not reach GNOME's global bindings, so it does not count as a hotkey test. A timed test must not switch off health protection while Jin is in lethal water. Prototype jumps once targeted writable counter memory instead of hook code; native tests now execute the production patch bytes.

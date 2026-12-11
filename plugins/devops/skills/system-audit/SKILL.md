---
name: system-audit
description: Audit a Linux machine's hardware, OS, boot pipeline, storage I/O, memory, GPU, services, power/thermals, and networking to identify bottlenecks and speed traps, apply safe verified optimizations, and record before/after results for cross-machine comparison. Use whenever the user asks to audit, benchmark, optimize, speed up, or compare a Linux system's performance.
clis: claude, codex, gemini, dsh, pi
clis-why: Plain shell diagnostics plus a reviewed root script — works on any Linux host; root steps go through sudo-run.
---
# System Performance Audit Skill

Follow this principled, evidence-first workflow when auditing any Linux machine.
Do **not** blindly copy fixes from a prior machine — diagnose what actually
bottlenecks *this* host, then compare findings against past baselines.

## Reference Documents

Read these before starting an audit:

1. [audit-template.md](./references/audit-template.md) — Core optimization
   principles, diagnostic command suite, speed-trap catalog across hardware
   profiles, and the reusable report template.
2. [baselines.md](./references/baselines.md) — where the cross-machine
   comparison matrix and the before/after case studies live (the private vault
   note `system-audit-baselines`, never this repo), plus the lessons carried
   forward from earlier audits.

## Audit Workflow

### Phase 1 — Read-Only Baseline Capture (No Changes Yet)
1. Collect the full baseline snapshot from
   [audit-template.md](./references/audit-template.md) across:
   - Hardware, CPU, RAM, swap, and storage topology
   - Boot timing (`systemd-analyze`, `blame`, `critical-chain`, failed units, boot errors)
   - Storage I/O saturation (`/proc/diskstats` vs `/proc/uptime`, `vmstat`, `D`-state tasks, mount options, block queue attributes)
   - Kernel, bootloader (`GRUB`/EFI), initramfs, and package/kernel sprawl
   - GPU drivers, version alignment, runtime power management, and suspend paths
   - Memory/VM/network sysctls, logging, Wi-Fi power save, power profiles, and thermals
   - Enabled services, timers, and desktop autostart entries
2. Compute derived metrics (disk busy %, average read/write latency, cumulative
   `iowait` %, dirty-page ceiling in GiB) instead of quoting raw counters.
3. Compare the host against the recorded baselines (`wrecall system-audit-baselines`) and rank
   discovered bottlenecks by **measured impact** (Critical → High → Medium → Low).
4. Present findings and grouped optimization options to the user **before**
   modifying any system configuration.

### Phase 2 — Safe, Verified Remediation
1. Separate **user-level** tweaks (caches, autostart overrides, browser RAM
   caching) from **root-level** changes.
2. Bundle root changes into a single idempotent, syntax-checked (`bash -n`)
   script with `set -euo pipefail` and automatic first-run backups in
   `/etc/opt-backups-<YYYYMMDD>/`.
3. If the `sudo-run` skill is available, run the root script through it so the user
   can review the script and enter their password in a separate terminal.
4. **Never risk an unbootable system:**
   - Validate `/etc/fstab` (`findmnt --verify`) before rebooting; never mount
     `tmpfs` over live `/tmp` while X11/D-Bus sockets are active.
   - Always keep at least one known-good fallback kernel alongside the target
     kernel and verify `vmlinuz`, `initrd.img`, DKMS modules, and
     `grub-script-check /boot/grub/grub.cfg`.
   - Check `/etc/grub.d/` for custom or GRUB Customizer proxy scripts that can
     silently pin an old kernel even after `update-grub`.
   - Test power-profile changes against fan acoustics (some OEM firmware maps
     `performance` to forced max-fan curves).

### Phase 3 — Post-Reboot Verification & Baseline Recording
1. After the user reboots, re-run the exact same baseline commands and produce
   a **Before vs. After** table (explicitly noting workload differences such as
   open browsers or prior `apt` runs).
2. Confirm every tuning persisted across reboot (running kernel version, mounts,
   udev attributes, sysctl, ZRAM, GPU driver match, Wi-Fi powersave, zero failed
   units).
3. Record the audited machine's before/after summary in the vault note
   `system-audit-baselines` (see [baselines.md](./references/baselines.md)), and
   add any newly discovered speed trap, stated without machine identity, to
   [audit-template.md](./references/audit-template.md) so future audits build
   on this knowledge.

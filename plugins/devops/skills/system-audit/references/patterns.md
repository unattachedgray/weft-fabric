# Reusable Patterns From Earlier Audits

Patterns only. Nothing here names a machine, and an audit adds nothing that
does: this repository is public and carries no machine facts. A pattern is a
symptom, the condition that makes it matter, and the fix with the values that
worked. Check each one against measurements on the host in front of you before
applying it.

## Lessons

1. **Always check `/etc/grub.d/` for proxy or customizer scripts.** `update-grub`
   plus `grub-set-default 0` silently keeps booting an old kernel when GRUB
   Customizer replaced entry 0 with a static snapshot. Point the custom entry at
   the `/boot/vmlinuz` and `/boot/initrd.img` symlinks so it tracks new kernels.
2. **Keep the running kernel as the fallback during cleanup.** It is the one
   kernel known to boot; a pinned GRUB entry can still depend on it.
3. **Never assume the `performance` power profile is free on laptops.** OEM ACPI
   profiles can force maximum fans whatever the CPU temperature is. Test it,
   listen, and return to `balanced` if the fans jump at idle.
4. **Check `RAM size × dirty_ratio` against root storage bandwidth.** Defaults
   tuned for fast SSDs become multi-second freeze traps on USB, SD or HDD media
   with 32 GiB of RAM or more.
5. **Keep privileged changes in one reviewed, syntax-checked script with
   backups,** run it in a real terminal, and verify every metric after the reboot.
6. **Compare like with like.** A package upgrade or an open browser before the
   first measurement inflates write and flush counts; state it beside the numbers.

7. **Never bulk-purge the leftover config of removed packages (`dpkg -l | awk '/^rc/'`).**
   Purging a removed `grub-pc` deletes `/etc/default/grub`, which the installed
   `grub-efi` shares. The machine still boots from the existing `grub.cfg`, but
   the next `update-grub` builds from defaults. Review the list by name, leave
   every `grub*` entry out, and confirm `/etc/default/grub` exists after any
   package cleanup. Restore it from `/usr/share/grub/default/grub`.
8. **Put the boot-loader step last and re-verify it after everything else.** A
   later step in the same script can undo what an earlier check proved.

## Slow root media (USB flash, SD, HDD)

| Symptom | Fix and values that worked |
| :--- | :--- |
| Flash detected as a spinning disk (`rotational=1`, `mq-deadline`, `read_ahead_kb=1024`) | udev rule matched on the device's USB vendor:product ID: `rotational=0`, `scheduler=none`, `read_ahead_kb=128` |
| Root mounted with access-time updates and the 5 s ext4 commit | `noatime,commit=60` on `/` |
| `/tmp` on the slow disk | `tmpfs` for `/tmp` in `/etc/fstab`, sized to about half of RAM; activates on reboot only |
| Gigabytes of dirty pages before a flush | `vm.dirty_background_bytes=16M`, `vm.dirty_bytes=64M`, `vm.vfs_cache_pressure=50` |
| Large copies to one slow external disk on a host whose other disks are fast | Leave the global limits alone; cap that disk only with a udev rule keyed on its serial that writes `1` to `/sys/class/bdi/<maj:min>/strict_limit` and a byte count (512 MiB worked) to `max_bytes`. Measured: peak unwritten data during a 4 GB copy fell from 4.0 GB to 0.4 GB |
| External USB 3.2 Gen2 UAS NVMe SSD reported as spinning disk (`rotational=1`, `ID_BUS=ata`, assigned `bfq` + `read_ahead_kb=8192`) | Override built-in `60-ioschedulers` / `61-writeback-limits` with a priority `62-` udev rule keyed on `ENV{ID_SERIAL_SHORT}`: `rotational=0`, `scheduler=none`, `read_ahead_kb=256`, `bdi/strict_limit=1`, `bdi/max_bytes=268435456` (256 MiB) |
| Every log line written twice | `journald` `Storage=volatile` with a 64M cap, remove `/var/log/journal`, disable `rsyslog` |
| NVIDIA suspend dumps VRAM to disk (`NVreg_TemporaryFilePath=/var`) | set it to `/tmp` once `/tmp` is `tmpfs` |
| Browser cache and session writes | Firefox `user.js`: `browser.cache.disk.enable=false`, a 512 MiB memory cache, `browser.sessionstore.interval` 60 s |

## Memory, network, limits

| Symptom | Fix and values that worked |
| :--- | :--- |
| No swap at all | `systemd-zram-generator`: `zstd`, half of RAM, priority 100; `vm.swappiness=100`, `vm.page-cluster=0` |
| `fs.inotify.max_user_instances=128` | `max_user_watches=524288`, `max_user_instances=1024` |
| Wi-Fi power save on (`wifi.powersave = 3`, Intel `iwlwifi`) | NetworkManager `wifi.powersave = 2` |
| Default `cubic` TCP | `net.core.default_qdisc=fq`, `net.ipv4.tcp_congestion_control=bbr` |
| `ananicy-cpp` hitting its default `MemoryHigh=16M` cgroup cap and swapping into ZRAM (modern rule sets use ~18–23 MiB RSS) | Systemd drop-in raising `MemoryHigh=48M`, `MemoryMax=96M` (measured: swap dropped to `0 B`) |

## Boot

Units that commonly stall `graphical.target` on a Ubuntu or Mint desktop, worst
on a small I/O queue. Disable only those the host does not use:

- Live-ISO leftovers: `casper*` (a failing `casper-md5check` is the usual failed unit), `ubiquity`
- `NetworkManager-wait-online`, `ModemManager`
- `e2scrub_reap` and the `e2scrub_*` timers, `lvm2-*`, `dm-event`, `md*` timers on a host with no LVM or RAID
- `cups*` with no printer, `motd-news.timer`

Desktop autostart entries that are usually dead weight (override in
`~/.config/autostart/`): `ubiquity-mint`, `bump-virtualbox-resolution`, `orca`,
`onboard`, `mintwelcome`, `warpinator`, `Evolution-alarm-notify`.

Boot stalls and early-boot errors on modern Wayland / rolling desktops:

- **Plymouth `two-step` end-animation stall (`UseEndAnimation=true`):**
  Multi-frame splash themes can hold `plymouth-quit.service` on
  `graphical.target`'s critical chain for 4+ s before the display manager
  starts. Remove `splash` from the kernel cmdline (and rebuild bootloader /
  initramfs) or set `UseEndAnimation=false` (measured: userspace boot dropped
  ~3.3–4.3 s).
- **Invalid `/etc/vconsole.conf` `KEYMAP`** (e.g. `KEYMAP=ko`, which does not
  exist in `kbd`): causes `systemd-vconsole-setup` to fail repeatedly at boot.
  Keep `XKBLAYOUT` for Wayland/X11, set `KEYMAP=us` for TTY, and rebuild
  initramfs.

## Hybrid GPU, power daemons, and rolling maintenance

| Symptom | Fix and values that worked |
| :--- | :--- |
| NVIDIA `PreserveVideoMemoryAllocations` active while `nvidia-{suspend,hibernate,resume}.service` are disabled (`/usr/lib/systemd/system-sleep/nvidia` only runs `resume` on `post`) | Enable `nvidia-suspend.service`, `nvidia-hibernate.service`, and `nvidia-resume.service`; set `options nvidia NVreg_TemporaryFilePath=/tmp` when `/tmp` is `tmpfs` |
| `intel_lpmd.service` enabled on pre-Meteor-Lake CPUs with no platform XML (falls back to `<Mode>-1</Mode>` no-op while logging `sched_itmt_enabled` errors) | Disable `intel_lpmd.service` |
| `nvidia-powerd.service` failing startup on OEM BIOS lacking JPAC/DC tables (`CRITICAL! JpacCore::startUp() failed` + continuous error spam and idle CPU burn) | Disable `nvidia-powerd.service` and confirm GPU still enters fine-grained Runtime D3cold (`suspended`, Video Memory `Off`) |
| Unbounded pacman cache or unchecked btrfs on rolling installs | Enable `paccache.timer` and `btrfs-scrub@-.timer` |
| Laptop needs silent `s2idle` sleep by default but on-demand remote wake over Wi-Fi (Intel `iwlwifi` / CNVi) | Arm `iw phy0 wowlan enable magic-packet`, PCI `power/wakeup=enabled`, ACPI `CNVW` wakeup, and NM `wifi.wake-on-wlan=8` via a boot/resume oneshot unit; verify sub-second resume with `0000:00:14.3/power/wakeup_active_count` vs an RTC fallback alarm |
| Closed-lid laptop immediately re-suspends after remote wake on KDE Plasma 6, or overheats under GPU load while shut | On `PrepareForSleep(false)` with lid closed, inhibit PowerDevil (`PolicyAgent.AddInhibition`) + `systemd-inhibit` only while real SSH child processes, leases, or inference jobs are active (ignore idle `-N` SSH tunnels); pair with a UPower `LidIsClosed` daemon applying `nvidia-smi -pl` + `-lgc` + `power-saver` while closed, lifting on open or timed `--full-speed` boost with an `82°C` thermal ceiling |
| KDE Plasma 6 PowerDevil config edits via `kwriteconfig6` do not take effect after `reparseConfiguration` alone | Call `qdbus6 org.kde.Solid.PowerManagement /org/kde/Solid/PowerManagement loadProfile true` after `reparseConfiguration`, and read back `HandleButtonEvents.lidAction` (`0`=NoAction, `1`=Sleep, `64`=TurnOffScreen without locking) |

## Package and kernel sprawl

- Many installed kernels fill `/boot` and slow every initramfs rebuild. Purge
  down to the target kernel plus one fallback.
- A loaded NVIDIA kernel module older than the userspace libraries breaks
  `nvidia-smi` and NVML until a reboot into the matching DKMS build. Purge
  packages of the previous driver branch.
- Reclaim `/var/cache/apt` and stale per-user caches (`~/.cache/Homebrew`,
  `~/.cache/mintinstall`).

## What a typical result looks like

On a high-RAM laptop that boots from a USB stick, this set cut the time to a
ready desktop by about half, disk busy time since boot from about 70% to about
13%, and cumulative `iowait` from about 7% to under 2%. Use these as the order
of magnitude to expect, not as a target.

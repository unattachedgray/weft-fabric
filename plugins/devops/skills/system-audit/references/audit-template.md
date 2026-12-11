# Linux System Performance Audit Template & Principles

Use this document as a repeatable blueprint for auditing any Linux machine
(laptop, desktop, workstation, homelab, or portable USB install). Specific fixes
vary by hardware, storage medium, and workload — **the principles and
measurement discipline stay constant.**

---

## 1. Core Audit Principles

1. **Measure first, tune second.** Capture quantitative baselines before editing
   a single config file. Every recommendation should tie to an observed metric
   (boot seconds, I/O busy %, latency ms, `iowait` %, blocked `D`-state tasks,
   temps, RAM/disk footprint, or driver/unit errors).
2. **Fix the dominant bottleneck first.** A 50 ms sysctl tweak is noise if the
   storage queue is 70% saturated or a single service stalls `graphical.target`
   for 30 seconds. Rank findings by real-world impact.
3. **Match tuning to the actual hardware topology.**
   - **Slow flash / USB / SD / SATA HDD:** Minimize write amplification (`noatime`,
     batched `commit`, `/tmp` on `tmpfs`, RAM-only or capped `journald`, no
     duplicate `rsyslog`, small byte-capped dirty-writeback thresholds, browser
     RAM cache, no disk swap).
   - **Fast internal NVMe SSD:** Focus less on avoiding tiny writes and more on
     TRIM (`fstrim.timer`), I/O scheduler (`none`), PCIe ASPM / NVMe power
     states, initramfs/kernel boot latency, GPU/compositor smoothness, and
     CPU/thermal throttling.
   - **Low RAM (≤ 16 GiB) vs. High RAM (≥ 32 GiB):** High RAM + default
     percentage `vm.dirty_ratio` (20%) creates a multi-gigabyte write-stall trap
     on slower drives; low RAM benefits disproportionately from ZRAM (`zstd`)
     and trimming desktop/service footprint.
4. **Inspect the full boot & driver chain, not just defaults.** Hidden
   overrides (GRUB Customizer proxy scripts, `/etc/default/grub.d/*`, stale
   DKMS modules, pending kernel reboots, OEM ACPI fan curves) frequently cause
   silent regressions.
5. **Protect bootability & reversibility.** Back up every touched `/etc/*` file
   before editing, keep a verified fallback kernel, verify `fstab` and
   `grub.cfg` syntax, and never live-remount `/tmp` over active desktop sockets.
6. **Verify after reboot, apples-to-apples.** An audit is not finished until a
   clean reboot confirms every setting persisted and compares pre- vs.
   post-audit numbers honestly (noting any workload differences).

---

## 2. Standard Diagnostic Command Suite

Run these read-only checks to populate the audit snapshot.

### A. Hardware, OS, CPU & Memory
```bash
uname -a
cat /etc/os-release
lscpu | grep -E 'Model name|CPU\(s\):|Core\(s\)|Thread|MHz'
free -h
swapon --show
zramctl 2>/dev/null || true
lspci -nnk | grep -A3 -E 'VGA|3D|NVMe|SATA|Network|Ethernet|RAID'
```

### B. Boot Pipeline & Services
```bash
systemd-analyze
systemd-analyze blame | head -n 25
systemd-analyze critical-chain --no-pager
systemctl --failed --no-pager
systemctl list-unit-files --state=enabled --no-pager
journalctl -p err -b --no-pager -n 30
```

### C. Storage Topology, Mounts & I/O Saturation
```bash
cat /proc/uptime
lsblk -o NAME,SIZE,FSTYPE,LABEL,MOUNTPOINTS,MODEL,TRAN,ROTA,SCHED,DISC-GRAN
findmnt -n -o SOURCE,TARGET,FSTYPE,OPTIONS / /boot/efi /tmp 2>/dev/null
df -hT / /boot/efi /tmp 2>/dev/null
cat /etc/fstab
for d in /sys/block/sd* /sys/block/nvme*; do
  [ -e "$d" ] || continue
  printf "%s: rota=%s ra_kb=%s sched=%s nr_req=%s disc=%s\n" \
    "$(basename "$d")" \
    "$(cat "$d/queue/rotational" 2>/dev/null)" \
    "$(cat "$d/queue/read_ahead_kb" 2>/dev/null)" \
    "$(cat "$d/queue/scheduler" 2>/dev/null)" \
    "$(cat "$d/queue/nr_requests" 2>/dev/null)" \
    "$(cat "$d/queue/discard_granularity" 2>/dev/null)"
done
grep -E ' (sd[a-z]|nvme[0-9]n[0-9]|zram0) ' /proc/diskstats
vmstat 1 4
head -n 2 /proc/stat
grep -E '^(nr_dirty|nr_writeback|nr_dirtied|nr_written|nr_throttled_written) ' /proc/vmstat
ps -eo pid,user,stat,wchan:24,comm | awk '$3 ~ /D/' | head -n 20
```

**Derived metric formulas:**
- **Disk busy %** = `(diskstats field 10 [io_ticks_ms]) / (uptime_seconds * 1000) * 100`
- **Avg read latency (ms)** = `(field 4 [read_ms]) / (field 1 [reads_completed])`
- **Avg write latency (ms)** = `(field 8 [write_ms]) / (field 5 [writes_completed])`
- **Cumulative CPU `iowait` %** = `iowait_jiffies / sum(all_cpu_jiffies) * 100` from `/proc/stat`
- **Effective dirty writeback ceiling** = `dirty_bytes` (if non-zero) else `RAM * dirty_ratio / 100`

### D. Kernel, Bootloader, Initramfs & Packages
```bash
cat /proc/cmdline
ls -lh /boot
cat /boot/grub/grubenv 2>/dev/null
grep -v '^#' /etc/default/grub 2>/dev/null | grep -v '^$'
ls -la /etc/grub.d/ /etc/default/grub.d/ 2>/dev/null
grep -E '^(COMPRESS|MODULES)=' /etc/initramfs-tools/initramfs.conf 2>/dev/null
dpkg -l 'linux-image-*' 'nvidia-*' 2>/dev/null | grep -E '^ii|^rc'
dkms status 2>/dev/null
du -sh /var/log/journal /var/log /tmp /var/cache/apt /home/*/.cache/* 2>/dev/null | sort -hr | head -n 20
```

### E. GPU, Power, Thermals & Network
```bash
nvidia-smi 2>&1 || true
cat /proc/driver/nvidia/version 2>/dev/null || true
grep -E 'TemporaryFilePath|PreserveVideoMemory|DynamicPowerManagement' /proc/driver/nvidia/params 2>/dev/null || true
powerprofilesctl list 2>&1 || true
cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_driver /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor /sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference 2>/dev/null
for z in /sys/class/thermal/thermal_zone*; do printf "%s: %s\n" "$(cat "$z/type" 2>/dev/null)" "$(cat "$z/temp" 2>/dev/null)"; done
sysctl vm.dirty_background_bytes vm.dirty_bytes vm.dirty_ratio vm.dirty_background_ratio vm.vfs_cache_pressure vm.swappiness vm.page-cluster fs.inotify.max_user_watches fs.inotify.max_user_instances net.core.default_qdisc net.ipv4.tcp_congestion_control 2>&1
iwconfig 2>/dev/null | grep -iE 'ESSID|Bit Rate|Power Management' || iw dev 2>/dev/null
grep -rn '' /etc/NetworkManager/conf.d/ 2>/dev/null
```

### F. Logging & Desktop Autostart
```bash
journalctl --disk-usage
systemctl is-active rsyslog systemd-journald 2>&1 || true
ls /etc/xdg/autostart/ 2>/dev/null
ls -la ~/.config/autostart/ 2>/dev/null
```

---

## 3. Common Speed-Trap Checklist (Adapt Per Machine)

| Domain | Speed Trap to Check | When It Matters Most | Typical Fix |
| :--- | :--- | :--- | :--- |
| **Storage / FS** | Flash/SSD flagged `rotational=1`, wrong scheduler, or huge `read_ahead_kb` | USB flash, external SSDs, misdetected drives | udev rule: `rotational=0`, `scheduler=none`, `read_ahead_kb=128` |
| **Storage / FS** | Missing `noatime` / short ext4 `commit=5` | Flash, USB, write-heavy workstations | Add `noatime` (and `commit=60` on USB/non-critical desktop) |
| **Storage / FS** | `/tmp` on slow root disk | USB / HDD / SSD with ≥ 16 GiB RAM | Mount `tmpfs` on `/tmp` in `/etc/fstab` (activates on reboot) |
| **VM / Dirty Pages** | Default `dirty_ratio=20` on ≥ 16–32 GiB RAM + slow drive | USB, SD, HDD, DRAM-less SSD | Cap `vm.dirty_background_bytes=16M`, `vm.dirty_bytes=64M` |
| **Swap / OOM** | Zero swap (`Swap: 0B`) or disk swap thrashing | All desktops/laptops | Enable `systemd-zram-generator` (`zstd`, `swappiness=100`, `page-cluster=0`) |
| **Logging** | Persistent `journald` + `rsyslog` writing every log twice | Flash/USB, noisy desktops | Disable `rsyslog`; cap `journald` (or `Storage=volatile` on USB) |
| **Boot / GRUB** | GRUB Customizer / static entry pinning an old kernel | Dual-boot / customized GRUB hosts | Point custom entry to `/boot/vmlinuz` + `/boot/initrd.img` or revert proxy |
| **Boot / Services** | `NetworkManager-wait-online`, live-ISO leftovers (`casper*`, `ubiquity`), unused `ModemManager`/`lvm2`/`cups`/`e2scrub` | Any Ubuntu/Mint/Debian desktop | Disable unused units; verify `systemd-analyze critical-chain` |
| **Initramfs / Kernels** | 5–10+ stale kernels + 150–200 MB `MODULES=most` initrd | Slow boot media, small `/boot` | Purge stale kernels (keep target + 1 fallback); consider `MODULES=dep` on fixed hardware |
| **GPU** | Kernel/userspace NVIDIA version mismatch; VRAM suspend dump targeting slow `/var` | Dual-GPU laptops, post-upgrade hosts | Reboot into matching DKMS kernel; set `NVreg_TemporaryFilePath=/tmp` (when `/tmp` is `tmpfs`) |
| **Power / Acoustics** | OEM ACPI `performance` profile forcing 100% fan curve | Gaming laptops (Alienware, etc.) | Keep `balanced` unless sustained heavy load justifies fan noise |
| **Network** | `wifi.powersave = 3` (enabled) on Intel `iwlwifi`; default `cubic` TCP | Wi-Fi laptops | Set `wifi.powersave = 2`; enable `tcp_bbr` + `fq` |
| **Dev / Browser** | Low `fs.inotify.max_user_instances=128`; browser disk cache hammering flash | IDEs, Node/watchers, USB root | Raise inotify (`524288`/`1024`); move browser cache to RAM on high-RAM/slow-disk hosts |

---

## 4. Reusable Audit Report Template (Copy for Each New Machine)

```markdown
## Machine: `<hostname>` — `<Hardware / Model>`
* **Date:** YYYY-MM-DD
* **OS / Kernel:** `<distro>` / `<before kernel>` → `<after kernel>`
* **CPU / RAM / GPU:** `<cpu>` / `<ram>` / `<gpu>`
* **Storage Layout:** `<root disk & bus>`, `<secondary disks>`
* **Primary Workload / Constraints:** `<e.g., dual-boot laptop, dev workstation, server, USB-portable>`

### Ranked Bottlenecks Found
1. **Critical — ...**
2. **High — ...**
3. **Medium — ...**

### Changes Applied
* **User-level:** ...
* **Root-level (backup dir `/etc/opt-backups-...`):** ...
* **Explicitly skipped (and why):** ...

### Before vs. After Metrics
| Metric | Before | After | Delta | Notes |
| :--- | :--- | :--- | :--- | :--- |
| Total boot time | | | | |
| Userspace / `graphical.target` | | | | |
| Failed systemd units | | | | |
| Root disk busy % / avg read latency | | | | |
| Cumulative / live `iowait` % | | | | |
| Disk used on `/` | | | | |
| Swap / ZRAM | | | | |
| GPU / Driver state | | | | |
| Wi-Fi powersave / TCP CC | | | | |
| Idle CPU / GPU temps & acoustics | | | | |

### New Lessons / Principles Learned (For Future Audits)
* ...
```

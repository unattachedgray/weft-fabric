# System Audit Baselines & Cross-Machine Comparison

Audited machines are compared side by side, so each new audit can benchmark
against real prior systems and reuse the lessons learned.

**The records are not in this repo.** This repository is public and carries no
machine facts. The comparison matrix and every case study live in the private
vault note `system-audit-baselines`:

```bash
wrecall "system-audit-baselines"                       # read the matrix and case studies
wnote system-audit-baselines --section 기록 --append "…"   # add a dated line
```

On a machine with no vault route, keep the record in
`~/.config/agents/system-audit-baselines.md` and say so in the report.

## What a record holds

One matrix row per machine, then a case study written from section 4 of
[audit-template.md](./audit-template.md).

| Machine | Hardware Profile | Root Storage | OS / Kernel | Boot Total (Before → After) | Desktop Ready (Before → After) | Root Busy % (Before → After) | Avg Read Latency | `iowait` % (Before → After) | Disk Freed | Key Bottleneck |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |

State any workload difference between the two measurements (an earlier package
upgrade, an open browser) beside the numbers it inflates.

## Lessons carried forward

1. **Always check `/etc/grub.d/` for proxy or customizer scripts.** `update-grub`
   plus `grub-set-default 0` silently keeps booting an old kernel when GRUB
   Customizer replaced entry 0 with a static snapshot.
2. **Always keep the running kernel as the fallback during cleanup.** On the
   first audited laptop this prevented an unbootable system before the pinned
   GRUB entry was found.
3. **Never assume the `performance` power profile is free on laptops.** OEM ACPI
   profiles can force maximum fans whatever the CPU temperature is.
4. **Check `RAM size × dirty_ratio` against root storage bandwidth.** Defaults
   tuned for fast SSDs become multi-second freeze traps on USB, SD or HDD media
   with 32 GiB of RAM or more.
5. **Keep privileged changes in reviewed, syntax-checked scripts with backups,**
   run them in a real terminal, and verify every metric after the reboot.

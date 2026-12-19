---
name: fabric-prune
description: Trim, prune and speed up the agent setup itself - always-loaded instructions, machine notes, skills, stale vault facts, token and time waste. Use when asked to prune, trim, slim, clean up or audit skills or agent config, to make agents cheaper or faster, to find or bring back a retired skill, or when a task says the always-loaded text grew.
---
# Fabric prune

Everything loaded into every session is paid for in every session, on every machine, and nothing
ever asks to be removed. This pass measures that cost, cuts what does not earn it, and records
what each cut really saved.

## The pass

1. **Measure.** `wprune measure` (bytes per CLI, against the leanest recent row) and
   `wprune skills --fleet` (the last 30 days) (sessions that really opened each skill).
2. **Cut the largest thing first.** The table below says where to look and who decides.
3. **Measure again**, and put before and after in the commit message or the machine note.
4. **Feed the skill.** Add or correct a row in [references/efficiency.md](references/efficiency.md)
   when the pass showed something new. Evidence rules are at the top of that file.

`wprune measure --if-due 7` runs from the hourly timer where the guardian is installed, and files
one low-priority task when the text grows by more than 10%. That task is the usual reason to be here.

## The weekly review and its reminder

`wprune auto on` makes a machine run the pass by itself in the background (`wprune auto status` tells). A strong model
proposes exact edits, the other CLIs review them, and nothing is edited. If at least 1,000 tokens per session can go, the
owner sees one line a day at session start.

- **p1 (yes):** run `wprune apply ID` with the id from the reminder, then do what it prints. It makes backups, skips text that changed since the review, and
  reports predicted and real savings. `wprune undo` puts everything back.
- **p0 (no):** run `wprune dismiss`. No reminder for 30 days.
- `wprune plan` shows the edits and what was left for the owner. `wprune analyze --force` runs a review now.

It costs a model run only when enough text changed since the last review, or after 30 days. Any change to a protective
sentence is refused by the script and listed for the owner.

## Where to cut

| What | How to cut | Who decides |
|---|---|---|
| `~/.config/agents/MACHINE.md` | Keep what changes the next action on this machine. Move history, incident detail and per-host stories to `~/.config/agents/machine/<topic>.md`, leaving one line that says when to read it | You, after a backup copy |
| `~/.claude/CLAUDE.md` | Commands a session cannot guess, one line each. Names live in `~/.config/agents/names.md`; only the list of names loads, and `wname --pin` keeps a path loaded. `wname --check` finds dead paths | You, after a backup copy |
| `principles/AGENTS.md` | The instruction test below, rule by rule | You may cut what fails it (owner, 2026-12-19) and report each cut. A new or changed rule is the owner's |
| Skills | [references/skill-audit.md](references/skill-audit.md): no use in 30 days means park or archive it. Check that it was reachable, then its callers | You (owner rule, 2026-12-19). Report what you retired |
| Hooks, plugins, MCP servers | The same rule: not used, not loaded. Note how to turn it back on | You, except guards and anything that protects data or access |
| Skill descriptions | They load even when the skill never runs. State the trigger in its first sentence; drop feature lists | You, if the triggers survive |
| Vault notes that are no longer true | `wnote <slug> --supersedes "the old claim, in its own words" "what is true now"`. Recall then shows the old claim as withdrawn instead of finding it alone | You, with evidence |
| Memory files | Delete the wrong ones, merge duplicates, keep one index line each | You |

## The instruction test

Owner rule, 2026-12-19: retire instructions for anything a frontier model already does well unprompted, and load the
rest only when it is needed. For each line that loads into every session, take the first answer that fits:

1. **Would a strong model do this anyway?** Good engineering habits, careful reading, honest reporting. Cut it.
2. **Can a script or hook enforce it?** Move it there, and keep the sentence only for CLIs without the hook.
3. **Does it matter only during one kind of work?** Move it to the skill, topic note or project file for that work. Leave
   a pointer that names the trigger ("before changing a firewall rule, read ...").
4. **Is it a lookup table?** Put it in a file with a command that searches it. Keep the names loaded if an agent would
   otherwise guess instead of looking.
5. **Is it still true?** Check paths, services and versions against the running machine, and correct or drop it.
6. **What stays:** owner preference, authority and permissions, facts that prevent damage, and wiring no model can guess.

The owner's wording of a preference is evidence: shorten around it, do not soften it. Weaker models need more text, so
`AGENTS.local-model.md` is judged separately. After a pass, ask a fresh session of each CLI a few questions whose answers
you moved, and see whether it finds them. A pointer nobody follows is a deletion.

**Shortening is where meaning leaks.** After a pass, have another model compare the old and new text for lost exceptions,
changed scope, contradictions and triggers that do not match. On 2026-12-19 that found real losses in a rewrite that looked
clean: "except guards" was gone, a rule for scripts had become a rule for terminals, and a rule needed in routine work had
moved to a skill that opens only for debugging. Keep each line's conditions, exceptions and subject.

## Rules that keep a cut safe

- **Moved is not deleted.** A fact that prevents damage (a held-offline CPU core, "never touch
  sshd there", a required wrapper) stays in the always-loaded file. If unsure, it stays.
- **Each pointer names its trigger.** "Read before changing a firewall rule" works. "See also" does not
  get read.
- **Saving beats readiness** (owner rule, 2026-12-19). An unused skill, hook or plugin is stored, not kept loaded
  in case it is needed. It is stored, never destroyed, so a wrong call costs one rename.
- **Use is the only test.** Not the licence, the size or the origin. One real use in the last 30 days keeps it.
- **Zero use still has to mean something.** It says nothing for a skill younger than 30 days, for one that was
  never linked, or for a machine that did not answer. A skill that another skill, a hook or an output style
  points at is in use through that caller.
- **A shared file has readers you are not.** Codex and agy read the same files and lack some
  Claude built-ins. Check every CLI before calling something redundant.
- **Check callers by path** before moving or renaming: `~/dev/weft`, `~/dev/pete`, the timers.
- **One cut per commit**, with the reason, so that it can be put back alone.

## Finding and bringing back what was stored

`wprune stored [word]` prints each stored skill with what it does and its path. The same list is the vault note
`stored-skills`, which every machine can reach with `wrecall`. Look there before writing a skill from scratch.

- **Need it once:** read its `PARKED.md` or `SKILL.md` and work from that. Nothing has to be reinstalled.
- **Need it regularly:** rename `PARKED.md` back, or copy the folder from the archive to its place.
- **Not worth it:** when the stored text is a general tutorial, or old enough to mislead, do the task directly and
  write a short new skill only if the task comes back.

After storing or restoring anything, run `wprune stored --bank` on the owner host, so that the list stays true.
For a retired hook or plugin, put a folder with a `SKILL.md` in the archive that says what it did and how to wire it.

## Keys and signatures

Two standing checks belong to this pass because they also rot quietly:

- No credential may sit where an agent can read it without `wsecret`. `scripts/commit-checks secrets`
  covers commits; for machine files, compare against `~/.config/agents/machine/credentials.md`.
- Every machine takes `main` within the hour, and commits are unsigned. Signing them needs a key and
  the owner's decision. Until then the guardian protects against broken commits, not hostile ones.

## Related

`flywheel-audit` decides what comes in; this decides what goes out. A skill that sets a rule also
needs a pressure test: [references/pressure-testing.md](references/pressure-testing.md).

# Skill audit

A skills repo silts up. Every skill added is permanent by default, nothing
prompts you to remove one, and the cost of a bad skill is invisible — it is
paid as attention in every session, not as an error.

This is the periodic pass that keeps the set honest. Run it every month or two,
or whenever the repo has grown by a dozen skills.

## Order of evidence

Four rules, each of which was learned by getting it wrong on 2026-08-08. Apply
them in this order; a later rule never overrides an earlier one.

1. **Establish the reachable window before reading usage.** An invocation count
   is meaningless for a skill nothing could invoke. Check when the marketplace
   was registered and what was symlinked, then only count usage inside that
   window.
2. **Bundled files before line count.** A 400-line SKILL.md shipping working
   scripts is a tool; a 400-line one shipping nothing is a tutorial. Length
   alone flagged two skills carrying 17–25 KB of real Python.
3. **"Redundant with a built-in" needs two checks, not one** — that it is
   redundant on *every* CLI (see §2), and that the on-machine infrastructure
   actually matches what the skill describes. One skill survived a prune on
   cross-CLI grounds and was then retired for the better reason that it
   documented a Chrome bridge on a port with nothing listening, on a machine
   with no Chrome installed.
4. **Linking is not free.** Cursor reads the union of all three skill
   directories, so a skill linked into two of them is paid for twice, and an
   alias under a second name was a double tax until the names were canonicalised.

## The standard a skill has to meet

A skill earns its place only if it carries knowledge **the model does not
already have**. That is the whole test, and it is stricter than it sounds,
because the models get better every few months and skills do not.

Three things qualify:

1. **This machine.** Paths, ports, service names, which binary is the right
   one, what breaks and why. `firefox-control` and `sudo-run` are the model —
   short instructions wrapped around a real script.
2. **Volatile facts the model will get wrong from memory.** Prices, model IDs,
   API shapes. `llm-api-pricing` is the exemplar: it ships a data file and
   explicitly refuses to answer from training data.
3. **A procedure with real judgment in it** that a competent model would
   otherwise improvise inconsistently — a checklist, a gate, a house style.

Everything else is filler, however well written.

## Pressure-test the rules

A skill that sets a rule an agent could skip has to show that it changes behaviour.
Before keeping one, read its rows in `~/.local/state/skill-audit/pressure.jsonl`. No row
means unmeasured, and a last verdict of `NO-DELTA` makes it a retirement candidate.
Measure with `scripts/pressure-test <skill-dir>`; `references/pressure-testing.md` has the
scenario format and what each verdict means. New rule-setting skills need a `pressure/`
scenario that fails without the skill before the skill is written.

## Retire on sight

- **Teaches a language, framework or tool the model knows.** "JavaScript has 7
  primitive types", install commands, KISS/DRY/YAGNI. Length is the tell: a
  400–850 line SKILL.md with no bundled files is a tutorial, not a tool.
- **Shadows a built-in *on every CLI that uses this repo*.** This is the trap.
  This library is shared by Claude Code, Codex, Gemini/Antigravity and Cursor,
  and they do not have the same features. `security-review` and `code-quality`
  duplicate Claude Code commands — but for Codex and Gemini they are the ONLY
  implementation, so deleting them is a loss. A skill is only redundant if it
  is redundant everywhere. When it is conditional, keep it and mark it:

  ```yaml
  clis: codex, gemini, cursor
  clis-why: Claude Code ships its own /security-review; this covers the rest.
  ```

  (This rule exists because the 2026-08-08 audit deleted three skills on
  Claude-only reasoning and had to restore them.)
- **Superseded by a sibling.** Look for `-v1` suffixes and near-identical
  section headings across skills in one plugin.
- **Never invoked.** See "Which skills are actually used" below.
- **Broken.** References `scripts/` or `references/` paths that do not exist,
  or WebFetches a URL that has moved. Either fix it or drop it.

## Run the pass

```bash
cd ~/dev/weft-fabric

# 1. Inventory: size and whether the skill bundles anything.
for p in plugins/*/; do for s in "$p"skills/*/; do
  printf "%-16s %-34s %5s lines  %s extra\n" "$(basename $p)" "$(basename $s)" \
    "$(wc -l < "$s/SKILL.md" 2>/dev/null)" \
    "$(find "$s" -mindepth 1 -maxdepth 1 ! -name SKILL.md | wc -l)"
done; done | sort -k3 -rn

# 2. Broken internal references.
grep -rlE '\((scripts|references|templates)/' plugins/*/skills/*/SKILL.md |
  while read f; do d=$(dirname "$f");
    grep -oE '\((scripts|references|templates)/[^)]+\)' "$f" | tr -d '()' |
      while read r; do [ -e "$d/$r" ] || echo "MISSING  $f -> $r"; done
  done

# 3. Frontmatter conformance (widened glob — catches nested + principles).
python3 validate-skills.py

# 4. Shadowing: compare skill names against the current built-ins.
ls plugins/*/skills/ | sort -u

# 5. clis: tags that are not backed by an actual symlink. A skill tagged
#    "codex, gemini" but linked nowhere is a silent lie — it reads as covered.
for f in $(grep -rl '^clis:' plugins/*/skills/*/SKILL.md); do
  n=$(basename $(dirname $f)); tags=$(grep '^clis:' $f | cut -d: -f2-)
  for cli in claude codex gemini; do
    case "$tags" in *"$cli"*)
      case $cli in
        claude) d=~/.claude/skills ;; codex) d=~/.codex/skills ;;
        gemini) d=~/.gemini/config/skills ;;
      esac
      [ -e "$d/$n" ] || echo "UNLINKED  $n tagged $cli but missing from $d" ;;
    esac
  done
done
```

### Which skills are actually used

```bash
wprune skills --days 90 --fleet
```

It counts sessions whose tool calls really opened a skill, in Claude, Codex and agy, on every machine
that answers. How to read the verdicts:

- `candidate`: reachable, old enough, no use found. A lead, not a decision.
- `too new`: younger than 30 days.
- `not ours`: installed by another tool or by hand. The same rule applies, with the archive as the store.
- `off` in the Claude column: `skillOverrides` switches it off there, so its zero says nothing.
  Measured 2026-10-30: 31 of 45 linked skills were off, and every one of them scored zero.
- A machine listed as `no answer` is unknown, not zero.

Scripts that run a skill's tool directly do not show up, so a skill can matter with no session use.

**Check callers before merging or moving.** Grep `~/dev/weft` for the skill's path. Weft's PDF editor hard-codes `~/.claude/skills/pdf-ops/scripts/pdf_ops.ts` in its permission rules, so that skill cannot move.

**Zero invocations only means something if the skill was reachable.** Until the
marketplace was registered on 2026-08-08 at 16:09, all but ~6 symlinked skills
were installable by nobody — so their invocation count was structurally zero and
carries no information about their worth. Before citing usage as evidence,
confirm the skill has actually been *reachable* for the window you are measuring:

```bash
stat -c '%y  marketplace registered' ~/.claude/plugins/known_marketplaces.json
ls -l ~/.claude/skills ~/.codex/skills ~/.gemini/config/skills   # what was linked
```

Transcripts also only cover retained sessions. So: absence is weak evidence over
a short window, strong evidence over months, and NO evidence at all for a skill
nothing could invoke.

A rare-but-critical skill (a restore procedure, an incident playbook) is stored like any other, but leave
one line that names it where someone in that emergency will look: FLEET.md or the machine note.

## Retiring

Owner rule, 2026-12-19: anything unused is taken out of the loaded set and stored for later. Two ways:

**Park it in place** when it may live in this public repo. References into its folder keep working, and every
machine still has it:

```bash
git mv plugins/<plugin>/skills/<name>/SKILL.md plugins/<plugin>/skills/<name>/PARKED.md   # back: the reverse
grep -rnw "<name>" plugins principles --include=*.md    # point live skills at PARKED.md
python3 validate-skills.py && bash scripts/regen-catalog.sh
```

`wprune skills` lists what is parked. Parked files are not maintained and not audited again.

**Move it to the archive** when it was installed by hand or may not be published: `~/.config/agents/skill-archive/`
on the owner host. No CLI loads it and the daily encrypted backup covers it. Compare every file before removing the
original, and add a row to the README there. This repo is public, so check the `license:` line of anything
vendored: a skill marked Proprietary does not belong here at all.

Say in the commit why each one went.

## Updating instead of retiring

Prefer an update when the skill's *subject* still matters but its content has
rotted:

- Strip everything the model now knows and keep only the local/volatile part.
  Most 600-line skills have 40 good lines in them.
- Move procedure into a script the skill calls. A script cannot rot silently
  the way prose does — it fails.
- If it names model IDs, prices, or API shapes, make it load a data file and
  say plainly that it must not answer from memory.

## Afterwards

- `bash scripts/deploy-principles.sh` if anything under `principles/` moved.
- Skills reach CLIs by symlink, so repo edits are live here. Other machines need
  a push; hook-bearing plugins come from the marketplace, pinned to a commit.
- Record what went and why in the commit. The next audit should not have to
  re-derive the reasoning.

## Every CLI links the same files

There must be exactly one copy of any skill — the repo's — and every CLI
reaches it by symlink. Copies drift silently and are unbacked:

```bash
# any CLI holding a COPY instead of a link
for d in ~/.claude/skills ~/.codex/skills ~/.gemini/config/skills; do
  for f in "$d"/*/; do [ -L "${f%/}" ] || echo "COPY  $f"; done
done

# a copy that duplicates a repo skill under a different name
md5sum ~/.codex/skills/*/SKILL.md plugins/*/skills/*/SKILL.md |
  sort | uniq -w32 -d
```

On 2026-08-08 Codex held 11 copies: 8 were byte-identical duplicates of repo
skills under renamed directories (`taste-skill` = `design-taste-frontend`), and
3 existed nowhere else at all. Duplicates became symlinks; the unique ones were
absorbed into the repo. If a copy has genuinely drifted, decide which side is
right before relinking — do not assume the repo is newer.

## Related

`flywheel-audit` is the mirror of this skill: it decides whether something new
should be **adopted**. Together they are the intake and the pruning. Adding
without pruning is how the repo got to 95 skills with 6 reachable.

# Making agents cheaper and faster

Each row needs a measured effect or a named source. **Measured** means a number from this fleet.
**Expected** means reasoned and not yet measured: try it, then replace the word with a number or
delete the row. A tip that failed moves to the last table, so that nobody tries it twice.

## Tokens

| Tip | Evidence |
|---|---|
| Keep machine history out of always-loaded files; leave a pointer with a trigger | Measured 2026-12-19, see "Passes" |
| Switching a skill off in Claude's `skillOverrides` saves tokens in Claude only. Codex and agy still load its description; use a `clis:` line to keep a skill out of them | Measured 2026-12-19: 9.9 KB of descriptions in Claude with 20+ skills off, 18 KB in Codex and agy with the same library |
| Look for skills left over from before the fabric: `wprune measure` per machine, and the "unmanaged skill(s)" note of `agentsync` | Measured 2026-12-19: 60 old copies on the MacBook add about 14 KB of descriptions to each Claude session there |
| Batch three or more read-only lookups outside the context (`wptc`, or one `python3` script over JSON output) and print only the answer | Expected; the `programmatic-tool-calling` skill has the method |
| `wrecall --brief` first, the full `wrecall` only if it shows something | Measured: about 25 ms and no model, against 8 to 16 s |
| Print a filtered slice (`--json` through a filter, `sed -n`, `grep -c`), never a whole log | Expected |
| Give routine classification, extraction and summaries to the economy lane of apicascade | Policy: weft `docs/ai-routing-policy.md` |
| Do not edit an always-loaded file in the middle of long work; group the edits. New sessions then share one cached prefix | Expected: prompt caches match from the start of the text |

## Time

| Tip | Evidence |
|---|---|
| Filter session logs with `LC_ALL=C grep -F` before any regex | Measured: a Python regex over the raw logs ran 55 min without finishing; `wprune skills` filters first and reads 11,000 sessions in 9 s |
| Run independent test files side by side: `scripts/test-all [word ...]` in the fabric, only the matching files while you work and all of them once before the push | Measured 2026-12-19: 77 s with four at a time, 366 s one by one, same result |
| Wait for work by its completion signal, not a timed poll | Each poll costs a full turn. Expected |
| Start the slow independent thing first (Reddit sweep, build, suite), then write | Measured: a five-query sweep takes 15 to 25 min |
| Send batch work to an idle machine with `wfarm`; freeze it with `hostlease quiet` during a timing measurement | FLEET.md, "Placement and load limits" |

## Reliability, which is also cost

| Tip | Evidence |
|---|---|
| A test must not read the live state of its host | Measured 2026-12-19: two `wfarm` tests failed on a healthy commit because game mode was on |
| Put a procedure that must not vary in a script; keep prose for judgment | A broken script fails visibly, stale prose does not |
| Bank a failed fix as a pair (`wnote --tried`, `--expected`, `--got`) | Recall prints it before the next attempt |
| Stop a background review before the other CLIs join when the proposal saves under 1,000 tokens (`wprune analyze`) | Measured 2026-12-19: the first real run stopped at 131 tokens after 1 min; agy alone needs about 3 min more |

## Tried and dropped

| Idea | Why |
|---|---|
| Counting skill use by searching transcripts for the name | A deleted skill scored 52 uses from prose alone (2026-08-08) |
| Counting every `SKILL.md` path in a log as a use | Skill listings and audits name them all; `wprune` counts tool calls and skips sessions that open more than 12 skills |

## Passes

| Date | Machine | Change | Before | After |
|---|---|---|---|---|
| 2026-12-19 | venge | `MACHINE.md`: host stories, fleet registry and hardware history moved to `machine/*.md`, hosts now one table | 18,554 B | 11,995 B (about 1,640 tokens less in every session of every CLI) |
| 2026-12-19 | macbook | 59 one-file skills from before the fabric moved to a backup folder | Claude 103 skills, 32,373 B | 44 skills, 17,863 B (about 3,630 tokens less per Claude session) |
| 2026-12-19 | fleet (read on venge) | 8 skills moved out of the repo, 8 parked in place, 2 hand-installed ones archived | descriptions in bytes: agy 17,832, claude 9,942, codex 18,209 | agy 9,946, claude 8,354, codex 10,323 |
| 2026-12-19 | venge and fleet | Instruction test on all always-loaded text: names to a searched file, machine stories to topic notes, shared rules cut to policy and wiring, then repaired after a three-CLI comparison | `CLAUDE.md` 18,503 B, `MACHINE.md` 11,995 B, `AGENTS.md` 9,962 B | 3,460 B, 5575 B, 6742 B |

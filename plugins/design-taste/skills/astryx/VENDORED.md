# Vendored skill: astryx

Source: `@astryxdesign/cli` (Meta Open Source, `github.com/meta/astryx`, MIT),
global install `0.7.17` (`npm i -g @astryxdesign/cli`). Derived from the
computer-level skill Astryx writes (`~/.agents/skills/astryx/SKILL.md`) on
2026-11-22.

Local changes:
- Narrowed the `description` so the skill triggers only on `@astryxdesign/*`
  projects, explicit owner requests, or new React 19+ web apps — upstream's
  broad "building or changing UI" trigger collides with `design-taste-frontend`
  and non-React projects (GTK trainers, `unattached.me`, etc.).
- Added pairing guidance with `design-taste-frontend`, `--dense` token-efficient
  lookup hints, `npx @astryxdesign/cli` fallback for machines without global
  install, and sandbox compatibility notes.

Not done on purpose:
- Astryx's own auto-linked skill (`~/.agents/skills/astryx` +
  `~/.claude/skills/astryx`) is disabled via `astryx init --user --remove-agents`
  so `wagent` remains the sole owner of skill symlinks across every CLI
  (Claude, Codex, AGY, `dsh`, Pi, Cursor).
- `astryx mcp` is not registered globally because all fabric CLIs have shell
  access and Astryx CLI commands run cleanly inside read-only/no-network
  sandboxes.

Upgrade: `npm i -g @astryxdesign/cli` (handled by `updateall`), review
`astryx docs global/computer-agent-guide` or `astryx build` for workflow
changes, update `SKILL.md` if needed, and run `python3 validate-skills.py`.

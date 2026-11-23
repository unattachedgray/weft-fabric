---
name: astryx
description: "Use Meta's Astryx React 19+ design system CLI (`astryx`) when a project depends on @astryxdesign/*, when the owner explicitly asks for Astryx, or when starting a new React 19+ web app/tool ('Operate' surface) that wants a component library. Never force Astryx onto existing non-Astryx projects; pair with design-taste-frontend for aesthetic direction."
---
# Astryx Design System

Use the `astryx` CLI (fallback: `npx @astryxdesign/cli` on machines without a global install) for Meta's React 19+ / StyleX design system. Inside a project that depends on `@astryxdesign/cli`, global `astryx` automatically delegates to the project's pinned version.

## Scope & pairing

- **Existing non-Astryx project:** keep its current UI stack unless the owner asks to add Astryx.
- **New React 19+ app/tool:** pair with `design-taste-frontend` — let taste decide brief, direction, palette, and typography, then use Astryx for accessible components, page frames, theming, and verification.
- **Project setup:** in an Astryx project, install `@astryxdesign/cli` at `@astryxdesign/core`'s exact version and run `astryx init` once; follow the project's own `AGENTS.md`/`CLAUDE.md` Astryx block over this general skill.

## Workflow (template-first, never guess props)

1. `astryx build "<what the page is for>"` — recommends the starting page template, alternates, block examples, and components.
2. `astryx template <name> <path>` — scaffold the page into the workspace; keep its frame, gap, and padding, and replace its content.
3. `astryx component <Name> --dense` — read exact imports, props, and accessibility contrast rules before using a component (pass multiple names at once; use `--detail full` for theming hooks, or `--json` for scripts).
4. `astryx search "<query>"` / `astryx docs <topic>` / `astryx theme list` — look up hooks, tokens, and themes (`neutral`, `butter`, `chocolate`, `gothic`, `matcha`, `stone`, `y2k`).
5. `astryx doctor --built .` — audit both setup and generated UI code before finishing.

## Conventions models miss from memory

- `Button`, `Badge`, `Token`, and tabs take text in `label` (`Text`, `Heading`, and `Link` take `children`).
- Booleans use `is*` / `has*` (`isOpen`, `isDisabled`, `isLoading`).
- Inputs take `value` and `onChange`.
- `<Theme theme={themes[defaultThemeSlug]}>` takes a theme object from the generated `astryx-themes` module, never a string like `"light"`.
- Avoid raw `<div>`/`<span>` layout wrappers and inline `style={{}}`; compose `VStack`/`HStack`/`Grid`/`Card`/`Layout` and tokens, or eject source with `astryx swizzle <Name>` when you truly need custom internals.

## Sandbox compatibility

Read-only lookups (`build`, `component`, `docs`, `search`, `doctor`) and workspace scaffolding (`template <name> ./path`) work offline with a read-only `$HOME` (tested under Codex's Landlock sandbox). Only package installs and `experimental theme editor show --png` require network/browser access.

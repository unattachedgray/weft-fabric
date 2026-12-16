---
name: programmatic-tool-calling
description: Use Programmatic Tool Calling (PTC) to batch, loop, join, and filter read-only MCP or JSON-CLI calls out-of-context via wptc, Antigravity run_workflow, or local scripts. Use whenever a task needs 3+ chained/parallel lookups or returns bulky (>2 KB) intermediate tool payloads.
---
# Programmatic Tool Calling (PTC)

PTC replaces multi-turn JSON tool-call ping-pong with a short script that runs tools in a sandboxed runtime, filters/joins intermediate payloads out of the LLM context window, and prints only the distilled answer.

## When to use PTC vs direct calls

| Use PTC | Use direct tool calls |
|---|---|
| ≥3 chained or parallel read-only lookups | 1–2 small, targeted lookups |
| Looping over lists (loops, notes, graph symbols, logs, emails) | Any state mutation or destructive action (`vault_write`, `loop_stop`, `git`, `click`/`type_text`, `wtoken`) |
| Intermediate MCP/CLI responses >2–4 KB that would bloat context | Interactive approvals or visual browser actions |
| Cross-server joins (e.g. `rk2` + `machine` + `codebase-memory` + `weft-vault`) | Quick single-file reads/edits |

## Routes by CLI

1. **All CLIs & all fleet machines — `wptc` (`wptc-mcp` MCP server or `wptc` CLI):**
   - MCP tools (all read-only): `ptc_discover(server?, query?, include_schema?)`, `ptc_run(code, timeout?, max_calls?, max_output_bytes?)`, `ptc_stats()`.
   - CLI equivalent: `wptc discover`, `wptc run -c '...'` (or `-f script.py`), `wptc stats`, `wptc doctor`.
   - Runs the script inside a `bwrap` sandbox (`--unshare-all`, `--clearenv`, empty `/home`, no network, no access to `~/.ssh`/`~/.claude`/`wsecret`) communicating only with the host-side `wptc` broker over a single Unix socket.
   - Pre-imported inside `code`: `ptc`, `call`, `call_many`, `servers`, `tools`, `json`, `re`, `math`, `collections`, `itertools`, `statistics`.
2. **Antigravity (`agy`) multi-agent / mixed fan-outs:** `run_workflow` for Python scripts orchestrating parallel subagents and tools.
3. **Pure-JSON CLIs when shell access is already in hand:** `python3` / `jq` directly over `rk2 <subcmd>`, `clim quota --json`, `wtask`, `wagent status`.

## `wptc` script pattern

```python
# Discover allowed read-only tools only when unsure of signatures:
# print(ptc.tools(server="rk2"))

# Fan out across MCP servers concurrently; filter/aggregate out of context:
loops, quota = ptc.call_many([
    ("rk2", "loop_list", {}),
    ("machine", "quota", {}),
])
statuses = ptc.call_many([
    ("rk2", "loop_status", {"name": l["name"]})
    for l in loops.get("loops", [])
])
print(json.dumps({
    "loops": [
        {
            "name": s.get("name"),
            "state": s.get("state"),
            "iter": s.get("current_iter"),
            "stagnant": s.get("stagnant_iters"),
        }
        for s in statuses
    ],
    "primary_lane": quota.get("primary"),
}, indent=2))
```

Attribute shorthand also works (`ptc.rk2.loop_list()`, `ptc.codebase_memory.search_graph(name_pattern="...")`, `ptc.weft_vault.vault_search(query="...")`).

## Safety & policy gates (fail-closed)

- **Read-only only inside `wptc`:** tools annotated `readOnlyHint: true` (and `destructiveHint != true`) or listed in the verified read-only catalog are allowed; everything else is denied with `PermissionError`. Never try to work around a denied write inside PTC—issue the write as a direct tool call so normal approval/guard hooks run.
- **Private vault isolation:** `weft-vault-me` is excluded unless running under `--source pi` (or explicit `--allow-private`). Never copy private vault content into external models or shared notes.
- **Per-machine overrides (optional):** `~/.config/agents/wptc-policy.json` (`{"allow": ["srv/tool"], "deny": ["srv/tool"]}`), `~/.config/agents/wptc-servers.json` (extra stdio MCP servers), or touch `~/.config/agents/ptc-mcp.disabled` to disable auto-wiring on one box.

## Flywheel graduation

`wptc` appends content-blind scalar metrics (`tool_calls`, `raw_bytes`, `output_bytes`, `reduction_ratio`, tool names — never code, args, or outputs) to `~/.local/state/weft-ptc/metrics.jsonl`. Check `wptc stats` periodically: when the same multi-tool pattern recurs often, graduate it into a permanent deterministic tool or CLI.

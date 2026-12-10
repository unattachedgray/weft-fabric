/**
 * DeepSeek Harness (dsh) Cordis plugin bridging weft-fabric's shared
 * scripts/guard-bash-check into DSH's `tools/pre-execute` and `tools/post-execute`
 * pipeline. Mounted via ~/.dsh/cordis.patch.yml.
 */
import { execFile } from "node:child_process";
import { existsSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

export const name = "fabric-guard-bash";
// No required Cordis services — activates immediately on any profile that mounts tools.

const HERE = dirname(fileURLToPath(import.meta.url));
export const DEFAULT_GUARD = resolve(HERE, "..", "..", "scripts", "guard-bash-check");

export function runGuardCheck(command, cwd, guardPath = DEFAULT_GUARD) {
  return new Promise((resolveResult) => {
    if (typeof command !== "string" || !command.trim() || !existsSync(guardPath)) {
      resolveResult({});
      return;
    }
    const child = execFile(
      guardPath,
      ["--format", "raw"],
      { timeout: 10_000, maxBuffer: 1 << 20 },
      (error, stdout) => {
        if (error || !stdout?.trim()) {
          resolveResult({});
          return;
        }
        try {
          const parsed = JSON.parse(stdout);
          resolveResult(parsed && typeof parsed === "object" ? parsed : {});
        } catch {
          resolveResult({});
        }
      },
    );
    child.stdin?.end(JSON.stringify({ command, cwd: cwd || process.cwd() }));
  });
}

function resolveCwd(exec) {
  const args = exec?.arguments && typeof exec.arguments === "object" ? exec.arguments : {};
  if (typeof args.cwd === "string" && args.cwd) return args.cwd;
  if (typeof args.workdir === "string" && args.workdir) return args.workdir;
  if (typeof exec?.agent?.cwd === "string" && exec.agent.cwd) return exec.agent.cwd;
  return process.cwd();
}

export function apply(ctx, config = {}) {
  const guardPath = typeof config?.guardPath === "string" && config.guardPath ? config.guardPath : DEFAULT_GUARD;
  const notes = new Map();

  ctx.on("tools/pre-execute", async (exec, next) => {
    if (exec?.name !== "bash") return next();
    const args = exec?.arguments && typeof exec.arguments === "object" ? exec.arguments : {};
    if (typeof args.command !== "string") return next();

    const result = await runGuardCheck(args.command, resolveCwd(exec), guardPath);
    if (result.decision === "deny") {
      return {
        kind: "deny",
        reason: result.reason || "Blocked by fabric-guard-bash",
        info: { name: "FabricBashGuardDeniedError", code: "FABRIC_BASH_GUARD_DENIED" },
      };
    }
    if (result.decision === "ask") {
      const reason = result.reason || "Requires explicit confirmation from the owner.";
      if (result.context && exec.callId) notes.set(exec.callId, result.context);
      return {
        kind: "ask",
        reason,
        displayReason: { en: reason },
      };
    }
    if (result.context && exec.callId) {
      notes.set(exec.callId, result.context);
    }
    return next();
  });

  ctx.on("tools/post-execute", async (exec, result, next) => {
    const note = exec?.callId ? notes.get(exec.callId) : undefined;
    if (exec?.callId) notes.delete(exec.callId);
    if (!note || result?.isError || !Array.isArray(result?.content)) return next();
    return {
      kind: "accept",
      content: [...result.content, { type: "text", text: `[guard-bash] ${note}` }],
    };
  });
}

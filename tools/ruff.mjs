// Run ruff from the project virtualenv (Windows: .venv/Scripts, Linux/macOS: .venv/bin). Used by lint-staged and npm scripts.
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { join } from "node:path";

const bin = process.platform === "win32" ? join(".venv", "Scripts", "ruff.exe") : join(".venv", "bin", "ruff");
if (!existsSync(bin)) {
  console.error(`ruff not found at ${bin}. Create the venv first: python -m venv .venv && pip install -r requirements-dev.txt`);
  process.exit(1);
}
const r = spawnSync(bin, process.argv.slice(2), { stdio: "inherit" });
process.exit(r.status ?? 1);

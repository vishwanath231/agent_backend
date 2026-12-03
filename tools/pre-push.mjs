// Whole-project checks before a push (run by .husky/pre-push). Stops at the first failure.
//   1. ruff   2. Alembic drift check (models vs migrations, needs MIGRATION_DATABASE_URL)
//   3. runtime skill check   4. pytest on PostgreSQL (TEST_DATABASE_URL; db name must end in _test)
// SKIP_PUSH_TESTS=1 skips only pytest; HUSKY=0 (or git push --no-verify) skips the hook.
import { spawnSync } from "node:child_process";
import { join } from "node:path";

const win = process.platform === "win32";
const py = join(process.cwd(), ".venv", win ? "Scripts" : "bin", win ? "python.exe" : "python");
const steps = [
  ["ruff", "node", ["tools/ruff.mjs", "check", "app", "tests", "scripts", "migrations"]],
  ["alembic check", py, ["-X", "utf8", "-m", "app.migrate", "check"]],
  ["runtime skills", py, ["-X", "utf8", "-m", "app.platform.skills", "check"]],
];
if (process.env.SKIP_PUSH_TESTS !== "1") {
  steps.push(["pytest (PostgreSQL)", py, ["-X", "utf8", "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider"]]);
} else {
  console.log("pre-push: SKIP_PUSH_TESTS=1 - tests not run");
}
for (const [name, cmd, args] of steps) {
  console.log(`\npre-push: ${name} ...`);
  const r = spawnSync(cmd, args, { stdio: "inherit" });
  if (r.status !== 0) {
    console.error(`\npre-push: ${name} failed - push stopped. Fix it, or push with HUSKY=0 if you must.`);
    process.exit(r.status ?? 1);
  }
}
console.log("\npre-push: all checks passed");

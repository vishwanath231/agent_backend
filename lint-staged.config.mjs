// Pre-commit checks on staged files only (run by .husky/pre-commit).
const q = (files) => files.map((f) => JSON.stringify(f)).join(" ");
export default {
  "**/*.py": (files) => `node tools/ruff.mjs check ${q(files)}`,
};

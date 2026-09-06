import { cp, mkdir, rm } from "node:fs/promises";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import path from "node:path";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const compiler =
  process.env.TSC_PATH ?? path.join(root, "node_modules", "typescript", "bin", "tsc");
const output = path.join(root, "dist");

await rm(output, { recursive: true, force: true });
await mkdir(output, { recursive: true });
const result = spawnSync(process.execPath, [compiler, "-p", path.join(root, "tsconfig.json")], {
  cwd: root,
  encoding: "utf8",
});
process.stdout.write(result.stdout || "");
process.stderr.write(result.stderr || "");
if (result.status !== 0) {
  process.exit(result.status ?? 1);
}
await cp(path.join(root, "static"), output, { recursive: true });

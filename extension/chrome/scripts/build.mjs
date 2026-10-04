import { cp, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { spawnSync } from "node:child_process";
import { fileURLToPath, pathToFileURL } from "node:url";
import path from "node:path";
import { build } from "esbuild";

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
const { CLIENT_VERSION } = await import(pathToFileURL(path.join(output, "protocol.js")).href);
const manifest = JSON.parse(await readFile(path.join(output, "manifest.json"), "utf8"));
const packageInfo = JSON.parse(await readFile(path.join(root, "package.json"), "utf8"));
if (manifest.version !== CLIENT_VERSION || packageInfo.version !== CLIENT_VERSION) {
  throw new Error("Chrome manifest/package versions must match protocol CLIENT_VERSION");
}
const bundledContentScript = await build({
  entryPoints: ["cookie-fresh-content-script"],
  outfile: "content_script.js",
  bundle: true,
  format: "iife",
  platform: "browser",
  target: "chrome116",
  write: false,
  plugins: [
    {
      name: "local-content-script-sources",
      setup(buildContext) {
        buildContext.onResolve({ filter: /^cookie-fresh-content-script$/ }, () => ({
          path: "content_script.ts",
          namespace: "cookie-fresh",
        }));
        buildContext.onResolve(
          { filter: /^\.\/olx_extractor\.js$/, namespace: "cookie-fresh" },
          () => ({ path: "olx_extractor.ts", namespace: "cookie-fresh" }),
        );
        buildContext.onLoad({ filter: /\.ts$/, namespace: "cookie-fresh" }, async (args) => ({
          contents: await readFile(path.join(root, "src", args.path), "utf8"),
          loader: "ts",
        }));
      },
    },
  ],
});
if (bundledContentScript.outputFiles.length !== 1) {
  throw new Error("Content-script bundling produced an unexpected output set");
}
await writeFile(
  path.join(output, "content_script.js"),
  bundledContentScript.outputFiles[0].contents,
);

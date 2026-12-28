// Bundles the page's TypeScript into src/interviewer/static/app.js, which is committed.
// The first line of the bundle has a hash of the sources: tests/test_server.py compares it, so
// that a change here without a new build fails the check, which itself needs no Node.
import { createHash } from "node:crypto";
import { readdirSync, readFileSync } from "node:fs";
import { build } from "esbuild";

const hash = createHash("sha256");
for (const file of readdirSync(".").filter((name) => name.endsWith(".ts")).sort()) {
  hash.update(readFileSync(file, "utf8").replaceAll("\r\n", "\n"));
}

await build({
  entryPoints: ["app.ts"],
  bundle: true,
  format: "esm",
  target: "es2022",
  outfile: "../src/interviewer/static/app.js",
  banner: { js: `// Built from web/*.ts by "npm run build": do not edit. Sources: ${hash.digest("hex")}` },
});

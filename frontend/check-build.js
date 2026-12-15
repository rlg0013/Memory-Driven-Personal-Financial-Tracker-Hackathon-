import { readFileSync, statSync } from "node:fs";
import { strict as assert } from "node:assert";

const html = readFileSync("dist/index.html", "utf8");
const entry = html.match(/<script[^>]*src="(\.\/assets\/[^"]+\.js)"/);
assert(entry, "Dashboard is missing its bundled JavaScript entry point");
assert(statSync(`dist/${entry[1]}`).size > 0, "Dashboard bundle is empty");

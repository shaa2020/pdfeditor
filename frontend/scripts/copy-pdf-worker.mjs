// Copy the PDF.js worker into /public so it is served from our own origin.
import { copyFileSync, existsSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const src = join(dirname(require.resolve("pdfjs-dist/package.json")), "build", "pdf.worker.min.mjs");
const dest = join(process.cwd(), "public", "pdf.worker.min.mjs");
if (!existsSync(dirname(dest))) mkdirSync(dirname(dest), { recursive: true });
copyFileSync(src, dest);

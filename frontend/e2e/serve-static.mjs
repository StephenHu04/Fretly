// Serves the static build (out/) the way a static host would: /job -> job.html.
// Only for the browser tests; standard library only.
import { createReadStream, existsSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { extname, join, normalize, resolve } from "node:path";

const root = resolve(process.argv[2] ?? "out");
const port = Number(process.argv[3] ?? 3100);
const TYPES = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript",
  ".css": "text/css",
  ".json": "application/json",
  ".txt": "text/plain; charset=utf-8",
  ".ico": "image/x-icon",
  ".svg": "image/svg+xml",
  ".woff2": "font/woff2",
};

function find(urlPath) {
  const path = normalize(decodeURIComponent(urlPath)).replace(/^([/\\])+/, "");
  const base = join(root, path);
  if (!base.startsWith(root)) return null; // outside out/
  for (const candidate of [base, `${base}.html`, join(base, "index.html")]) {
    if (existsSync(candidate) && statSync(candidate).isFile()) return candidate;
  }
  return null;
}

createServer((req, res) => {
  const file = find(new URL(req.url ?? "/", "http://x").pathname) ?? join(root, "404.html");
  const found = existsSync(file);
  res.writeHead(file.endsWith("404.html") ? 404 : 200, {
    "Content-Type": TYPES[extname(file)] ?? "application/octet-stream",
  });
  if (found) createReadStream(file).pipe(res);
  else res.end("Not found");
}).listen(port, "127.0.0.1", () => console.log(`serving ${root} on http://127.0.0.1:${port}`));

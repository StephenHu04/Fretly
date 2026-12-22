// alphaTab draws with the Bravura music font, loaded from the site itself.
// Copy it from the package into public/ before `next dev` and `next build`
// (public/alphatab/ is git-ignored).
import { copyFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const from = join(root, "node_modules/@coderline/alphatab/dist/font");
const to = join(root, "public/alphatab/font");
mkdirSync(to, { recursive: true });
for (const file of ["Bravura.woff2", "Bravura.woff", "Bravura-OFL.txt"]) copyFileSync(join(from, file), join(to, file));
console.log(`alphaTab font copied to ${to}`);

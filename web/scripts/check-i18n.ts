// Fails when a locale is missing keys (or has extra ones) compared with English.
import { readdirSync } from "node:fs";
import path from "node:path";

const dir = path.resolve(import.meta.dir, "../../shared/locales");
const flat = (o: Record<string, unknown>, p = ""): string[] =>
  Object.entries(o).flatMap(([k, v]) => (v && typeof v === "object" ? flat(v as Record<string, unknown>, `${p}${k}.`) : [`${p}${k}`]));

const base = new Set(flat(await Bun.file(path.join(dir, "en.json")).json()));
let bad = 0, checked = 0;
for (const f of readdirSync(dir).filter((f) => f.endsWith(".json") && f !== "en.json")) {
  const keys = new Set(flat(await Bun.file(path.join(dir, f)).json()));
  const missing = [...base].filter((k) => !keys.has(k)), extra = [...keys].filter((k) => !base.has(k));
  checked++;
  if (missing.length || extra.length) { bad++; console.error(`${f}: missing=${missing} extra=${extra}`); }
}
if (checked === 0) { console.error("no locales checked"); process.exit(1); }
console.log(`i18n parity: ${checked} locale(s) checked against en, ${bad} with problems`);
process.exit(bad ? 1 : 0);

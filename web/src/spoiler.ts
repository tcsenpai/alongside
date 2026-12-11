export type Segment = { text: string; spoiler: boolean };

/** Split `||hidden||` markup. An unclosed `||` stays literal text. */
export function parseSpoilers(input: string): Segment[] {
  const out: Segment[] = [];
  let rest = input;
  while (rest.length) {
    const open = rest.indexOf("||");
    const close = open === -1 ? -1 : rest.indexOf("||", open + 2);
    if (open === -1 || close === -1) { out.push({ text: rest, spoiler: false }); break; }
    if (open > 0) out.push({ text: rest.slice(0, open), spoiler: false });
    const inner = rest.slice(open + 2, close);
    if (inner) out.push({ text: inner, spoiler: true });
    rest = rest.slice(close + 2);
  }
  return out;
}

"""Builds the GitHub Pages site into _site/: copies site/ and renders docs/*.md to HTML. Run: uv run --with markdown scripts/build-site.py"""
import shutil
from pathlib import Path

import markdown

root = Path(__file__).resolve().parents[1]
out = root / "_site"
shutil.rmtree(out, ignore_errors=True)
shutil.copytree(root / "site", out)
(out / "docs").mkdir()
PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} - Alongside</title><link rel="icon" type="image/svg+xml" href="../favicon.svg"><style>
@font-face{{font-family:"Inter Variable";src:url(../fonts/inter-latin.woff2) format("woff2");font-weight:100 900;font-display:swap}}
body{{background:#0a0a0e;color:#d6d6e0;font:16px/1.7 "Inter Variable",system-ui,sans-serif;margin:0;-webkit-font-smoothing:antialiased}}
main{{max-width:720px;margin:0 auto;padding:24px}}a{{color:#f5a524}}h1,h2,h3{{color:#f0f0f6;letter-spacing:-.02em}}
code,pre{{background:#111117;border:1px solid #2a2a36;border-radius:8px}}code{{padding:1px 6px;font-size:.9em}}pre{{padding:14px;overflow:auto}}pre code{{border:0;padding:0}}
.top{{display:flex;align-items:center;gap:10px;font-weight:600;color:#f0f0f6;text-decoration:none;margin:8px 0 32px}}
</style></head><body><main>
<a class="top" href="../"><svg width="26" height="26" viewBox="0 0 32 32" aria-hidden="true"><rect x="7" y="6" width="7" height="20" rx="3.5" fill="#f5a524"/><rect x="18" y="10" width="7" height="16" rx="3.5" fill="#9d9cf6"/></svg>alongside</a>
{body}</main></body></html>"""
for md in sorted((root / "docs").glob("*.md")):
    text = md.read_text()
    title = text.splitlines()[0].lstrip("# ").strip()
    body = markdown.markdown(text, extensions=["fenced_code"])
    (out / "docs" / f"{md.stem}.html").write_text(PAGE.format(title=title, body=body))
print("built", sorted(p.name for p in out.rglob("*.html")))

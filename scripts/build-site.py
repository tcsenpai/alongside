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
<title>{title} - CommonCinema</title><style>body{{background:#09090b;color:#e4e4e7;font:16px/1.6 system-ui,sans-serif;margin:0}}
main{{max-width:760px;margin:0 auto;padding:24px}}a{{color:#f59e0b}}code,pre{{background:#18181b;border-radius:6px}}code{{padding:1px 5px}}
pre{{padding:12px;overflow:auto}}pre code{{padding:0}}h1,h2{{letter-spacing:-.01em}}</style></head><body><main>
<p><a href="../">CommonCinema</a></p>{body}</main></body></html>"""
for md in sorted((root / "docs").glob("*.md")):
    text = md.read_text()
    title = text.splitlines()[0].lstrip("# ").strip()
    body = markdown.markdown(text, extensions=["fenced_code"])
    (out / "docs" / f"{md.stem}.html").write_text(PAGE.format(title=title, body=body))
print("built", sorted(p.name for p in out.rglob("*.html")))

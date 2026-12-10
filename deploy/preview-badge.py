#!/usr/bin/env python3
"""Add a visible PREVIEW badge to a built static tree (preview builds only)."""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

BADGE = """
<div id="preview-badge" role="status" aria-label="Preview build, not production">
  <strong>PREVIEW</strong> · 非线上版本 · {stamp}
</div>
<style>
#preview-badge {{
  position: fixed; left: 12px; bottom: 12px; z-index: 2147483647;
  padding: 8px 12px; border-radius: 999px;
  background: #111; color: #fff; font: 600 12px/1.3 system-ui, sans-serif;
  box-shadow: 0 4px 18px rgba(0,0,0,.25); pointer-events: none;
}}
</style>
""".format(stamp=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: preview-badge.py DIST", file=sys.stderr)
        return 2
    root = Path(sys.argv[1])
    count = 0
    for html in root.rglob("*.html"):
        text = html.read_text(encoding="utf-8")
        if 'id="preview-badge"' in text:
            continue
        if "</body>" in text:
            text = text.replace("</body>", BADGE + "</body>", 1)
        else:
            text += BADGE
        html.write_text(text, encoding="utf-8")
        count += 1
    print(f"preview badge added to {count} HTML file(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

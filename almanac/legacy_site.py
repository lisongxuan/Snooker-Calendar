"""Publish old-UID shadow feeds at a safe staging URL.

This module intentionally does not touch the production ``/static`` or
``/api/calendar`` routes.  It copies already-audited legacy UID feeds into a
self-contained directory tree that nginx can expose under
``/almanac-legacy/`` for Apple/Google/Outlook shadow imports.
"""
from __future__ import annotations

import html
import json
import shutil
from pathlib import Path
from . import SITE_NAME, db
from .models import Player


def _players_by_id(data: db.SiteData) -> dict[int, Player]:
    return {player.id: player for player in data.players}


def publish_shadow_site(
    *,
    db_path: str | Path,
    shadow_dir: str | Path,
    out_dir: str | Path,
    base_url: str,
) -> dict[str, int]:
    """Copy legacy shadow feeds into ``static/`` and ``api-calendar/``.

    The caller is responsible for generating ``shadow_dir`` with
    :mod:`almanac.legacy_ics`.  Both old URL shapes are published because the
    old frontend used ``/static/{id}.ics`` while Google Calendar subscriptions
    used ``/api/calendar/{id}``.
    """
    source = Path(shadow_dir)
    if not source.is_dir():
        raise FileNotFoundError(f"shadow dir not found: {source}")
    feeds = sorted(
        (path for path in source.glob("*.ics") if path.stem.isdigit()),
        key=lambda path: int(path.stem),
    )
    if not feeds:
        raise ValueError(f"no {{player_id}}.ics files in {source}")

    conn = db.open_db(db_path, must_exist=True)
    try:
        data = db.load_site_data(conn)
    finally:
        conn.close()
    players = _players_by_id(data)

    out = Path(out_dir)
    (out / "static").mkdir(parents=True, exist_ok=True)
    (out / "api-calendar").mkdir(parents=True, exist_ok=True)
    published = 0
    for path in feeds:
        player_id = int(path.stem)
        shutil.copyfile(path, out / "static" / f"{player_id}.ics")
        shutil.copyfile(path, out / "api-calendar" / f"{player_id}.ics")
        published += 1

    sample_ids = [pid for pid in (1, 5, 946) if (out / "static" / f"{pid}.ics").exists()]
    links = "\n".join(
        f'<li><a href="{html.escape(base_url.rstrip("/"))}/static/{pid}.ics">{pid} · '
        f'{html.escape(players.get(pid).name if players.get(pid) else "player")}</a> '
        f'<a href="{html.escape(base_url.rstrip("/"))}/api-calendar/{pid}.ics">api</a></li>'
        for pid in sample_ids
    )
    all_links = "\n".join(
        f'<li><a href="{html.escape(base_url.rstrip("/"))}/static/{path.stem}.ics">{int(path.stem)} · '
        f'{html.escape(players.get(int(path.stem)).name if players.get(int(path.stem)) else "player")}</a></li>'
        for path in feeds
    )
    index = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>{SITE_NAME} · Legacy shadow feeds</title>
<style>body{{font-family:system-ui,sans-serif;max-width:820px;margin:2rem auto;padding:0 1rem;line-height:1.55}}code{{background:#f2f2f2;padding:.1rem .3rem}}.note{{color:#666}}</style>
</head><body>
<h1>Legacy shadow feeds</h1>
<p>This is a <strong>staging</strong> copy of old-UID feeds. It does not change the production
<code>/static/</code> or <code>/api/calendar/</code> routes. Import one of these URLs into
Apple Calendar, Google Calendar or Outlook and observe for 3 days.</p>
<ul>{links}</ul>
<p class="note">Both URL shapes point to the same generated ICS: <code>/static/&lt;id&gt;.ics</code>
and <code>/api-calendar/&lt;id&gt;.ics</code>. No account, no tracking.</p>
<h2>All published feeds</h2><ul>{all_links}</ul>
</body></html>"""
    (out / "index.html").write_text(index, encoding="utf-8")
    manifest = {
        "kind": "legacy-shadow",
        "base_url": base_url.rstrip("/"),
        "players": published,
        "sample_player_ids": sample_ids,
        "static_path": "static/{player_id}.ics",
        "api_calendar_path": "api-calendar/{player_id}.ics",
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return {"players": published, "files": published * 2 + 2}

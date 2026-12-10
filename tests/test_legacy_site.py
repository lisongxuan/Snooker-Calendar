from __future__ import annotations

import json
from pathlib import Path

from almanac import db, legacy_site


def test_publish_shadow_site_copies_both_old_url_shapes(site, tmp_path):
    data = db.load_site_data(site.conn)
    context = next(c for c in data.contexts if c.player1 is not None)
    player = context.player1
    # use the real fixture site's generated feed as a stand-in for the audited shadow
    from almanac import ics
    shadow = tmp_path / "shadow"
    shadow.mkdir()
    (shadow / f"{player.id}.ics").write_bytes(
        ics.build_player_feed(player, [context], cancelled=[])
    )
    out = tmp_path / "legacy"
    stats = legacy_site.publish_shadow_site(
        db_path=site.conn.execute("PRAGMA database_list").fetchone()[2],
        shadow_dir=shadow,
        out_dir=out,
        base_url="https://example.test/almanac-legacy",
    )
    assert stats["players"] == 1
    assert (out / "static" / f"{player.id}.ics").is_file()
    assert (out / "api-calendar" / f"{player.id}.ics").is_file()
    html = (out / "index.html").read_text(encoding="utf-8")
    assert f"example.test/almanac-legacy/static/{player.id}.ics" in html
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["players"] == 1

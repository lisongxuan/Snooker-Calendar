"""rankings 重建/主键迁移相关单测（不依赖 MySQL / 不访问网络）。

覆盖 2026-11-30 方案 A：
- `rankings` 主键从 position 改为 player_id（position 允许并列）；
- 重建时返回「被清出排名」的 player_id 列表（供 ICS 归档，避免历史日历被硬删）；
- 并列名次（同一 position 两人）可同时保留；
- 缺失 PlayerID 的行不会破坏主键写入。
"""

from types import SimpleNamespace

import pytest

import fetch_players
import query_data


class _IdsQuery:
    def __init__(self, ids):
        self._ids = list(ids)

    def all(self):
        return [(pid,) for pid in self._ids]


class _DeleteQuery:
    def __init__(self, deleted):
        self.deleted = deleted

    def delete(self, synchronize_session=False):
        self.synchronize_session = synchronize_session
        return self.deleted


class _FakeSession:
    def __init__(self, old_ids, deleted=None, fail_on_add=False):
        self.old_ids = list(old_ids)
        self.deleted = len(old_ids) if deleted is None else deleted
        self.fail_on_add = fail_on_add
        self.added = []
        self.commits = 0
        self.rollbacks = 0

    def query(self, *entities):
        if entities and entities[0] is fetch_players.Ranking.player_id:
            return _IdsQuery(self.old_ids)
        return _DeleteQuery(self.deleted)

    def add_all(self, rows):
        if self.fail_on_add:
            raise RuntimeError("insert failed")
        self.added.extend(rows)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def _ranking(player_id, position, total=1.0):
    return SimpleNamespace(Position=position, PlayerID=player_id, Sum=total)


def test_models_use_player_id_primary_key():
    assert list(fetch_players.Ranking.__table__.primary_key.columns.keys()) == ["player_id"]
    assert list(query_data.Ranking.__table__.primary_key.columns.keys()) == ["player_id"]
    # position 仍是可排序列（普通索引），允许并列
    assert "position" in fetch_players.Ranking.__table__.columns
    assert "position" in query_data.Ranking.__table__.columns


def test_rebuild_rankings_reports_dropped_players():
    session = _FakeSession(old_ids=[1, 2, 3])
    rankings = [_ranking(1, 1), _ranking(2, 2)]
    deleted, inserted, dropped = fetch_players._rebuild_rankings(session, rankings)

    assert deleted == 3
    assert inserted == 2
    assert dropped == [3]          # 3 被清出排名 → 调用方归档其 ICS
    assert session.commits == 1
    assert len(session.added) == 2


def test_rebuild_rankings_preserves_tied_positions():
    """上游实测 position=126 有两人：主键改 player_id 后两人都能入库。"""
    session = _FakeSession(old_ids=[])
    rankings = [_ranking(2046, 126, 0.0), _ranking(2533, 126, 0.0),
                _ranking(1, 1), _ranking(2, 2)]
    deleted, inserted, dropped = fetch_players._rebuild_rankings(session, rankings)

    assert (deleted, inserted, dropped) == (0, 4, [])
    positions = sorted(row.position for row in session.added)
    assert positions.count(126) == 2   # 并列名次都保留


def test_rebuild_rankings_raises_on_insert_failure_for_caller_rollback():
    session = _FakeSession(old_ids=[1], fail_on_add=True)
    with pytest.raises(RuntimeError):
        fetch_players._rebuild_rankings(session, [_ranking(1, 1)])
    assert session.commits == 0


def test_dedupe_rankings_keeps_first_position_per_player():
    rankings = [_ranking(42, 3), _ranking(7, 4), _ranking(42, 9)]
    deduped = fetch_players._dedupe_rankings(rankings)
    assert [r.PlayerID for r in deduped] == [42, 7]
    assert [r.Position for r in deduped] == [3, 4]


def test_dedupe_rankings_skips_missing_player_id():
    rankings = [SimpleNamespace(Position=1, PlayerID=None, Sum=0.0), _ranking(5, 2)]
    deduped = fetch_players._dedupe_rankings(rankings)
    assert [r.PlayerID for r in deduped] == [5]


def test_collect_valid_player_ids_merges_sources_and_skips_none():
    import batch_ics_generator as batch

    batch_players = [{'player_id': 1}, {'player_id': 2}, {'player_id': None}]
    latest = [{'player_id': 2}, {'player_id': 2533}]
    ids = batch._collect_valid_player_ids(batch_players, latest)
    assert ids == {1, 2, 2533}

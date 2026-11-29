"""rankings 重建逻辑单测（不依赖 MySQL / 不访问网络）。

覆盖 Lead 复核补丁：`fetch_players._rebuild_rankings` 必须是「清空 + 批量插入 +
单事务提交」，避免 `rankings` 表（position 为主键）遗留幽灵行导致同一球员重复。
"""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import fetch_players


class _FakeQuery:
    def __init__(self, deleted):
        self.deleted = deleted

    def delete(self, synchronize_session=False):
        self.synchronize_session = synchronize_session
        return self.deleted


class _FakeSession:
    def __init__(self, deleted=0, fail_on_add=False):
        self.deleted = deleted
        self.fail_on_add = fail_on_add
        self.added = []
        self.commits = 0
        self.rollbacks = 0

    def query(self, model):
        return _FakeQuery(self.deleted)

    def add_all(self, rows):
        if self.fail_on_add:
            raise RuntimeError("insert failed")
        self.added.extend(rows)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def _ranking(player_id, position):
    return SimpleNamespace(Position=position, PlayerID=player_id, Sum=1.0)


def test_rebuild_rankings_deletes_then_inserts_in_one_transaction():
    session = _FakeSession(deleted=17)
    rankings = [_ranking(1, 1), _ranking(2, 2)]
    deleted, inserted = fetch_players._rebuild_rankings(session, rankings)

    assert deleted == 17
    assert inserted == 2
    assert session.commits == 1          # 单事务提交
    assert len(session.added) == 2
    assert {row.player_id for row in session.added} == {1, 2}
    assert session.rollbacks == 0


def test_rebuild_rankings_raises_on_insert_failure_for_caller_rollback():
    session = _FakeSession(deleted=5, fail_on_add=True)
    with pytest.raises(RuntimeError):
        fetch_players._rebuild_rankings(session, [_ranking(1, 1)])
    assert session.commits == 0


def test_dedupe_rankings_keeps_first_position_per_player():
    rankings = [_ranking(42, 3), _ranking(7, 4), _ranking(42, 9)]
    deduped = fetch_players._dedupe_rankings(rankings)
    assert [r.PlayerID for r in deduped] == [42, 7]
    # 保留首条（position 更靠前）
    assert [r.Position for r in deduped] == [3, 4]

#batch_ics_generator.py
import os
import configparser
import re
import snooker_compat  # noqa: F401  统一请求节流 + 容错解析（见 snooker_compat.py）
import time
import sqlalchemy as sqla
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from datetime import datetime, timezone
from player_matches_to_ics import generate_player_calendar
from query_data import query_all_ranking_players, get_current_season
import multiprocessing
from ics_io import atomic_write, cleanup_stale_tmp



def load_config(filename='config.txt'):
    config = configparser.ConfigParser()
    config.read(filename)

    # Load database configuration
    db_config = {key: value for key, value in config['database'].items()}

    # Load API configuration
    api_config = {key: value for key, value in config['api'].items()}

    return db_config, api_config
db_config, api_config = load_config()

# Create SQLAlchemy engine
engine = sqla.create_engine(
    f"mysql+pymysql://{db_config['user']}:{db_config['password']}@{db_config['host']}:{db_config['port']}/{db_config['database']}",
    pool_size=10,
    max_overflow=-1,
    pool_pre_ping=True,
    pool_recycle=3600,
)

Base = declarative_base()

class IcsLastUpdated(Base):
    __tablename__ = 'icslastupdated'
    playerid = sqla.Column(sqla.Integer, primary_key=True)
    lastupdated = sqla.Column(sqla.DateTime)

    def __init__(self, pid, lastupdated):
        self.playerid = pid
        self.lastupdated = lastupdated

def init_db():
    Base.metadata.create_all(engine)
    # 逐事件 SEQUENCE 状态表（ics_event_state）；生产账号无 CREATE 权限时
    # ensure_table() 会打印 WARN 并自动退化为「解析旧 ICS」模式，不影响生成。
    try:
        import ics_state
        ics_state.ensure_table()
    except Exception as exc:
        print(f"  Warning: ics_event_state init skipped ({type(exc).__name__})")

def update_ics_last_updated(player_id, timestamp):
    Session = sessionmaker(bind=engine)
    session = Session()
    record = session.query(IcsLastUpdated).filter_by(playerid=player_id).first()
    if record:
        record.lastupdated = timestamp
    else:
        record = IcsLastUpdated(player_id, timestamp)
        session.add(record)
    session.commit()
    session.close()


# ---------------------------------------------------------------------------
# 球员去重 / 孤儿日历清理
# ---------------------------------------------------------------------------
# 生产日志曾出现同一球员一轮被处理两次（`Mina Awad (ID:4223)`），根因是
# rankings 表历史重复行（fetch_players 用 position 主键 + merge，见 07b §4 N-13）。
# 这里在批量生成入口再兜底去重一次，保证每个 player_id 每轮只处理一次。
def _dedupe_players(players):
    """按 player_id 去重（保留首条），并保留没有 player_id 的条目不变。"""
    if not players:
        return []
    seen = set()
    unique = []
    for player in players:
        if isinstance(player, dict):
            player_id = player.get('player_id')
        else:
            player_id = getattr(player, 'player_id', None)
        if player_id is None:
            unique.append(player)
            continue
        if player_id in seen:
            continue
        seen.add(player_id)
        unique.append(player)
    return unique


# 只匹配批量生成器产出的文件名（纯数字 + .ics），绝不碰其他文件
_ICS_FILENAME_RE = re.compile(r'^\d+\.ics$')


_ORPHAN_ARCHIVE_DIRNAME = '_orphan'


def gc_orphan_calendars(output_dir, valid_player_ids, dry_run=False, archive=True,
                        archive_dir=None):
    """处理不在当前 rankings 中的孤儿 ICS。

    兼容性调整（2026-11-30）：球员可能因排名更新被清出榜单，旧实现直接 unlink
    会让其历史日历永久消失。默认改为移动到 `output_dir/_orphan/<timestamp>/`
    归档保留（`archive=False` 可恢复旧的删除行为），并仍只匹配 `^\d+\.ics$`。

    Args:
        output_dir: ICS 输出目录。
        valid_player_ids: 当前在册 player_id 集合。
        dry_run: True → 只统计，不移动/删除。
        archive: True（默认）→ 移动到 archive_dir；False → 删除。
        archive_dir: 归档根目录（默认 `<output_dir>/_orphan`）。

    Returns:
        removed: 被归档/删除（dry_run 下为将被处理）的文件名列表。
    """
    valid_ids = set()
    for player_id in valid_player_ids or []:
        try:
            valid_ids.add(int(player_id))
        except (TypeError, ValueError):
            continue

    removed = []
    kept = 0
    failed = []
    try:
        names = sorted(os.listdir(output_dir))
    except OSError as exc:
        print(f"[gc] Cannot list {output_dir}: {type(exc).__name__}")
        return removed

    archive_root = archive_dir or os.path.join(output_dir, _ORPHAN_ARCHIVE_DIRNAME)
    target_dir = os.path.join(archive_root, datetime.now().strftime('%Y%m%d-%H%M%S'))

    for name in names:
        if not _ICS_FILENAME_RE.match(name):
            continue
        if int(name[:-len('.ics')]) in valid_ids:
            kept += 1
            continue
        path = os.path.join(output_dir, name)
        if not dry_run:
            try:
                if archive:
                    os.makedirs(target_dir, exist_ok=True)
                    os.replace(path, os.path.join(target_dir, name))
                else:
                    os.unlink(path)
            except OSError as exc:
                failed.append(name)
                print(f"[gc] Failed to {'archive' if archive else 'remove'} {name}: {type(exc).__name__}")
                continue
        removed.append(name)

    action = 'archive' if archive else 'remove'
    if dry_run:
        print(f"[gc] Dry run: would {action} {len(removed)} orphan ICS, keep {kept} in-register")
    else:
        print(f"[gc] {('Archived' if archive else 'Removed')} {len(removed)} orphan ICS, "
              f"kept {kept} in-register")
        if archive and removed:
            print(f"[gc] archive dir: {target_dir}")
    for name in removed[:100]:
        print(f"[gc]   - {name}")
    if failed:
        print(f"[gc] {len(failed)} file(s) could not be processed")
    return removed


# batch_ics_generator.py

def generate_player_calendar_with_timeout(player_id, year, timeout, previous_ics_path=None):
    """在独立进程中运行生成日历的函数。

    previous_ics_path: 上一次生成的 ICS 路径，用于「内容未变则复用旧字节 +
    逐事件 SEQUENCE 递增」逻辑（与 player_matches_to_ics.generate_player_calendar 一致）。
    """
    # fork 之后不能复用父进程连接池里的 DB 连接（SQLAlchemy 官方建议）：
    # 生成事件要查 players/events/rounds，逐事件状态也要读写 DB，先丢弃继承的连接。
    try:
        from query_data import engine as _query_engine
        _query_engine.dispose(close=False)
    except Exception:
        pass
    from player_matches_to_ics import generate_player_calendar
    return generate_player_calendar(player_id, year, previous_ics_path=previous_ics_path)


def _collect_valid_player_ids(*player_lists):
    """合并多份球员列表的 player_id（用于 GC 白名单，忽略 None）。

    兼容性：批量运行期间排名可能变化（新进入者/被清出者）。GC 的白名单应取
    「本轮名单 ∪ GC 时刻最新排名」，避免把刚进入排名、但不在本轮名单里的球员
    文件误判为孤儿。
    """
    ids = set()
    for players in player_lists:
        for player in players or []:
            if isinstance(player, dict):
                player_id = player.get('player_id')
            else:
                player_id = getattr(player, 'player_id', None)
            if player_id is not None:
                ids.add(player_id)
    return ids


def generate_all_players_calendars(year=None, cancel_check=None):
    """
    为所有活跃玩家生成ICS日历文件。
    当出现错误时自动重试，重试失败则跳过该玩家，不阻塞整体进程。
    每轮结束后清理不在册球员的孤儿 ICS（成功/部分成功都执行）。
    """
    if year is None:
        from query_data import get_current_season
        year = get_current_season()

    # 创建输出目录
    output_dir = f"ics_calendars"
    os.makedirs(output_dir, exist_ok=True)

    players = query_all_ranking_players()

    if not players:
        # 注意：查不到在册球员时绝对不能执行 GC（否则会把全部 ICS 当成孤儿删掉）
        print("No ranking players found or error occurred")
        return

    raw_player_count = len(players)
    players = _dedupe_players(players)
    print(f"Deduplicated players: {raw_player_count} -> {len(players)}")

    success_count = 0
    skip_count = 0
    total_count = len(players)

    # 设置每个玩家的超时时间（秒）- 增加到90秒以应对网络延迟
    per_player_timeout = 180  # 统一请求间隔 45s + 单次 HTTP 超时 60s，留余量

    for i, player in enumerate(players, 1):
        player_id = player.get('player_id')

        # 取消检查点: 维护窗口(events/rankings)到来时, 在当前球员后停止(有界, 最多再等约1名球员)
        if cancel_check is not None and cancel_check():
            print(f"[{i}/{total_count}] ICS generation cancelled by maintenance job - stopping now")
            break

        # 处理玩家姓名
        firstname = player.get('firstname')
        lastname = player.get('lastname')
        surname_first = player.get('surname_first')

        if firstname or lastname:
            if surname_first:
                player_name = f"{lastname or ''} {firstname or ''}".strip()
            else:
                player_name = f"{firstname or ''} {lastname or ''}".strip()
        else:
            print(f"[{i}/{total_count}] ⊘ Skipping player ID: {player_id} (missing name)")
            skip_count += 1
            continue

        print(f"[{i}/{total_count}] [{datetime.now().strftime('%H:%M:%S')}] Processing {player_name} (ID: {player_id})...")

        try:
            # 输出文件与上一次生成状态（用于内容不变时跳过重写、变化时逐事件递增 SEQUENCE）
            filename = f"{player_id}.ics"
            filepath = os.path.join(output_dir, filename)
            previous_path = filepath if os.path.exists(filepath) else None

            # 使用多进程实现超时
            with multiprocessing.Pool(1) as pool:
                result = pool.apply_async(generate_player_calendar_with_timeout,
                                         (player_id, year, per_player_timeout, previous_path))

                try:
                    # 等待结果，设置超时（添加10秒缓冲）
                    ics_content = result.get(timeout=per_player_timeout + 10)

                    if ics_content:
                        try:
                            # 内容未变化时 generate 会返回旧字节；此时不重写文件，
                            # 保持 mtime/ETag 稳定（客户端拿 304），也减少磁盘写。
                            unchanged = False
                            if os.path.exists(filepath):
                                try:
                                    with open(filepath, 'rb') as f:
                                        unchanged = (f.read() == ics_content)
                                except OSError:
                                    unchanged = False

                            if not unchanged:
                                # 原子写：唯一临时文件 + fsync + rename，避免并发读取
                                # 到半截内容，也避免固定 .tmp 名并发交错写（07b N-6）。
                                atomic_write(filepath, ics_content)

                            update_ics_last_updated(player_id, datetime.now(timezone.utc).replace(tzinfo=None))
                            success_count += 1
                            print(f"  {'=' if unchanged else '✓'} {'Unchanged' if unchanged else 'Saved'} ({len(ics_content)} bytes)")
                        except Exception as write_err:
                            print(f"  ✗ Failed to save file: {type(write_err).__name__}")
                            skip_count += 1
                    else:
                        print(f"  ⊘ No matches found or API failed after retries")
                        skip_count += 1

                except multiprocessing.TimeoutError:
                    print(f"  ✗ Process timeout ({per_player_timeout}s exceeded) - terminating and skipping")
                    skip_count += 1
                    try:
                        pool.terminate()
                        pool.join(timeout=5)
                    except Exception as term_err:
                        print(f"  Warning: Error terminating pool: {type(term_err).__name__}")
                except Exception as pool_err:
                    print(f"  ✗ Process error ({type(pool_err).__name__}) - skipping")
                    skip_count += 1
                    try:
                        pool.terminate()
                        pool.join(timeout=5)
                    except Exception as term_err:
                        print(f"  Warning: Error terminating pool: {type(term_err).__name__}")

        except Exception as e:
            print(f"  ✗ Error: {type(e).__name__} - skipping")
            skip_count += 1

        # 添加延迟避免API限制
        wait_time = int(api_config.get('request_delay_seconds', 1))
        if i < total_count:  # 不在最后一个后面等待
            time.sleep(wait_time)

    print(f"\n{'='*60}")
    print(f"Batch Generation Complete:")
    print(f"  Success: {success_count}/{total_count}")
    print(f"  Skipped: {skip_count}/{total_count}")
    print(f"{'='*60}")

    # 每轮结束清理孤儿 ICS。valid 集合 = 本轮名单 ∪ GC 时刻最新排名：
    # 批量运行期间排名可能变化（新进入/被清出），只用本轮名单会误判新进入者的
    # 文件为孤儿（2026-11-30 实测 2533 被旧 GC 删除）。
    valid_player_ids = _collect_valid_player_ids(players)
    try:
        valid_player_ids |= _collect_valid_player_ids(query_all_ranking_players() or [])
    except Exception as exc:
        print(f"  Warning: refresh rankings before GC failed ({type(exc).__name__}); "
              f"using batch player list only")
    gc_orphan_calendars(output_dir, valid_player_ids)

    # 清理超过 1h 的临时文件残留（进程被 kill 时可能留下 *.tmp）
    stale_tmp = cleanup_stale_tmp(output_dir)
    if stale_tmp:
        print(f"[gc] Removed {len(stale_tmp)} stale tmp file(s)")

if __name__ == '__main__':
    init_db()
    generate_all_players_calendars()

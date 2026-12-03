import configparser
import snooker_compat  # noqa: F401  统一请求节流 + 容错解析（见 snooker_compat.py）
import sqlalchemy as sqla
import time
from snooker.api import SnookerOrgApi
from sqlalchemy.ext.declarative import declarative_base
from query_data import get_current_season
# Function to load configuration from config.txt
def load_config(filename='config.txt'):
    config = configparser.ConfigParser()
    config.read(filename)

    # Load database configuration
    db_config = {key: value for key, value in config['database'].items()}

    # Load API configuration
    api_config = {key: value for key, value in config['api'].items()}

    return db_config, api_config

# Load configurations
db_config, api_config = load_config()

# Create SQLAlchemy engine
engine = sqla.create_engine(f"mysql+pymysql://{db_config['user']}:{db_config['password']}@{db_config['host']}:{db_config['port']}/{db_config['database']}", pool_size=10, max_overflow=-1)
Base = declarative_base()

# Bounded API retry settings (api.snooker.org rate limit ~2 req/min per IP)
API_FETCH_MAX_RETRIES = 3
API_FETCH_RETRY_WAIT_SECONDS = 60
INFO_REQUEST_DELAY_SECONDS = int(api_config.get('info_request_delay_seconds', api_config['request_delay_seconds']))

class Player(Base):
    __tablename__ = 'players'
    id = sqla.Column(sqla.Integer, primary_key=True)
    type = sqla.Column(sqla.Integer)
    first_name = sqla.Column(sqla.String(255))
    middle_name = sqla.Column(sqla.String(255))
    last_name = sqla.Column(sqla.String(255))
    team_name = sqla.Column(sqla.String(255))
    team_number = sqla.Column(sqla.Integer)
    team_season = sqla.Column(sqla.Integer)
    short_name = sqla.Column(sqla.String(255))
    nationality = sqla.Column(sqla.String(255))
    sex = sqla.Column(sqla.String(10))
    bio_page = sqla.Column(sqla.Text)
    born = sqla.Column(sqla.String(50))
    twitter = sqla.Column(sqla.String(255))
    surname_first = sqla.Column(sqla.Boolean)
    license = sqla.Column(sqla.String(255))
    club = sqla.Column(sqla.String(255))
    url = sqla.Column(sqla.Text)
    photo = sqla.Column(sqla.Text)
    photo_source = sqla.Column(sqla.Text)
    first_season_as_pro = sqla.Column(sqla.Integer)
    last_season_as_pro = sqla.Column(sqla.Integer)
    info = sqla.Column(sqla.Text)
    num_ranking_titles = sqla.Column(sqla.Integer)
    num_maximums = sqla.Column(sqla.Integer)
    died = sqla.Column(sqla.String(50))

    def __init__(self, player_data):
        self.id = player_data.ID
        self.type = player_data.Type
        self.first_name = player_data.FirstName
        self.middle_name = player_data.MiddleName
        self.last_name = player_data.LastName
        self.team_name = player_data.TeamName
        self.team_number = player_data.TeamNumber
        self.team_season = player_data.TeamSeason
        self.short_name = player_data.ShortName
        self.nationality = player_data.Nationality
        self.sex = player_data.Sex
        self.bio_page = player_data.BioPage
        self.born = player_data.Born
        self.twitter = player_data.Twitter
        self.surname_first = player_data.SurnameFirst
        self.license = player_data.License
        self.club = player_data.Club
        self.url = player_data.URL
        self.photo = player_data.Photo
        self.photo_source = player_data.PhotoSource
        self.first_season_as_pro = player_data.FirstSeasonAsPro
        self.last_season_as_pro = player_data.LastSeasonAsPro
        self.info = player_data.Info
        self.num_ranking_titles = player_data.NumRankingTitles
        self.num_maximums = player_data.NumMaximums
        self.died = player_data.Died

class Ranking(Base):
    __tablename__ = 'rankings'
    # 2026-11-30：上游排名存在并列名次（实测 position 126 有两人），且历史脏数据
    # 会让同一 player_id 占多个 position。主键改为 player_id（一名球员一行），
    # position 降为普通索引（允许并列/跳号），既保留并列球员，又能干净重建。
    player_id = sqla.Column(sqla.Integer, primary_key=True)
    position = sqla.Column(sqla.Integer, index=True)
    sum_value = sqla.Column(sqla.Float)

    def __init__(self, ranking_data):
        self.position = ranking_data.Position
        self.player_id = ranking_data.PlayerID
        self.sum_value = ranking_data.Sum

def init_db():
    Base.metadata.create_all(engine)


def _dedupe_rankings(rankings):
    """按 PlayerID 去重（保留首条）。

    根因：`rankings` 表主键是 `position` 而不是 `player_id`，历史数据里同一
    player 可能在多个 position 各留一行；若只 merge 不清理，`query_all_ranking_players`
    就会返回重复球员（生产日志 `Mina Awad (ID:4223)` 一轮出现两次）。
    API 返回的当前赛季排名本身按 PlayerID 唯一，这里先按 PlayerID 去重再重建表。
    """
    if not rankings:
        return []
    seen = set()
    unique = []
    for ranking in rankings:
        player_id = getattr(ranking, 'PlayerID', None)
        if player_id is None:
            # player_id 将作为主键，缺失 ID 的行无法入库，直接跳过（上游正常不会出现）
            continue
        if player_id in seen:
            continue
        seen.add(player_id)
        unique.append(ranking)
    return unique

def _rebuild_rankings(session, rankings):
    """清空并批量重建 rankings 表（单事务，可测试）。

    主键已改为 player_id（position 允许并列/跳号）。重建前记录旧 player_id 集合，
    重建后返回 `dropped`（本次被清出排名的球员 ID），供调用方归档其 ICS，
    避免"一更新排名就永久删除历史日历"。

    Returns:
        (deleted, inserted, dropped): 删除的旧行数、插入的新行数、被清出的 player_id 列表。
    """
    old_ids = {row[0] for row in session.query(Ranking.player_id).all()}
    deleted = session.query(Ranking).delete(synchronize_session=False)
    session.add_all([Ranking(ranking) for ranking in rankings])
    session.commit()
    new_ids = {getattr(ranking, 'PlayerID', None) for ranking in rankings}
    dropped = sorted(pid for pid in old_ids - new_ids if pid is not None)
    return int(deleted or 0), len(rankings), dropped


def fetch_single_player(player_id, client=None, session=None, max_retries=2):
    """
    Fetch and store a single player's information.

    Args:
        player_id (int): The ID of the player to fetch
        client: Optional API client instance
        session: Optional database session instance
        max_retries: Maximum retry attempts on failure

    Returns:
        bool: True if successful, False if failed
    """
    # Initialize client if not provided
    if client is None:
        client = SnookerOrgApi(headers={'X-Requested-By': api_config['x_requested_by']})

    # Initialize session if not provided
    if session is None:
        DBSession = sqla.orm.sessionmaker(bind=engine)
        session = DBSession()
        should_close_session = True
    else:
        should_close_session = False

    for attempt in range(max_retries):
        try:
            print(f"Fetching player {player_id} (attempt {attempt + 1}/{max_retries})...")

            # Get player data
            player_data = client.player(player_id)
            if player_data is None:
                print(f"Player {player_id}: API returned no data (likely rate-limited), skipping without retries.")
                if should_close_session:
                    session.close()
                return False

            # Create or update player in database
            player = Player(player_data)
            session.merge(player)  # merge will insert or update
            session.commit()

            print(f"Successfully stored/updated player {player_id}: {player_data.FirstName} {player_data.LastName}")
            return True

        except Exception as e:
            error_name = type(e).__name__
            print(f"Error fetching/storing player {player_id} (attempt {attempt + 1}/{max_retries}): {error_name}")
            session.rollback()
            
            if attempt < max_retries - 1:
                wait_time = 2 ** (attempt + 1)
                print(f"Retrying in {wait_time} seconds...")
                time.sleep(wait_time)
            else:
                print(f"Failed to fetch player {player_id} after {max_retries} attempts. Skipping.")

    if should_close_session:
        session.close()
    
    return False

def fetch_and_store_players():
    # Initialize API client
    client = SnookerOrgApi(headers={'X-Requested-By': api_config['x_requested_by']})

    # Get rankings (bounded retries for transient API throttling)
    rankings = None
    for attempt in range(API_FETCH_MAX_RETRIES):
        rankings = client.rankings(api_config['ranking_type'], get_current_season())
        if rankings:
            break
        print(f"rankings returned no data (attempt {attempt + 1}/{API_FETCH_MAX_RETRIES}); likely rate-limited")
        if attempt < API_FETCH_MAX_RETRIES - 1:
            time.sleep(API_FETCH_RETRY_WAIT_SECONDS * (attempt + 1))
    if not rankings:
        raise RuntimeError(
            f"rankings API returned no data after {API_FETCH_MAX_RETRIES} bounded retries "
            "- likely rate-limited (403.502) by api.snooker.org. Abort so success is not recorded."
        )
    rankings = _dedupe_rankings(rankings)
    print(f"Found {len(rankings)} rankings (deduped by PlayerID)")

    # Create database session
    DBSession = sqla.orm.sessionmaker(bind=engine)
    session = DBSession()

    # Store rankings first。
    # `rankings` 表的主键是 position 而非 player_id：若只用 merge，榜单缩短或
    # 名次变动时会留下幽灵行（旧 position → 旧 player），让同一球员在
    # query_all_ranking_players 中出现多次。这里改为「清空 + 批量重建」，
    # 单事务内完成，失败回滚（旧数据保留）。
    print("Rebuilding rankings table (delete all + bulk insert)...")
    try:
        deleted, inserted, dropped = _rebuild_rankings(session, rankings)
        print(f"Rankings rebuilt successfully (deleted {deleted}, inserted {inserted})")
        if dropped:
            shown = ', '.join(str(pid) for pid in dropped[:20])
            print(f"  Players dropped from rankings: {len(dropped)} (id: {shown}"
                  f"{' ...' if len(dropped) > 20 else ''}) — their ICS will be archived, not deleted")
    except Exception:
        session.rollback()
        session.close()
        raise

    # Process each ranking
    stored_count = 0
    for i, ranking in enumerate(rankings):
        player_id = ranking.PlayerID

        success = fetch_single_player(player_id, client=client, session=session)
        if success:
            stored_count += 1

        # 每次请求之间均保持限速间隔(无论成功或失败),
        # 避免失败路径无间隔导致对 api.snooker.org 的限流风暴
        if i < len(rankings) - 1:
            wait_time = INFO_REQUEST_DELAY_SECONDS
            print(f"Waiting {wait_time} seconds...")
            time.sleep(wait_time)

    session.close()
    if stored_count == 0:
        raise RuntimeError(
            "No player profiles were fetched/updated (likely all rate-limited). "
            "Will NOT record success since player info is incomplete."
        )
    print(f"Finished fetching all players (updated {stored_count}/{len(rankings)} profiles)")

if __name__ == '__main__':
    init_db()

    # You can now call fetch_single_player individually:
    fetch_single_player(376)  # Fetch player with ID 5

    # Or fetch all players from rankings:
    #fetch_and_store_players()
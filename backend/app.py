# app.py
from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Optional
import os
import configparser
from datetime import datetime
from time import time as _time

from query_data import (
    query_info_last_updated,
    query_all_ranking_players,
    get_current_season
)

# 读取配置文件
config = configparser.ConfigParser()
config.read('config.txt')

# 获取允许的域名列表
allowed_origins = []
if config.has_section('cors') and config.has_option('cors', 'allowed_origins'):
    origins_str = config.get('cors', 'allowed_origins')
    if origins_str.strip():
        allowed_origins = [origin.strip() for origin in origins_str.split(',')]

app = FastAPI(title="Snooker Calendar API", version="1.0.0")

# 添加CORS中间件
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

# 挂载静态文件
app.mount("/static", StaticFiles(directory="ics_calendars"), name="static")

class PlayerFilter(BaseModel):
    nationality: Optional[str] = None
    min_ranking: Optional[int] = None
    max_ranking: Optional[int] = None
    has_upcoming_matches: Optional[bool] = None

# --------------- In-memory cache ---------------
_players_cache: dict = {}
_PLAYERS_CACHE_TTL = 300  # 5 minutes

_last_updated_cache: dict = {"data": None, "ts": 0}
_LAST_UPDATED_CACHE_TTL = 60  # 1 minute


def _utc_iso(dt):
    """数据库里的时间统一按 UTC 存储（naive），返回时补上 Z 标记。

    前端用 dayjs.tz() 解析，裸字符串会被当成配置/浏览器时区的本地时间，
    导致显示比真实时间早 8 小时；带 Z 的 ISO 字符串才会被换算成绝对时刻。
    非 datetime（测试里的字符串 mock）原样返回，避免破坏既有约定。
    """
    if dt is None:
        return None
    if not isinstance(dt, datetime):
        return dt
    if dt.tzinfo is not None:
        return dt.isoformat()
    return dt.isoformat() + 'Z'


def _serialize_last_updated(rows):
    result = []
    for row in rows:
        if isinstance(row, dict):
            item = dict(row)
            item["lastupdated"] = _utc_iso(item.get("lastupdated"))
        else:
            item = {"info": row.info, "lastupdated": _utc_iso(row.lastupdated)}
        result.append(item)
    return result


@app.get("/api/players")
def get_players(
    page: int = 1, 
    limit: int = 50,
    search: Optional[str] = None
):
    """获取玩家列表"""
    try:
        cache_key = (page, limit, search)
        now = _time()
        if cache_key in _players_cache:
            data, ts = _players_cache[cache_key]
            if now - ts < _PLAYERS_CACHE_TTL:
                return data

        players = query_all_ranking_players(page=page, limit=limit, search=search)
        if players is not None:
            # ics.lastupdated 同样是 naive UTC，统一补 Z 后再缓存/返回
            for player in players:
                player['last_updated'] = _utc_iso(player.get('last_updated'))
            _players_cache[cache_key] = (players, now)
        return players
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/calendar/{player_id}")
def download_player_calendar(player_id: int):
    """下载指定玩家的ICS日历文件"""
    try:
        # 检查文件是否存在
        filepath = f"ics_calendars/{player_id}.ics"
        if not os.path.exists(filepath):
            # 如果不存在，实时生成（previous_ics_path 用于 SEQUENCE/内容不变跳过）
            from player_matches_to_ics import generate_player_calendar
            previous_path = filepath if os.path.exists(filepath) else None
            ics_content = generate_player_calendar(
                player_id, get_current_season(), previous_ics_path=previous_path
            )

            if not ics_content:
                raise HTTPException(status_code=404, detail="No matches found")

            # 原子写：避免 StaticFiles 读到生成中的半截文件
            os.makedirs("ics_calendars", exist_ok=True)
            tmp_path = filepath + ".tmp"
            with open(tmp_path, 'wb') as f:
                f.write(ics_content)
            os.replace(tmp_path, filepath)
        
        return FileResponse(
            filepath, 
            media_type='text/calendar',
            filename=f"player_{player_id}.ics"
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/info/lastupdated")
def get_last_updated_info():
    """获取最后更新时间"""
    try:
        now = _time()
        if _last_updated_cache["data"] is not None and now - _last_updated_cache["ts"] < _LAST_UPDATED_CACHE_TTL:
            return _last_updated_cache["data"]

        last_updated = query_info_last_updated()
        if last_updated is not None:
            last_updated = _serialize_last_updated(last_updated)
            _last_updated_cache["data"] = last_updated
            _last_updated_cache["ts"] = now
        return last_updated
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
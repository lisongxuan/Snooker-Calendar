"""snooker_compat.py — api.snooker.org 客户端兼容补丁

两件事：
1) 容错解析
   api.snooker.org 在 2026-10-24 前后删除了 Event.AllRoundsAdded 与
   Player.License / Player.Club 字段；snooker==0.6.0 用 dataclasses_json +
   marshmallow 严格校验必填字段，缺一个就整批解析失败返回 None，被上层误判成
   "限流、没数据"，于是更新永远不成功、页面时间戳不前进。
   这里在解析前把缺失的必填字段按类型补一个安全默认值（并只告警一次）。

2) 统一节流
   api.snooker.org 前面是 IIS，有"动态 IP 限制"：短时间内多发请求会返回
   403.502 的 HTML 页面（不是 JSON）。原代码各处重试只等 2s/4s，反而把 IP 打进
   封禁。这里把所有请求（正常 + 重试 + 多进程子任务）串到同一个文件锁闸门上：
   两次请求的【开始】时间间隔 >= api.request_interval_seconds；
   命中 403/HTML 后再整体冷却 api.rate_limit_cooldown_seconds。

配置（backend/config.txt 的 [api] 段）：
   request_interval_seconds     统一请求间隔，默认 45 秒（下限 20 秒）
   rate_limit_cooldown_seconds  403 后的冷却，默认 60 秒（下限 30 秒）
   request_timeout_seconds      单次 HTTP 超时，默认 60 秒（库内原来写死 20 秒）
"""
import configparser
import fcntl
import logging
import os
import time

from marshmallow import EXCLUDE, fields, missing

logger = logging.getLogger(__name__)

_HERE = os.path.dirname(os.path.abspath(__file__))
_cfg = configparser.ConfigParser()
_cfg.read(os.path.join(_HERE, 'config.txt'))
_api_cfg = _cfg['api'] if _cfg.has_section('api') else {}


def _cfg_float(key, default, floor=None):
    try:
        value = float(_api_cfg.get(key, default))
    except (TypeError, ValueError):
        value = float(default)
    if floor is not None:
        value = max(value, float(floor))
    return value


REQUEST_INTERVAL = _cfg_float('request_interval_seconds', 45, floor=20)
RATE_LIMIT_COOLDOWN = _cfg_float('rate_limit_cooldown_seconds', 60, floor=30)
REQUEST_TIMEOUT = _cfg_float('request_timeout_seconds', 60, floor=10)

# 跨进程闸门：文件里存"下一次允许发起请求的时间戳"
GATE_PATH = os.environ.get('SNOOKER_API_GATE', '/tmp/snooker-api-gate.lock')

_installed = False
_warned = set()


# --------------------------------------------------------------------------
# 全局节流闸门
# --------------------------------------------------------------------------
def _read_next_at(fh):
    fh.seek(0)
    raw = fh.read().strip()
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 0.0


def wait_turn():
    """阻塞到"本进程可以发下一个请求"为止；跨进程共享，串行化所有 API 请求。"""
    try:
        with open(GATE_PATH, 'a+') as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                delay = _read_next_at(fh) - time.time()
                if delay > 0:
                    time.sleep(delay)
                fh.seek(0)
                fh.truncate()
                fh.write(str(time.time() + REQUEST_INTERVAL))
                fh.flush()
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)
    except OSError as exc:  # 闸门文件不可用时不阻塞业务，但记一笔
        logger.warning('snooker_compat: 无法使用请求闸门 %s: %s', GATE_PATH, exc)


def _set_cooldown(seconds):
    """把闸门的"下一次允许时间"推到 now + seconds，所有进程一起等待。"""
    try:
        with open(GATE_PATH, 'a+') as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                next_at = max(_read_next_at(fh), time.time() + seconds)
                fh.seek(0)
                fh.truncate()
                fh.write(str(next_at))
                fh.flush()
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)
    except OSError as exc:
        logger.warning('snooker_compat: 无法写入请求闸门 %s: %s', GATE_PATH, exc)


# --------------------------------------------------------------------------
# 容错解析
# --------------------------------------------------------------------------
def _default_for(field):
    if isinstance(field, fields.Boolean):
        return False
    if isinstance(field, (fields.Integer, fields.Float, fields.Number, fields.Decimal)):
        return 0
    if isinstance(field, (fields.String, fields.UUID)):
        return ''
    if isinstance(field, fields.List):
        return []
    if isinstance(field, fields.Dict):
        return {}
    return None


def _unmarshal(data, model):
    schema = model.schema()
    items = data if isinstance(data, list) else [data]
    filled = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        # 超过 2/3 字段都不在 => 大概率不是该模型的正常负载（比如错误对象），
        # 不要补默认值，交给原逻辑判定失败。
        if len(item) * 3 < len(schema.fields):
            continue
        missing_required = [
            name for name, field in schema.fields.items()
            if name not in item and field.required and field.load_default is missing
        ]
        if not missing_required or len(missing_required) > 5:
            continue
        for name in missing_required:
            item[name] = _default_for(schema.fields[name])
            filled.add(name)

    if filled:
        key = (model.__name__, tuple(sorted(filled)))
        if key not in _warned:
            _warned.add(key)
            logger.warning(
                'api.snooker.org 响应缺少字段 %s（%s），已按默认值补全后解析',
                sorted(filled), model.__name__,
            )

    try:
        return schema.load(data, many=True, unknown=EXCLUDE)
    except Exception:
        logger.warning('Error unmarshaling data.', exc_info=True)
        return None


# --------------------------------------------------------------------------
# 请求（统一入口，所有调用与重试都会经过这里）
# --------------------------------------------------------------------------
def _make_request(self, params=None):
    params = params or {}
    wait_turn()
    response = self.session.get(self.base_url, params=params, timeout=REQUEST_TIMEOUT)

    status = response.status_code
    content_type = (response.headers.get('Content-Type') or '').lower()
    if status in (403, 429, 503) or 'text/html' in content_type:
        _set_cooldown(RATE_LIMIT_COOLDOWN)
        logger.warning(
            'api.snooker.org 返回 HTTP %s%s（IIS 动态 IP 限制），整体冷却 %.0fs；params=%s',
            status, ' [HTML]' if 'text/html' in content_type else '',
            RATE_LIMIT_COOLDOWN, params,
        )
        return None

    try:
        return response.json()
    except Exception:
        logger.warning('Error retrieving json data. (HTTP %s)', status, exc_info=True)
        return None


def install():
    """把补丁挂到 snooker.api.base.BaseApi 上（幂等，导入时自动执行）。"""
    global _installed
    if _installed:
        return
    from snooker.api.base import BaseApi

    BaseApi._make_request = _make_request
    BaseApi._unmarshal = _unmarshal
    _installed = True
    print(
        '[snooker_compat] 已启用: 请求间隔 %.0fs, 403 冷却 %.0fs, 超时 %.0fs'
        % (REQUEST_INTERVAL, RATE_LIMIT_COOLDOWN, REQUEST_TIMEOUT),
        flush=True,
    )


install()

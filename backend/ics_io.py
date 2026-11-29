"""ics_io.py — ICS 文件写盘的原子化与临时文件清理

问题背景（07b 复审 §3.5 / N-6）
--------------------------------
原实现用固定的 `{filepath}.tmp` 做「原子写」：uvicorn 进程与 scheduler 子进程
可能同时服务同一球员，两者对同一个 `.tmp` 交错写、再各自 `os.replace`，理论上
可能把半交错内容 rename 成正式文件；且写后没有 `fsync`，掉电时 rename 的持久性
没有保证。

本模块提供：
* `atomic_write(path, data)`：同目录唯一临时文件（`tempfile.mkstemp`）+ write +
  flush + `os.fsync` + `os.replace` + 目录 `fsync`；任何异常都会清理临时文件。
* `cleanup_stale_tmp(directory, max_age_seconds=3600)`：清理超过 1h 的 `*.tmp*`
  残留（进程被 kill 时可能留下临时文件）。
"""
from __future__ import annotations

import os
import tempfile
import time


def _fsync_dir(directory: str) -> None:
    """fsync 目录项，保证 rename 在掉电后仍然可见（尽力而为，不支持则忽略）。"""
    try:
        dir_fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(dir_fd)
    except OSError:
        pass
    finally:
        try:
            os.close(dir_fd)
        except OSError:
            pass


def atomic_write(path, data) -> str:
    """把 `data` 原子写入 `path`，返回最终路径。

    Args:
        path: 目标文件路径（父目录不存在时会创建）。
        data: bytes（也接受 str，按 UTF-8 编码）。

    Raises:
        与普通文件写入一致的异常（磁盘满、权限不足等），但不会留下残留临时文件。
    """
    if isinstance(data, str):
        data = data.encode('utf-8')
    final_path = os.path.abspath(os.fspath(path))
    directory = os.path.dirname(final_path) or os.getcwd()
    os.makedirs(directory, exist_ok=True)
    base = os.path.basename(final_path)

    fd, tmp_path = tempfile.mkstemp(prefix=f'.{base}.', suffix='.tmp', dir=directory)
    try:
        try:
            handle = os.fdopen(fd, 'wb')
        except BaseException:
            os.close(fd)
            raise
        with handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        # 与历史文件权限保持一致（原实现用 open() 写文件，通常为 0644）；
        # mkstemp 默认 0600，若不显式 chmod，静态文件会变成仅属主可读。
        try:
            os.chmod(tmp_path, 0o644)
        except OSError:
            pass
        os.replace(tmp_path, final_path)
    except BaseException:
        # 任何失败路径都清理临时文件，避免 GC 之前留下 *_*.tmp
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise

    _fsync_dir(directory)
    return final_path


def cleanup_stale_tmp(directory, max_age_seconds=3600, now=None):
    """删除 `directory` 下 mtime 超过 `max_age_seconds` 的临时文件。

    只匹配文件名里包含 `.tmp` 的普通文件（`*.tmp`、`{id}.ics.XXXX.tmp` 等），
    不会碰正式 `.ics`。

    Args:
        directory: 目标目录；不存在时直接返回 []。
        max_age_seconds: 最小残留时长（秒），默认 1 小时。
        now: 测试注入的「当前时间」epoch 秒。

    Returns:
        被删除的文件名列表。
    """
    removed = []
    now_ts = time.time() if now is None else float(now)
    try:
        names = sorted(os.listdir(directory))
    except OSError:
        return removed
    for name in names:
        if '.tmp' not in name:
            continue
        file_path = os.path.join(directory, name)
        try:
            stat = os.stat(file_path)
        except OSError:
            continue
        if not os.path.isfile(file_path):
            continue
        if now_ts - stat.st_mtime >= max_age_seconds:
            try:
                os.unlink(file_path)
            except OSError:
                continue
            removed.append(name)
    return removed


__all__ = ['atomic_write', 'cleanup_stale_tmp']

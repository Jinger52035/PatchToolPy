"""
gui/profiler.py — 轻量运行时性能埋点工具

提供两种使用方式：

1. 装饰器 @timeit
   -----------------
   from gui.profiler import timeit

   @timeit
   def _fill_name_map(table, parser):
       ...

   # 支持自定义标签和阈值（低于阈值不记录）
   @timeit(tag="table", threshold_ms=5)
   def _fill_exports(table, parser):
       ...

2. 上下文管理器 profile_block
   ---------------------------
   from gui.profiler import profile_block

   with profile_block("resizeColumns", tag="table"):
       table.resizeColumnsToContents()

输出通过 gui.app_log.log 写入 LogWindow（tag="perf" 或自定义），
同时写入 Python logging（logger name="perf"），因此也会进 logs/assetgui.log。

全局开关：
    from gui.profiler import set_enabled
    set_enabled(False)   # 关闭所有 timeit / profile_block 记录

统计摘要：
    from gui.profiler import print_summary, get_stats, reset_stats
    print_summary()      # 打印到 logger
    get_stats()          # 返回 dict: {label: {calls, total_ms, max_ms, min_ms}}
    reset_stats()        # 清零
"""

from __future__ import annotations

import functools
import logging
import time
import threading
from contextlib import contextmanager
from typing import Callable, Optional

logger = logging.getLogger("perf")
# Keep perf log entries out of the RotatingFileHandler (which does an
# os.stat() on every emit — very slow on network drives).  Perf output
# goes to the in-app LogWindow via app_log.log(), not to the log file.
logger.propagate = False

# ── 全局开关 ──────────────────────────────────────────────────────────
_enabled = True
_lock = threading.Lock()

# ── 累计统计表 {label: [calls, total_ms, max_ms, min_ms]} ─────────────
_stats: dict[str, list] = {}


def set_enabled(value: bool) -> None:
    global _enabled
    _enabled = value


def reset_stats() -> None:
    with _lock:
        _stats.clear()


def get_stats() -> dict[str, dict]:
    with _lock:
        return {
            label: {
                "calls":    s[0],
                "total_ms": round(s[1], 2),
                "avg_ms":   round(s[1] / s[0], 2) if s[0] else 0,
                "max_ms":   round(s[2], 2),
                "min_ms":   round(s[3], 2),
            }
            for label, s in _stats.items()
        }


def print_summary(top_n: int = 20) -> None:
    """把累计统计按 total_ms 降序打印到 logger 和 app_log。"""
    stats = get_stats()
    if not stats:
        logger.info("[perf summary] 暂无数据")
        return
    rows = sorted(stats.items(), key=lambda x: x[1]["total_ms"], reverse=True)[:top_n]
    lines = ["[perf summary] ── top {} by total_ms ──".format(len(rows))]
    lines.append(f"  {'函数/块':<45} {'calls':>6}  {'total':>8}  {'avg':>8}  {'max':>8}  {'min':>8}")
    lines.append("  " + "-" * 90)
    for label, s in rows:
        lines.append(
            f"  {label:<45} {s['calls']:>6}  "
            f"{s['total_ms']:>7.1f}ms  {s['avg_ms']:>7.1f}ms  "
            f"{s['max_ms']:>7.1f}ms  {s['min_ms']:>7.1f}ms"
        )
    text = "\n".join(lines)
    logger.info(text)
    try:
        from app.uasset.app_log import log as _log
        for line in lines:
            _log("perf", line)
    except Exception:
        pass


# ── 内部：记录一次计时 ────────────────────────────────────────────────

def _record(label: str, elapsed_ms: float, tag: str, threshold_ms: float) -> None:
    # 累计统计（始终记录，忽略 threshold）
    with _lock:
        if label not in _stats:
            _stats[label] = [0, 0.0, 0.0, float("inf")]
        s = _stats[label]
        s[0] += 1
        s[1] += elapsed_ms
        if elapsed_ms > s[2]:
            s[2] = elapsed_ms
        if elapsed_ms < s[3]:
            s[3] = elapsed_ms

    # 超阈值才输出日志
    if elapsed_ms < threshold_ms:
        return

    msg = f"{label}  {elapsed_ms:.1f}ms"
    logger.debug(msg)
    try:
        from app.uasset.app_log import log as _log
        _log(tag, msg)
    except Exception:
        pass


# ── 装饰器 @timeit ────────────────────────────────────────────────────

def timeit(
    func: Optional[Callable] = None,
    *,
    tag: str = "perf",
    threshold_ms: float = 0.0,
    label: Optional[str] = None,
):
    """
    @timeit
    @timeit(tag="table", threshold_ms=10)
    """
    def decorator(fn: Callable) -> Callable:
        _label = label or f"{fn.__module__}.{fn.__qualname__}"

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            if not _enabled:
                return fn(*args, **kwargs)
            t0 = time.perf_counter()
            try:
                return fn(*args, **kwargs)
            finally:
                elapsed_ms = (time.perf_counter() - t0) * 1000
                _record(_label, elapsed_ms, tag, threshold_ms)

        return wrapper

    if func is not None:
        # 无参数直接用：@timeit
        return decorator(func)
    # 有参数：@timeit(...) 返回 decorator
    return decorator


# ── 上下文管理器 profile_block ────────────────────────────────────────

@contextmanager
def profile_block(name: str, tag: str = "perf", threshold_ms: float = 0.0):
    """
    with profile_block("resizeColumns", tag="table", threshold_ms=5):
        table.resizeColumnsToContents()
    """
    if not _enabled:
        yield
        return
    t0 = time.perf_counter()
    try:
        yield
    finally:
        elapsed_ms = (time.perf_counter() - t0) * 1000
        _record(name, elapsed_ms, tag, threshold_ms)

from __future__ import annotations

import asyncio
import inspect
import threading
from collections.abc import Awaitable, Callable


_bot_health_check_fn: Callable[..., Awaitable[None]] | None = None
_bot_loop: asyncio.AbstractEventLoop | None = None
_bot_wake_event: threading.Event | None = None


def register_bot_health_check(
    loop: asyncio.AbstractEventLoop | None,
    health_check: Callable[..., Awaitable[None]],
) -> None:
    global _bot_health_check_fn, _bot_loop
    _bot_loop = loop
    _bot_health_check_fn = health_check


def register_bot_wake_event(wake_event: threading.Event | None) -> None:
    """注册用于唤醒正在初始化退避/等待联网的 Telegram Bot 的线程事件。"""
    global _bot_wake_event
    _bot_wake_event = wake_event


def trigger_bot_health_check(network_restored: bool = False) -> None:
    if network_restored and _bot_wake_event is not None:
        _bot_wake_event.set()
    if _bot_loop and _bot_health_check_fn and not _bot_loop.is_closed():
        try:
            sig = inspect.signature(_bot_health_check_fn)
            if "force_wake" in sig.parameters:
                coro = _bot_health_check_fn(force_wake=network_restored)
            else:
                coro = _bot_health_check_fn()
            asyncio.run_coroutine_threadsafe(coro, _bot_loop)
        except Exception:
            pass

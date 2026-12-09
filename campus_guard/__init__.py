"""Side-effect-free public API for AutoCampusNet (internal package name: campus_guard).

采用 PEP 562 按需懒加载，避免独立 UI 子进程启动时连带导入 requests 等后台模块。
"""

from __future__ import annotations

from typing import Any

from .version import APP_VERSION

__version__ = APP_VERSION

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "build_auth_params": (".auth", "build_auth_params"),
    "parse_drcom_response": (".auth", "parse_drcom_response"),
    "Config": (".models", "Config"),
    "GuardState": (".models", "GuardState"),
    "is_authorized": (".security", "is_authorized"),
    "get_tray_color": (".tray", "get_tray_color"),
}


def __getattr__(name: str) -> Any:
    spec = _LAZY_EXPORTS.get(name)
    if spec is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = spec
    import importlib

    mod = importlib.import_module(module_name, __name__)
    val = getattr(mod, attr_name)
    globals()[name] = val
    return val


__all__ = [
    "APP_VERSION",
    "Config",
    "GuardState",
    "__version__",
    "build_auth_params",
    "get_tray_color",
    "is_authorized",
    "parse_drcom_response",
]

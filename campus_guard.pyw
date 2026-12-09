#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AutoCampusNet 主启动入口。

针对 --ui-window 独立控制中心子进程走极速轻量化路径，
跳过 telegram/httpx/cryptography/psutil/requests 等后台重型依赖导入，大幅压缩冷启动耗时。
"""

import sys


def _entry() -> None:
    argv = sys.argv[1:]
    if "--ui-window" in argv:
        from campus_guard.ui import run_ui_child_entrypoint

        run_ui_child_entrypoint(argv)
        return

    from campus_guard.runtime import main

    main()


if __name__ == "__main__":
    _entry()

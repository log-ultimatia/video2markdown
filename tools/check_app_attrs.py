#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
check_app_attrs.py —— 静态检查 app.py 里"用了但从没赋值"的 self 属性

## 为什么需要

真实事故（v1.0.0 发布版里就有）：

    AttributeError: 'App' object has no attribute 'env_btn'

起因是重构按钮栏时把 `self.env_btn = ...` 改成了循环里直接 `pack()`，
但 `start()` / `_on_done()` 仍然在用它禁用/恢复按钮 —— 一点「开始生成」就崩。

同一次还发现了 `self.proxy_state`（点「检测」会崩）。

**为什么测试没抓到**：之前的验证只检查"界面能不能建起来"和 CLI 能不能跑，
从来没走过 `start()` 这条路径。而 GUI 需要显示环境，CI 跑不了。

所以用静态检查兜住这一类：
  · 代码里出现 `self.xxx`（读）
  · 但从没出现 `self.xxx =`（写）或 `def xxx(self)`（方法）
  · 也没有在 `__init__` 里声明

这类代码 100% 会在运行时抛 AttributeError，静态就能抓，不需要跑起来。

用法：
    python tools/check_app_attrs.py

退出码：0 = 干净，1 = 有可疑属性
"""

from __future__ import annotations

import ast
import pathlib
import sys

# Windows 的英文版控制台（以及 GitHub Actions 的 Windows runner）默认 cp1252，
# print() 中文会直接 UnicodeEncodeError 崩溃 —— 实测 make_gpu_addon.py 在 CI
# 就是在第一行 print("源目录：...") 挂掉的。
# 保留控制台编码，只把编不出来的字符替换掉，保证脚本不会因为"打日志"而死。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except Exception:
        pass


# 允许的例外：这些属性由 tkinter / 外部注入，或者名字来自基类
ALLOW = {
    "root",          # 外部传入
    "tk", "ttk",     # 误报（self.tk 是 Tk 内部属性）
}


def collect(tree: ast.AST) -> tuple[set[str], set[str]]:
    """返回 (读过的属性, 写过的属性/方法)。"""
    reads: set[str] = set()
    writes: set[str] = set()

    for node in ast.walk(tree):
        # self.xxx = ...
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (isinstance(target, ast.Attribute)
                        and isinstance(target.value, ast.Name)
                        and target.value.id == "self"):
                    writes.add(target.attr)
        # self.xxx: int = ...
        elif isinstance(node, ast.AnnAssign):
            t = node.target
            if (isinstance(t, ast.Attribute)
                    and isinstance(t.value, ast.Name)
                    and t.value.id == "self"):
                writes.add(t.attr)
        # def xxx(self):  -> 方法也是合法属性
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            writes.add(node.name)
        # 读：self.xxx，且不是赋值目标的左侧
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id == "self":
                reads.add(node.attr)

    return reads, writes


def main() -> int:
    root = pathlib.Path(__file__).resolve().parent.parent
    target = root / "app.py"
    if not target.exists():
        print(f"找不到 {target}")
        return 1

    tree = ast.parse(target.read_text(encoding="utf-8"), filename=str(target))
    reads, writes = collect(tree)

    missing = sorted(reads - writes - ALLOW)
    if not missing:
        print(f"app.py：{len(reads)} 个 self 属性全部有赋值/定义 ✓")
        return 0

    print(f"app.py：发现 {len(missing)} 个『读了但从没赋值』的属性：")
    for name in missing:
        print(f"  - self.{name}")
    print()
    print("这类属性在运行到那一行时必然抛 AttributeError。")
    print("（如果是有意留空、由外部注入，请加进本文件的 ALLOW 集合）")
    return 1


if __name__ == "__main__":
    sys.exit(main())

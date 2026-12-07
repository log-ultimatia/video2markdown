#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
make_gpu_addon.py —— 构建 GPU 加速附加包

## 这个包是什么

主包（video2markdown-windows-x64.zip）**故意不包含 CUDA 运行库** ——
cublas + cudnn 有 2GB，而只有 NVIDIA 显卡用户才需要，塞进主包会让所有人多下 1.3GB。

所以单独出一个附加包：用户解压到**和 exe 同一个文件夹**，程序旁边多出
一个 `nvidia\\` 目录，`pipeline._cuda_libs_present()` 就会把它加进 DLL 搜索路径
（这条逻辑在 pipeline.py 里显式写了 DATA_DIR / "nvidia"）。

## 打进去哪些文件

nvidia/<模块>/bin/*.dll —— 只要 DLL。
wheel 里还有 include/、lib/、*.dist-info 等，对运行时没用，打进去只是白占体积。

## 用法

    # 本机（venv 里已装 nvidia-* 时）
    python packaging/make_gpu_addon.py

    # CI
    pip install nvidia-cublas-cu12 nvidia-cudnn-cu12
    python packaging/make_gpu_addon.py

产物：packaging/video2markdown-gpu-addon.zip
"""

from __future__ import annotations

import shutil
import site
import sys
import zipfile
from pathlib import Path

# Windows 的英文版控制台（以及 GitHub Actions 的 Windows runner）默认 cp1252，
# print() 中文会直接 UnicodeEncodeError 崩溃 —— 实测 make_gpu_addon.py 在 CI
# 就是在第一行 print("源目录：...") 挂掉的。
# 保留控制台编码，只把编不出来的字符替换掉，保证脚本不会因为"打日志"而死。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except Exception:
        pass


LAB = Path(__file__).resolve().parent.parent
STAGE = LAB / "packaging" / "_gpu_stage"
OUT = LAB / "packaging" / "video2markdown-gpu-addon.zip"

# 这三个模块够用：cublas（矩阵乘）、cudnn（卷积）、cuda_nvrtc（运行时编译）
MODULES = ("cublas", "cudnn", "cuda_nvrtc")


def nvidia_root() -> Path | None:
    """
    找到 nvidia 目录。兼容 venv / 系统 Python / GitHub Actions。

    优先用 importlib 的 find_spec —— 它按【真实的导入解析规则】找，
    比猜 site-packages 路径可靠（CI 上 pip 装到哪里、是不是 venv、
    PYTHONPATH 有没有介入，都不用手动考虑）。
    """
    # 方案 1：让 Python 自己解析 nvidia 包的位置
    try:
        import importlib.util
        spec = importlib.util.find_spec("nvidia")
        if spec is not None:
            locs = list(spec.submodule_search_locations or [])
            if spec.origin and spec.origin != "namespace":
                locs.append(str(Path(spec.origin).parent))
            for loc in locs:
                cand = Path(loc)
                if (cand / "cublas").is_dir() or any(cand.glob("*/bin")):
                    return cand
                if cand.is_dir() and cand.name == "nvidia":
                    return cand
    except Exception as exc:
        print(f"  [诊断] find_spec 失败：{type(exc).__name__}: {exc}")

    # 方案 2：常见的 site-packages 位置
    candidates = []
    try:
        candidates += [Path(x) / "nvidia" for x in site.getsitepackages()]
    except Exception as exc:
        print(f"  [诊断] getsitepackages 失败：{exc}")
    try:
        candidates.append(Path(site.getusersitepackages()) / "nvidia")
    except Exception:
        pass
    candidates += [Path(x) / "nvidia" for x in sys.path if x]

    for cand in candidates:
        if cand.is_dir():
            return cand

    # 都找不到：把现场打出来，方便排查（CI 上只能靠日志）
    print("  [诊断] 找不到 nvidia 目录。现场信息：")
    print(f"    python      : {sys.executable}")
    print(f"    sys.path 前5 : {sys.path[:5]}")
    try:
        print(f"    site-packages: {site.getsitepackages()}")
    except Exception:
        pass
    return None


def main() -> int:
    root = nvidia_root()
    if root is None:
        print("找不到 nvidia 包。先执行：")
        print('  pip install nvidia-cublas-cu12 nvidia-cudnn-cu12')
        return 1

    print(f"源目录：{root}")
    shutil.rmtree(STAGE, ignore_errors=True)

    total = 0
    for mod in MODULES:
        bin_dir = root / mod / "bin"
        if not bin_dir.is_dir():
            print(f"  [跳过] {mod}：没有 bin 目录")
            continue
        dst = STAGE / "nvidia" / mod / "bin"
        dst.mkdir(parents=True, exist_ok=True)
        count = 0
        for dll in sorted(bin_dir.glob("*.dll")):
            shutil.copy2(dll, dst / dll.name)
            count += 1
            total += dll.stat().st_size
        print(f"  {mod:<12} {count:>3} 个 dll")

    if total == 0:
        print("没有找到任何 DLL，放弃")
        return 1
    print(f"  合计 {total / 1024 / 1024:.0f} MB")

    OUT.unlink(missing_ok=True)
    print(f"压缩中 → {OUT.name}")
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for path in STAGE.rglob("*"):
            if path.is_file():
                zf.write(path, path.relative_to(STAGE).as_posix())

    shutil.rmtree(STAGE, ignore_errors=True)
    print(f"完成：{OUT}  {OUT.stat().st_size / 1024 / 1024:.0f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Ctrl+C のテストで動かす、並列の描画（test_ctrl_c.py が別のプロセスで動かす）: python ctrlc_render.py <中間データ> <出力>"""
from __future__ import annotations

import sys
from pathlib import Path

from explainer_reel_kit.interactive.render import Project, render
from explainer_reel_kit.interrupt import exit_interrupted


def main() -> int:
    try:
        render(Project.from_dir(Path(sys.argv[1])), Path(sys.argv[2]), jobs=2, log=lambda s: print(s, flush=True))
    except KeyboardInterrupt:
        print("Ctrl+C", flush=True)
        return exit_interrupted()
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())

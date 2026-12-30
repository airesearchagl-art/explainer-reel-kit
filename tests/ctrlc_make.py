"""Ctrl+C のテストで動かす ``erkit make``（説明図と音声は偽物。test_ctrl_c.py が別のプロセスで動かす）。

    python ctrlc_make.py <voice / browser / none> <erkit make の引数…>

- voice: 撮影も偽物。ナレーションを 2 つ合成した後、「READY」と表示して待つ（Ctrl+C が来るまで）
- browser: 撮影は本物のブラウザ
- none: 撮影も偽物。最後（.pptx）まで作る
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "deck"), str(HERE / "narration")]

from narration_fakes import FakeTTS, Voice  # noqa: E402
from test_make import FakeMedia  # noqa: E402

from explainer_reel_kit.reel import cli  # noqa: E402
from explainer_reel_kit.reel.make import Hooks  # noqa: E402


def wait_for_ctrl_c() -> None:
    print("READY", flush=True)
    time.sleep(60)
    raise SystemExit("Ctrl+C が届きませんでした")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    stop_at, argv = sys.argv[1], sys.argv[2:]
    media = FakeMedia()

    class Engine(FakeTTS):
        made = 0

        def voices(self):
            return [*super().voices(), Voice(777, "Other", "uuid-other", "ノーマル")]   # --speaker で選ぶ、別の声

        def synthesize(self, *a, **kw):
            if stop_at == "voice" and Engine.made == 2:   # 2 つ合成した後、3 つ目の途中で止める
                wait_for_ctrl_c()
            Engine.made += 1
            print(f"synthesize {Engine.made}", flush=True)
            return super().synthesize(*a, **kw)

    hooks = Hooks(capture=None if stop_at == "browser" else media.capture, diagram=media.diagram, engine=Engine(),
                  checks=lambda m, s: [])
    return cli.main(argv, hooks=hooks, platform="linux")   # どの OS でも .pptx まで（PowerPoint・ffmpeg を使わない）


if __name__ == "__main__":
    raise SystemExit(main())

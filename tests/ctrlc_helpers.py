"""本物の Ctrl+C を、動いている erkit に送る（Linux・macOS・Windows）。

端末の Ctrl+C は、その端末（コンソール）につながるプロセスすべてに届く。テストでも同じにするため、
Windows では画面の出ない新しいコンソールの中で中継ぎ（このファイル）と erkit を動かし、そのコンソール全体に
CTRL_C_EVENT を送る。ほかの OS では新しいセッションで動かし、そのプロセスグループ全体に SIGINT を送る。
テストを動かしている側のコンソールには届かない。
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
READY_SEC = 90.0    # 合図の文字が出るまで（ブラウザの起動を含む）
STOP_SEC = 40.0     # Ctrl+C から終わるまで


@dataclass
class Interrupted:
    returncode: int
    output: str        # 標準出力とエラー出力（出た順）
    stop_sec: float    # Ctrl+C から終わるまで


def _wait_text(proc: subprocess.Popen, out: Path, text: str) -> None:
    deadline = time.monotonic() + READY_SEC
    while time.monotonic() < deadline:
        if text in out.read_text(encoding="utf-8", errors="replace"):
            return
        if proc.poll() is not None:
            break
        time.sleep(0.05)
    raise RuntimeError(f"合図「{text}」が出ませんでした（終了コード {proc.poll()}）:\n"
                       + out.read_text(encoding="utf-8", errors="replace"))


def _drive(argv: list[str], out: Path, ready: str, delay: float, presses: int) -> tuple[int, float]:
    """argv を動かし、出力に ready が出たら Ctrl+C を presses 回（0.2 秒おき）送り、終わるのを待つ。"""
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    with open(out, "wb") as f:
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, env=env,
                                start_new_session=sys.platform != "win32")
        try:
            _wait_text(proc, out, ready)
            time.sleep(delay)
            t0 = time.monotonic()
            for i in range(presses):
                if i:
                    time.sleep(0.2)
                    if proc.poll() is not None:
                        break
                if sys.platform == "win32":
                    os.kill(0, signal.CTRL_C_EVENT)      # このコンソールにつながるすべて（中継ぎは無視する）
                else:
                    os.killpg(proc.pid, signal.SIGINT)
            return proc.wait(STOP_SEC), time.monotonic() - t0
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


def interrupt(argv: list[str], out: Path, ready: str, *, delay: float = 0.3, presses: int = 1) -> Interrupted:
    """``python <argv>`` を動かし、出力に ready が出た少し後に Ctrl+C を送って、終わり方を返す。"""
    cmd = [sys.executable, *map(str, argv)]
    if sys.platform != "win32":
        code, sec = _drive(cmd, out, ready, delay, presses)
    else:
        relay = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(out), ready, str(delay),
                                str(presses), *cmd],
                               creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=READY_SEC + STOP_SEC + 30)
        if relay.returncode != 0:
            raise RuntimeError(f"中継ぎが失敗しました（{relay.returncode}）:\n{relay.stdout}{relay.stderr}")
        got = relay.stdout.split()
        code, sec = int(got[-2]), float(got[-1])
    return Interrupted(code, out.read_text(encoding="utf-8", errors="replace"), sec)


def _relay_main() -> int:
    """Windows の中継ぎ: 新しいコンソールの中で erkit を動かし、そのコンソールに Ctrl+C を送る。"""
    import ctypes

    ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)   # Ctrl+C を無視する設定を、子に引き継がせない
    signal.signal(signal.SIGINT, lambda *a: None)               # 中継ぎ自身は止まらない
    out, ready, delay, presses, *cmd = sys.argv[1:]
    code, sec = _drive(cmd, Path(out), ready, float(delay), int(presses))
    print(code, round(sec, 2))
    return 0


if __name__ == "__main__":
    raise SystemExit(_relay_main())

"""Ctrl+C（KeyboardInterrupt）で止めたときの、キット共通の扱い。

Ctrl+C は、同じ端末につながるプロセスすべて（ブラウザ・ffmpeg なども）に届く。子の側が先に終わると、片付けの途中で
別の例外（「接続が切れた」など）が起き、止めた理由が隠れることがある。``from_interrupt`` は例外の元をたどって、
Ctrl+C が始まりかどうかを見分ける。
"""
from __future__ import annotations

import contextlib
import signal
import threading
from typing import Iterator

EXIT_INTERRUPTED = 130   # 人が Ctrl+C で止めた（128 + SIGINT。Windows でも同じ値を返す）
MESSAGE = "中断しました（Ctrl+C）"


def from_interrupt(e: BaseException | None) -> bool:
    """Ctrl+C が元の例外か（片付けの途中で起きた別の例外も、元をたどって見分ける）。"""
    todo, seen = [e], set()
    while todo:
        x = todo.pop()
        if x is None or id(x) in seen:
            continue
        if isinstance(x, KeyboardInterrupt):
            return True
        seen.add(id(x))
        todo += [x.__cause__, x.__context__]
    return False


@contextlib.contextmanager
def hold_interrupt(drop: bool = False) -> Iterator[None]:
    """この間に届いた Ctrl+C を後回しにする（記録を書く途中で止まって、記録が食い違うのを防ぐ。短い処理だけに使う）。

    終わったら KeyboardInterrupt を起こす。``drop=True`` なら起こさない（すでに止める途中のとき。Ctrl+C の 2 度押し）。
    主スレッドでなければ何もしない（Ctrl+C は主スレッドにしか届かない）。
    """
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    got: list[int] = []
    old = signal.signal(signal.SIGINT, lambda *_: got.append(1))
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, signal.default_int_handler if old is None else old)
    if got and not drop:
        raise KeyboardInterrupt


def exit_interrupted() -> int:
    """Ctrl+C で止めたコマンドの終わり。このあと届く Ctrl+C（2 度押し）は無視し、終了コードを必ず 130 にする。"""
    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    return EXIT_INTERRUPTED


__all__ = ["EXIT_INTERRUPTED", "MESSAGE", "exit_interrupted", "from_interrupt", "hold_interrupt"]

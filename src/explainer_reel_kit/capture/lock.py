"""撮影素材のフォルダのロック（同じ台本を同時に作るときのぶつかりを、止めて知らせる）。

`erkit make` と `erkit capture` は、撮影素材のフォルダ（`<撮影素材のルート>/web/<reel id>`）を使う間、
そのフォルダに `LOCK_NAME` を置く（プロセスの番号・始めた時刻・PC の名前・コマンド）。

- 別の erkit が使っている（持ち主のプロセスが動いている）ときは `CapturesBusy`（終了コード 2）
- 持ち主のプロセスがもう無いロック（強制終了などで残ったもの）は、警告を出して引き継ぐ
- 別の PC の名前のロック（ネットワークの場所のフォルダ）は、持ち主を確かめられないので、使っているものとして止める
- 終わったら（失敗・中断でも）外す。外すのは自分が置いたロックだけ
"""
from __future__ import annotations

import json
import os
import socket
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator

LOCK_NAME = ".erkit-captures.lock"


class CapturesBusy(Exception):
    """撮影素材のフォルダを、別の erkit が使っている（始められない。終了コード 2）。"""

    exit_code = 2


def busy_message(folder: Path, owner: dict) -> str:
    who = f"プロセス {owner.get('pid')}、{owner.get('started_at', '始めた時刻は不明')} から"
    if owner.get("host") and owner.get("host") != _host():
        who += f"、PC {owner.get('host')}"
    return (f"同じ台本の撮影素材を、別の erkit が使っています（{folder}。{who}）。"
            "終わってから作り直すか、--captures-root で別のフォルダを指定してください")


def _host() -> str:
    try:
        return socket.gethostname()
    except OSError:
        return ""


def pid_alive(pid: int) -> bool:
    """そのプロセスが動いているか（Windows では OpenProcess。os.kill(pid, 0) はプロセスを止めてしまうため使わない）。"""
    if not isinstance(pid, int) or pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        handle = kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5   # ERROR_ACCESS_DENIED: 動いているが、開けない
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == 259   # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def read_lock(path: Path) -> dict | None:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


@dataclass
class CapturesLock:
    folder: Path
    info: dict
    taken_over: dict | None = None   # 引き継いだ、持ち主のいないロックの中身

    @property
    def path(self) -> Path:
        return self.folder / LOCK_NAME

    def release(self) -> None:
        """自分が置いたロックだけ外す（中身のプロセスの番号と始めた時刻が同じとき）。"""
        now = read_lock(self.path)
        if now is not None and (now.get("pid"), now.get("started_at")) != (self.info["pid"], self.info["started_at"]):
            return
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass


def acquire(folder: Path, command: str = "erkit", *, alive: Callable[[int], bool] = pid_alive,
            warn: Callable[[str], None] | None = None) -> CapturesLock:
    """ロックを置く。別の erkit が使っていれば CapturesBusy。持ち主のいないロックは引き継ぐ（warn に知らせる）。"""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / LOCK_NAME
    info = {"pid": os.getpid(), "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "host": _host(),
            "command": command}
    taken = None
    for _ in range(3):
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            owner = read_lock(path)
            if owner is None:
                # 書きかけ（別の erkit が置いた直後）か、壊れたロック。少し待って読み直す
                time.sleep(0.2)
                owner = read_lock(path)
            if owner is not None:
                same_host = not owner.get("host") or owner.get("host") == info["host"]
                if not same_host or alive(owner.get("pid")):
                    raise CapturesBusy(busy_message(folder, owner))
            taken = owner or {"pid": None, "started_at": "不明"}
            msg = (f"撮影素材のフォルダに、持ち主のいないロックがありました（{path}。プロセス {taken.get('pid')}、"
                   f"{taken.get('started_at')} から）。前の erkit が途中で止まったものとみなして引き継ぎます")
            if warn:
                warn(msg)
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(info, f, ensure_ascii=False)
        return CapturesLock(folder, info, taken)
    raise CapturesBusy(busy_message(folder, read_lock(path) or {}))


@contextmanager
def captures_lock(folder: Path, command: str = "erkit", *, alive: Callable[[int], bool] = pid_alive,
                  warn: Callable[[str], None] | None = None) -> Iterator[CapturesLock]:
    lock = acquire(folder, command, alive=alive, warn=warn)
    try:
        yield lock
    finally:
        lock.release()


__all__ = ["LOCK_NAME", "CapturesBusy", "CapturesLock", "acquire", "busy_message", "captures_lock", "pid_alive",
           "read_lock"]

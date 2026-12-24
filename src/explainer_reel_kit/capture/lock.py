"""撮影素材のフォルダのロック（同じ台本を同時に作るときのぶつかりを、止めて知らせる）。

`erkit make` と `erkit capture` は、撮影素材のフォルダ（`<撮影素材のルート>/web/<reel id>`）を使う間、
そのフォルダに `LOCK_NAME` を置く（プロセスの番号・始めた時刻・PC の名前・コマンド）。

- 別の erkit が使っている（持ち主のプロセスが動いている）ときは `CapturesBusy`（終了コード 2）
- 持ち主のプロセスがもう無いロック（強制終了などで残ったもの）は、警告を出して引き継ぐ
- 別の PC の名前のロック（ネットワークの場所のフォルダ）は、持ち主を確かめられないので、使っているものとして止める
- 終わったら（失敗・中断でも）外す。外すのは自分が置いたロックだけ
- ロックを置く・引き継ぐ手続き（読む → 確かめる → 消す → 置く）は、`GUARD_NAME` に OS のロック
  （Windows は msvcrt.locking、ほかは fcntl.flock）をかけている間だけ行う。同時に引き継いでも、持つのは 1 つだけ。
  OS のロックはプロセスが落ちれば OS が外すので残らない（`GUARD_NAME` のファイル自体は空のまま残してよい）
- プロセスの番号の使い回し: 番号のプロセスが動いていても、そのプロセスの始まった時刻がロックを置いた時刻より後なら、
  持ち主のいないロックとみなす（Windows は GetProcessTimes、Linux は /proc。確かめられない OS では動いているものとして止める）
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
GUARD_NAME = ".erkit-captures.lock.guard"   # ロックの手続きを 1 つずつにするための OS のロック
GUARD_WAIT_SEC = 10.0      # 手続きの順番を待つ長さ（手続きは一瞬なので、待ち切れなければ止める）
UNLINK_TRIES = 10          # ロックを消せない（Windows で別のプロセスが読んでいる: WinError 32）ときのやり直し
START_SLACK_SEC = 2.0      # プロセスの始まった時刻と、ロックの時刻の比べの余裕


class CapturesBusy(Exception):
    """撮影素材のフォルダを、別の erkit が使っている（始められない。終了コード 2）。"""

    exit_code = 2


def busy_message(folder: Path, owner: dict) -> str:
    who = f"プロセス {owner.get('pid')}、{owner.get('started_at', '始めた時刻は不明')} から"
    other_pc = bool(owner.get("host")) and owner.get("host") != _host()
    if other_pc:
        who += f"、PC {owner.get('host')}"
    msg = (f"同じ台本の撮影素材を、別の erkit が使っています（{folder}。{who}）。"
           "終わってから作り直すか、--captures-root で別のフォルダを指定してください")
    if other_pc:
        msg += (f"。別の PC のロックは引き継ぎません。PC {owner.get('host')} の erkit が動いていなければ、"
                f"ロックのファイル {Path(folder) / LOCK_NAME} を消してから作り直してください")
    return msg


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


def process_start_time(pid: int) -> float | None:
    """プロセスの始まった時刻（エポック秒）。分からなければ None。"""
    if not isinstance(pid, int) or pid <= 0:
        return None
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.OpenProcess.restype = wintypes.HANDLE
            handle = kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return None
            try:
                times = [wintypes.FILETIME() for _ in range(4)]
                if not kernel32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
                    return None
                ft = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime   # 100 ns、1601-01-01 から
                return ft / 1e7 - 11644473600.0
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return None
    try:   # Linux
        stat = Path(f"/proc/{pid}/stat").read_text()
        start_ticks = int(stat.rsplit(")", 1)[1].split()[19])
        btime = next(int(ln.split()[1]) for ln in Path("/proc/stat").read_text().splitlines()
                     if ln.startswith("btime "))
        return btime + start_ticks / os.sysconf("SC_CLK_TCK")
    except Exception:
        return None


def owner_running(owner: dict, *, alive: Callable[[int], bool] = pid_alive,
                  started: Callable[[int], float | None] = process_start_time) -> bool:
    """ロックの持ち主が、まだ動いているか（番号が使い回された別のプロセスなら False）。"""
    pid = owner.get("pid")
    if not alive(pid):
        return False
    at = owner.get("started_epoch")
    if isinstance(at, (int, float)):
        begun = started(pid)
        if begun is not None and begun > at + START_SLACK_SEC:
            return False   # ロックを置いた後に始まったプロセス: 番号の使い回し
    return True


def _unlink(path: Path) -> bool:
    """消す。無ければ True。ほかのプロセスが開いていて消せない（PermissionError）ときは少し待ってやり直し、だめなら False。"""
    for i in range(UNLINK_TRIES):
        try:
            path.unlink()
            return True
        except FileNotFoundError:
            return True
        except PermissionError:
            time.sleep(0.05 * (i + 1))
    return False


@contextmanager
def _guard(folder: Path, wait: float = GUARD_WAIT_SEC) -> Iterator[bool]:
    """ロックの手続きの順番（OS のロック）。取れれば True、待ち切れなければ False。"""
    path = folder / GUARD_NAME
    f = open(path, "a+b")
    got = False
    try:
        deadline = time.monotonic() + wait
        while True:
            try:
                if sys.platform == "win32":
                    import msvcrt

                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                got = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.02)
        yield got
    finally:
        if got:
            try:
                if sys.platform == "win32":
                    import msvcrt

                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        f.close()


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
    warn: Callable[[str], None] | None = None   # 外せなかったときに知らせる先

    @property
    def path(self) -> Path:
        return self.folder / LOCK_NAME

    def release(self) -> None:
        """自分が置いたロックだけ外す（中身のプロセスの番号と始めた時刻が同じとき）。"""
        with _guard(self.folder) as got:
            now = read_lock(self.path)
            if now is not None and (now.get("pid"), now.get("started_at")) != (self.info["pid"],
                                                                                self.info["started_at"]):
                return
            if got and _unlink(self.path):
                return
        msg = (f"撮影素材のフォルダのロックを外せませんでした（{self.path}）。"
               "次の実行が、持ち主のいないロックとして引き継ぎます")
        if self.warn:
            self.warn(msg)
        else:
            print(f"WARN {msg}", file=sys.stderr)


def acquire(folder: Path, command: str = "erkit", *, alive: Callable[[int], bool] = pid_alive,
            started: Callable[[int], float | None] = process_start_time,
            warn: Callable[[str], None] | None = None) -> CapturesLock:
    """ロックを置く。別の erkit が使っていれば CapturesBusy。持ち主のいないロックは引き継ぐ（warn に知らせる）。

    手続きは `_guard`（OS のロック）の中だけで行うので、同時に何人が引き継ごうとしても、ロックを持つのは 1 つだけ。
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / LOCK_NAME
    info = {"pid": os.getpid(), "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "started_epoch": time.time(),
            "host": _host(), "command": command}
    with _guard(folder) as got:
        if not got:
            raise CapturesBusy(busy_message(folder, read_lock(path) or {}))
        taken = None
        if path.exists():
            owner = read_lock(path)
            if owner is not None:
                same_host = not owner.get("host") or owner.get("host") == info["host"]
                if not same_host or owner_running(owner, alive=alive, started=started):
                    raise CapturesBusy(busy_message(folder, owner))
            taken = owner or {"pid": None, "started_at": "不明"}
            if not _unlink(path):
                raise CapturesBusy(busy_message(folder, taken))
            if warn:
                warn(f"撮影素材のフォルダに、持ち主のいないロックがありました（{path}。プロセス {taken.get('pid')}、"
                     f"{taken.get('started_at')} から）。前の erkit が途中で止まったものとみなして引き継ぎます")
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:   # 手続きの外で置かれた（ふつうは起きない）
            raise CapturesBusy(busy_message(folder, read_lock(path) or {})) from None
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(info, f, ensure_ascii=False)
        return CapturesLock(folder, info, taken, warn)


@contextmanager
def captures_lock(folder: Path, command: str = "erkit", *, alive: Callable[[int], bool] = pid_alive,
                  warn: Callable[[str], None] | None = None) -> Iterator[CapturesLock]:
    lock = acquire(folder, command, alive=alive, warn=warn)
    try:
        yield lock
    finally:
        lock.release()


__all__ = ["GUARD_NAME", "LOCK_NAME", "CapturesBusy", "CapturesLock", "acquire", "busy_message", "captures_lock",
           "owner_running", "pid_alive", "process_start_time", "read_lock"]

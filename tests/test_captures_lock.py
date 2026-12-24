"""撮影素材のフォルダのロック（KA-13）: 同じ台本を同時に作ると、2 つ目は撮影の段に入る前に止まる。"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

import pytest

from test_make_interactive import QUIET, FakeMedia, _copy_sample, _hooks, _opts, _run_json
from interactive_helpers import SentenceEngine

from explainer_reel_kit.capture import lock as lk
from explainer_reel_kit.config import KitConfig
from explainer_reel_kit.reel.make import MakeError, make


def _snapshot(d: Path) -> dict[str, str]:
    return {str(p.relative_to(d)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(d.rglob("*")) if p.is_file()} if d.exists() else {}


# ------------------------------------------------------------------ ロックそのもの

def test_second_acquire_is_refused_while_the_owner_runs(tmp_path):
    first = lk.acquire(tmp_path / "cap", "erkit make")
    data = json.loads((tmp_path / "cap" / lk.LOCK_NAME).read_text(encoding="utf-8"))
    assert data["pid"] == os.getpid() and data["started_at"] and data["command"] == "erkit make"
    with pytest.raises(lk.CapturesBusy) as e:
        lk.acquire(tmp_path / "cap")
    msg = str(e.value)
    assert e.value.exit_code == 2 and "別の erkit が使っています" in msg and "--captures-root" in msg
    first.release()
    assert not (tmp_path / "cap" / lk.LOCK_NAME).exists()
    lk.acquire(tmp_path / "cap").release()


def test_stale_lock_is_taken_over_with_a_warning(tmp_path):
    folder = tmp_path / "cap"
    folder.mkdir()
    (folder / lk.LOCK_NAME).write_text(json.dumps({"pid": 999999, "started_at": "2026-01-01T00:00:00",
                                                   "host": lk._host()}), encoding="utf-8")
    warns: list[str] = []
    got = lk.acquire(folder, warn=warns.append, alive=lambda pid: False)
    assert got.taken_over["pid"] == 999999 and len(warns) == 1 and "持ち主のいないロック" in warns[0]
    assert json.loads((folder / lk.LOCK_NAME).read_text(encoding="utf-8"))["pid"] == os.getpid()
    got.release()


def test_lock_of_another_pc_is_treated_as_busy(tmp_path):
    folder = tmp_path / "cap"
    folder.mkdir()
    (folder / lk.LOCK_NAME).write_text(json.dumps({"pid": 1, "started_at": "x", "host": "another-pc"}),
                                       encoding="utf-8")
    with pytest.raises(lk.CapturesBusy, match="another-pc"):
        lk.acquire(folder, alive=lambda pid: False)


def test_release_keeps_a_lock_that_someone_else_owns(tmp_path):
    got = lk.acquire(tmp_path)
    (tmp_path / lk.LOCK_NAME).write_text(json.dumps({"pid": 1, "started_at": "other"}), encoding="utf-8")
    got.release()
    assert (tmp_path / lk.LOCK_NAME).exists()


def test_context_manager_releases_on_interrupt(tmp_path):
    with pytest.raises(KeyboardInterrupt):
        with lk.captures_lock(tmp_path):
            raise KeyboardInterrupt
    assert not (tmp_path / lk.LOCK_NAME).exists()


def test_dead_pid_is_not_alive():
    assert lk.pid_alive(os.getpid()) and not lk.pid_alive(0) and not lk.pid_alive(-5)


def _stale(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / lk.LOCK_NAME).write_text(json.dumps({"pid": 2 ** 22 + 54321, "started_at": "2026-01-01T00:00:00",
                                                   "host": lk._host()}), encoding="utf-8")


def _race_worker(folder: str, barrier, results) -> None:
    barrier.wait()
    try:
        got = lk.acquire(Path(folder), "race")
    except lk.CapturesBusy:
        results.put("busy")
        return
    except Exception as e:  # 落ちたら数える（終了コード 2 にならない失敗）
        results.put(f"error {type(e).__name__}")
        return
    results.put("got")
    time.sleep(0.5)   # 持っている間に、ほかが確かめる
    got.release()


@pytest.mark.parametrize("round_", range(5))
def test_simultaneous_takeover_leaves_one_owner(tmp_path, round_):
    """持ち主のいないロックの上で 6 つが同時に引き継いでも、ロックを持つのは 1 つだけ（ほかは CapturesBusy）。"""
    import multiprocessing as mp

    ctx = mp.get_context("spawn")
    folder = tmp_path / "cap"
    _stale(folder)
    barrier, results = ctx.Barrier(6), ctx.Queue()
    procs = [ctx.Process(target=_race_worker, args=(str(folder), barrier, results)) for _ in range(6)]
    for pr in procs:
        pr.start()
    for pr in procs:
        pr.join(60)
    got = sorted(results.get(timeout=5) for _ in procs)
    assert got.count("got") == 1 and got.count("busy") == 5, got
    assert not (folder / lk.LOCK_NAME).exists()


def test_reused_pid_is_treated_as_stale(tmp_path):
    """番号のプロセスが動いていても、ロックの後に始まったプロセスなら（番号の使い回し）引き継ぐ。"""
    folder = tmp_path / "cap"
    folder.mkdir()
    (folder / lk.LOCK_NAME).write_text(json.dumps({"pid": 4321, "started_at": "x", "started_epoch": 1000.0,
                                                   "host": lk._host()}), encoding="utf-8")
    warns: list[str] = []
    got = lk.acquire(folder, alive=lambda pid: True, started=lambda pid: 5000.0, warn=warns.append)
    assert got.taken_over["pid"] == 4321 and warns
    got.release()
    lk.acquire(folder).release()
    (folder / lk.LOCK_NAME).write_text(json.dumps({"pid": 4321, "started_at": "x", "started_epoch": 1000.0,
                                                   "host": lk._host()}), encoding="utf-8")
    with pytest.raises(lk.CapturesBusy):   # ロックより前から動いているプロセス: 持ち主
        lk.acquire(folder, alive=lambda pid: True, started=lambda pid: 900.0)
    with pytest.raises(lk.CapturesBusy):   # 始まった時刻が分からない: 動いているものとして止める
        lk.acquire(folder, alive=lambda pid: True, started=lambda pid: None)


def test_own_process_start_time_is_before_now():
    begun = lk.process_start_time(os.getpid())
    if begun is not None:   # 確かめられる OS だけ
        assert begun <= time.time() + 1


def test_permission_error_on_takeover_is_busy(tmp_path, monkeypatch):
    """引き継ぎで消せない（Windows で別のプロセスが読んでいる）ときは、落ちずに CapturesBusy。"""
    folder = tmp_path / "cap"
    _stale(folder)
    monkeypatch.setattr(lk.time, "sleep", lambda s: None)
    real = Path.unlink

    def deny(self, *a, **k):
        if self.name == lk.LOCK_NAME:
            raise PermissionError(32, "used by another process")
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "unlink", deny)
    with pytest.raises(lk.CapturesBusy):
        lk.acquire(folder, alive=lambda pid: False)


def test_permission_error_on_release_warns(tmp_path, monkeypatch):
    got = lk.acquire(tmp_path)
    warns: list[str] = []
    got.warn = warns.append
    monkeypatch.setattr(lk.time, "sleep", lambda s: None)
    calls = {"n": 0}
    real = Path.unlink

    def flaky(self, *a, **k):
        if self.name == lk.LOCK_NAME and calls["n"] < 2:
            calls["n"] += 1
            raise PermissionError(32, "used by another process")
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "unlink", flaky)
    got.release()                                 # 少し待ってやり直せば外せる
    assert not (tmp_path / lk.LOCK_NAME).exists() and not warns
    got2 = lk.acquire(tmp_path)
    got2.warn = warns.append
    monkeypatch.setattr(Path, "unlink", lambda self, *a, **k: (_ for _ in ()).throw(PermissionError(32, "x")))
    got2.release()                                # だめなら警告（traceback を出さない）
    assert len(warns) == 1 and "外せませんでした" in warns[0]


def test_other_pc_message_shows_lock_file(tmp_path):
    folder = tmp_path / "cap"
    folder.mkdir()
    (folder / lk.LOCK_NAME).write_text(json.dumps({"pid": 1, "started_at": "x", "host": "another-pc"}),
                                       encoding="utf-8")
    with pytest.raises(lk.CapturesBusy) as e:
        lk.acquire(folder)
    assert str(folder / lk.LOCK_NAME) in str(e.value) and "動いていなければ" in str(e.value)


# ------------------------------------------------------------------ erkit make

def _make(tmp_path, story, media=None, **kw):
    return make(_opts(tmp_path, storyboard=story, **kw), KitConfig(),
                _hooks(media, transport=SentenceEngine()), log=QUIET)


def test_second_make_stops_before_capture(tmp_path):
    """1 つ目が撮影素材のフォルダを使っている間（ロックを持っている間）、2 つ目の make は撮影の段に入る前に止まる。"""
    story = _copy_sample(tmp_path)
    cap = tmp_path / "caps" / "web" / "u-value"
    first_out = tmp_path / "first-out"
    first_out.mkdir()
    (first_out / "keep.txt").write_text("1 つ目の出力", encoding="utf-8")
    holder = lk.acquire(cap, "erkit make（1 つ目）")   # 1 つ目が撮影中（このプロセスが持ち主: 動いている）
    (cap / "s03.png").write_bytes(b"first")
    before_cap, before_out = _snapshot(cap), _snapshot(first_out)
    media = FakeMedia()
    try:
        with pytest.raises(MakeError, match="別の erkit が使っています") as e:
            _make(tmp_path, story, media, out_dir=tmp_path / "second-out", dry_run=False)
        assert e.value.exit_code == 2
        assert media.calls == []                                 # 撮影もしていない
        assert not (tmp_path / "second-out").exists()           # 2 つ目は何も作っていない
        assert _snapshot(cap) == before_cap and _snapshot(first_out) == before_out
    finally:
        holder.release()


def test_make_takes_over_a_stale_lock_and_releases_it(tmp_path):
    story = _copy_sample(tmp_path)
    cap = tmp_path / "caps" / "web" / "u-value"
    cap.mkdir(parents=True)
    (cap / lk.LOCK_NAME).write_text(json.dumps({"pid": 2 ** 22 + 12345, "started_at": "2026-01-01T00:00:00",
                                                "host": lk._host()}), encoding="utf-8")
    res = _make(tmp_path, story, render_mode="slides")
    run = _run_json(res.out_dir)
    assert any("持ち主のいないロック" in w for w in run["warnings"])
    assert not (cap / lk.LOCK_NAME).exists()                   # 終わったら外す


def test_lock_is_released_after_a_failure(tmp_path):
    story = _copy_sample(tmp_path)
    cap = tmp_path / "caps" / "web" / "u-value"

    class Broken(FakeMedia):
        def capture(self, *a, **kw):
            assert (cap / lk.LOCK_NAME).is_file()             # 撮影の間はロックがある
            raise RuntimeError("試しに失敗させる")

    with pytest.raises(RuntimeError):
        _make(tmp_path, story, Broken())
    assert not (cap / lk.LOCK_NAME).exists()


def test_dry_run_does_not_lock(tmp_path):
    story = _copy_sample(tmp_path)
    cap = tmp_path / "caps" / "web" / "u-value"
    holder = lk.acquire(cap)
    try:
        assert _make(tmp_path, story, dry_run=True).status == "dry_run"
    finally:
        holder.release()


def test_erkit_capture_stops_when_busy(tmp_path, capsys):
    from explainer_reel_kit.cli import main

    story = _copy_sample(tmp_path)
    out = tmp_path / "cap"
    holder = lk.acquire(out)
    try:
        assert main(["capture", str(story), "--out", str(out)]) == 2
        assert "別の erkit が使っています" in capsys.readouterr().err
    finally:
        holder.release()

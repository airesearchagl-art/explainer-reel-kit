"""撮影素材のフォルダのロック（KA-13）: 同じ台本を同時に作ると、2 つ目は撮影の段に入る前に止まる。"""
from __future__ import annotations

import hashlib
import json
import os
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

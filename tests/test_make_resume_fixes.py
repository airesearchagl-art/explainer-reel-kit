"""erkit make の作り直しの直し（KA-12）: --from の作り方、相対パスの --out-dir、やり直した段の前回の警告。"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from interactive_helpers import SentenceEngine
from reel_helpers import HAS_FFMPEG, needs_ffmpeg
from test_make_interactive import QUIET, STORYBOARD, _copy_sample, _hooks, _opts, _run_json

from explainer_reel_kit.config import KitConfig
from explainer_reel_kit.reel.make import MakeError, make


def _make(tmp_path, **kw):
    return make(_opts(tmp_path, **kw), KitConfig(), _hooks(transport=SentenceEngine()), log=QUIET)


def _snapshot(d: Path) -> dict[str, str]:
    return {str(p.relative_to(d)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(d.rglob("*")) if p.is_file()}


@pytest.fixture(scope="module")
def first(tmp_path_factory):
    """u-value（台本には render_mode が無い＝既定は slides）を、--render-mode interactive で最後まで作る。"""
    if not HAS_FFMPEG:
        pytest.skip("ffmpeg が要ります")
    tmp = tmp_path_factory.mktemp("resume")
    res = _make(tmp, render_mode="interactive")
    assert _run_json(res.out_dir)["status"] == "done"
    return tmp, res.out_dir


@needs_ffmpeg
def test_from_without_render_mode_keeps_the_previous_mode(first):
    tmp, out = first
    res = _make(tmp, from_stage="clips", out_dir=out)
    run = _run_json(res.out_dir)
    assert run["status"] == "done"
    assert run["render_mode"] == {"mode": "interactive", "source": "previous"}
    assert run["resumed"][-1]["from"] == "clips"
    assert run["stages"]["verify"]["ok"] is True     # interactive の段（verify）まで続いた
    assert "--render-mode" not in run["command"]


@needs_ffmpeg
def test_from_with_a_different_render_mode_stops_and_keeps_the_folder(first):
    tmp, out = first
    before = _snapshot(out)
    with pytest.raises(MakeError, match="interactive で作っています") as e:
        _make(tmp, from_stage="mux", out_dir=out, render_mode="slides")
    assert e.value.exit_code == 2 and "新しい出力フォルダ" in str(e.value)
    assert _snapshot(out) == before


@needs_ffmpeg
def test_from_with_the_same_render_mode_is_fine(first):
    tmp, out = first
    res = _make(tmp, from_stage="verify", out_dir=out, render_mode="interactive")
    assert _run_json(res.out_dir)["render_mode"]["source"] == "command"


@needs_ffmpeg
def test_relative_out_dir_gives_the_same_result(tmp_path, monkeypatch):
    """相対パスの --out-dir でも、interactive の描画と verify が静止画を見つけ、総合 OK になる。"""
    story = _copy_sample(tmp_path)
    monkeypatch.chdir(tmp_path)
    res = make(_opts(tmp_path, storyboard=story, render_mode="interactive", out_dir=Path("out-rel")), KitConfig(),
               _hooks(transport=SentenceEngine()), log=QUIET)
    run = _run_json(tmp_path / "out-rel")
    assert res.out_dir == (tmp_path / "out-rel").resolve() and run["output_dir"] == str((tmp_path / "out-rel").resolve())
    assert run["status"] == "done" and run["stages"]["verify"]["ok"] is True, run["stages"]["verify"]
    assert not any("検証が要確認" in w for w in run["warnings"])
    # --from でも相対パスのまま渡せる
    res = make(_opts(tmp_path, storyboard=story, from_stage="verify", out_dir=Path("out-rel")), KitConfig(),
               _hooks(transport=SentenceEngine()), log=QUIET)
    assert _run_json(res.out_dir)["stages"]["verify"]["ok"] is True


def _plant_old_verify_warning(out: Path, *, legacy: bool) -> str:
    """前回の verify が要確認だった記録を作る（ほかの段の警告も 1 つ残す）。"""
    run = _run_json(out)
    old = "検証が要確認です（frames）: 前回の検証結果.md"
    other = "voice: ダミーの警告（ほかの段）"
    run["warnings"] = [other, old]
    run["stages"]["verify"]["ok"] = False
    if legacy:
        run["stages"]["verify"].pop("warnings_added", None)   # 0.5.1 より前の記録
    else:
        run["stages"]["verify"]["warnings_added"] = [old]
    (out / "run.json").write_text(json.dumps(run, ensure_ascii=False, indent=2), encoding="utf-8")
    return other


@needs_ffmpeg
@pytest.mark.parametrize("legacy", [False, True])
def test_verify_rerun_removes_its_old_warning(first, legacy):
    tmp, out = first
    other = _plant_old_verify_warning(out, legacy=legacy)
    res = _make(tmp, from_stage="verify", out_dir=out)
    run = _run_json(res.out_dir)
    assert run["stages"]["verify"]["ok"] is True
    assert run["warnings"] == [other]                 # 前回の verify の警告だけ外れ、ほかの段の警告は残る
    assert run["stages"]["verify"]["warnings_added"] == []


def test_storyboard_path_is_the_sample():
    assert STORYBOARD.name == "u-value.storyboard.md"


@needs_ffmpeg
def test_old_warning_survives_a_failed_rerun_until_the_stage_succeeds(first, monkeypatch):
    """前回の verify が要確認 → --from mux が mux で失敗 → もう一度 --from mux で最後まで成功: 前回の警告は消える。"""
    import sys

    from explainer_reel_kit.reel.make import MakeStop

    make_mod = sys.modules["explainer_reel_kit.reel.make"]   # パッケージの make（関数）と名前が重なるため
    from explainer_reel_kit.reel.mux import MuxError

    tmp, out = first
    other = _plant_old_verify_warning(out, legacy=False)
    real = make_mod.mux

    def broken(*a, **kw):
        raise MuxError("試しに失敗させる")

    monkeypatch.setattr(make_mod, "mux", broken)
    with pytest.raises(MakeStop):
        _make(tmp, from_stage="mux", out_dir=out)
    run = _run_json(out)
    assert run["status"] == "failed" and "verify" not in run["stages"]
    assert run["pending_warnings"] == {"verify": ["検証が要確認です（frames）: 前回の検証結果.md"]}

    monkeypatch.setattr(make_mod, "mux", real)
    res = _make(tmp, from_stage="mux", out_dir=out)
    run = _run_json(res.out_dir)
    assert run["status"] == "done" and run["stages"]["verify"]["ok"] is True
    assert run["warnings"] == [other]                 # 前回の verify の警告は消え、ほかの段の警告は残る
    assert "pending_warnings" not in run

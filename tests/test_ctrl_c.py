"""動いている erkit に本物の Ctrl+C を送る（Windows はコンソールの Ctrl+C、ほかは SIGINT）。

止めたことが分かる表示と記録になるか、続きから作れるか、次の撮影を妨げるものが残らないか。
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from conftest import EXAMPLE, ROOT, write_storyboard
from ctrlc_helpers import interrupt
from interactive_helpers import timeline_doc, write_doc
from reel_helpers import needs_ffmpeg
from shell_helpers import run_pasted

from explainer_reel_kit.capture import lock as lk
from explainer_reel_kit.capture.web import capture as wc

MAKE = Path(__file__).resolve().parent / "ctrlc_make.py"
INTERRUPTED = 130
# 止めただけなのに、利用者に見せたくない表示
NOISE = ("Traceback", "KeyboardInterrupt", "TargetClosedError", "Connection closed", "Future exception")


def _run_json(out: Path) -> dict:
    return json.loads((out / "run.json").read_text(encoding="utf-8"))


def _check_stopped(res) -> None:
    assert res.returncode == INTERRUPTED, res.output
    assert "Ctrl+C" in res.output, res.output
    assert not [w for w in NOISE if w in res.output], res.output


def _again(*argv) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, *map(str, argv)], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=180)


# ------------------------------------------------------------------ 音声の段

def test_ctrl_c_in_voice_is_recorded_and_can_be_resumed(tmp_path):
    out = tmp_path / "out"
    args = [EXAMPLE, "--out-dir", out, "--captures-root", tmp_path / "caps", "--serve", ROOT / "examples" / "hello-page"]
    res = interrupt([MAKE, "voice", *args], tmp_path / "log.txt", "READY")
    _check_stopped(res)
    run = _run_json(out)
    assert run["status"] == "interrupted" and run["finished_at"]
    assert run["stages"]["voice"]["status"] == "interrupted"
    assert run["error"].startswith("voice: ") and "--from voice" in run["resume"]
    assert run["resume"] in res.output
    made = json.loads((out / "work" / "narration" / "durations.json").read_text(encoding="utf-8"))
    assert made["complete"] is False and [i["id"] for i in made["items"]] == ["intro"]
    assert not list((out / "work" / "narration").glob("*.tmp"))

    again = _again(MAKE, "none", *args, "--from", "voice")
    assert again.returncode == 0, again.stdout + again.stderr
    assert "同一内容の WAV を再利用" in again.stdout          # 止める前にできた分は合成し直さない
    run = _run_json(out)
    assert run["status"] == "needs_export" and run["stages"]["voice"]["status"] == "ok"
    assert run["error"] is None and run["resume"] is None


def test_the_shown_command_continues_with_the_same_options(tmp_path):
    """表示された「続きから作る」を、そのままシェルに貼る。はじめに選んだ声と撮影素材の場所のまま続く。"""
    out, caps = tmp_path / "出力 1", tmp_path / "撮影 $1"
    res = interrupt([MAKE, "voice", EXAMPLE, "--out-dir", out, "--captures-root", caps, "--serve",
                     ROOT / "examples" / "hello-page", "--speaker", "777"], tmp_path / "log.txt", "READY")
    _check_stopped(res)
    shown = next(x.split("続きから作る: ", 1)[1] for x in res.output.splitlines() if "続きから作る: " in x)
    assert shown == _run_json(out)["resume"]

    again = run_pasted(shown.replace("erkit make ", "erkit ", 1), sys.executable, MAKE, "none")
    assert again.returncode == 0, again.stdout + again.stderr
    run = _run_json(out)
    assert run["status"] == "needs_export" and run["speaker"] == 777
    made = json.loads((out / "work" / "narration" / "durations.json").read_text(encoding="utf-8"))
    assert made["complete"] and made["speaker"] == 777
    assert run["captures_dir"].startswith(str(caps))


# ------------------------------------------------------------------ コード描画（並列。描画の子の処理にも Ctrl+C が届く）

@needs_ffmpeg
@pytest.mark.parametrize("presses", [1, 2])
def test_ctrl_c_in_parallel_rendering(tmp_path, presses):
    total, project = 6000, tmp_path / "p"
    write_doc(project / "data" / "render-timeline.json", timeline_doc(total=total, scenes=[("a", 0, total)], sentences=[], cues=[]))
    (project / "scenes").mkdir()
    (project / "scenes" / "a.py").write_text(
        "def scene(f, t, T):\n    f.rr(100 + 50 * t % 900, 100, 400, 200, fill='#1E6FA8')\n", encoding="utf-8")
    out = tmp_path / "out" / "x.mp4"
    res = interrupt([Path(__file__).with_name("ctrlc_render.py"), project, out], tmp_path / "log.txt",
                    "並列 2", delay=0.5, presses=presses)
    _check_stopped(res)
    assert not out.exists() and not list(out.parent.rglob("*.part.mp4"))


# ------------------------------------------------------------------ 撮影（本物のブラウザ）

@pytest.fixture
def shots(tmp_path, browser_opts):
    """2 シーンの台本。s02 は、待っても出ない部品を待つ（撮影の途中で止めるため）。"""
    page = tmp_path / "page"
    page.mkdir()
    (page / "index.html").write_text("<!doctype html><meta charset=utf-8><h1 id=a>見出し</h1>", encoding="utf-8")
    story = write_storyboard(tmp_path / "t.storyboard.json", [
        {"id": sid, "image": {"source": "web", "ref": f"{sid}.png", "label": "実キャプチャ"},
         "recipe_params": {"mark": "a"}, "capture": {"url": "http://127.0.0.1:8000/", "steps": ["テスト"]}} for sid in ("s01", "s02")])

    def actions(selector: str) -> Path:
        path = tmp_path / "t.actions.yaml"
        path.write_text(yaml.safe_dump({
            "schema": wc.ACTIONS_SCHEMA, "reel_id": "t", "defaults": {"settle_ms": 0, "timeout_ms": 60000},
            "scenes": {"s01": {"reset": True, "marks": {"a": "#a"}},
                       "s02": {"actions": [{"op": "wait_for", "selector": selector}], "marks": {"a": "#a"}}}}),
            encoding="utf-8")
        return path

    actions("#never")
    channel = ["--channel", browser_opts["channel"]] if browser_opts["channel"] else []
    return story, actions, ["--serve", page, *channel]


def test_ctrl_c_in_erkit_capture(tmp_path, shots):
    story, actions, opts = shots
    caps = tmp_path / "caps"
    cmd = ["-m", "explainer_reel_kit", "capture", story, "--out", caps, *opts]
    res = interrupt(cmd, tmp_path / "log.txt", "OK   s01")
    _check_stopped(res)
    assert "s01（2 件のうち 1 件）" in res.output and "--only s02" in res.output, res.output
    assert not (caps / lk.LOCK_NAME).exists()
    assert (caps / "s01.png").is_file() and not (caps / "s02.png").exists()

    actions("#a")
    again = _again(*cmd, "--only", "s02")                    # 表示された続きの撮り方
    assert again.returncode == 0, again.stdout + again.stderr
    assert "持ち主のいないロック" not in again.stdout + again.stderr
    assert (caps / "s02.png").is_file() and (caps / "s02.marks.json").is_file()


def test_ctrl_c_in_the_capture_stage_of_make(tmp_path, shots):
    story, actions, opts = shots
    out, caps = tmp_path / "out", tmp_path / "caps"
    args = [story, "--out-dir", out, "--captures-root", caps, *opts]
    res = interrupt([MAKE, "browser", *args], tmp_path / "log.txt", "OK   s01")
    _check_stopped(res)
    run = _run_json(out)
    assert run["status"] == "interrupted" and run["stages"]["capture"]["status"] == "interrupted"
    assert "--from capture" in run["resume"] and run["resume"] in res.output
    assert "s01（2 件のうち 1 件）" in res.output
    assert not (caps / "web" / "t" / lk.LOCK_NAME).exists()

    actions("#a")
    again = _again(MAKE, "browser", *args, "--from", "capture")
    assert again.returncode == 0, again.stdout + again.stderr
    run = _run_json(out)
    assert run["status"] == "needs_export" and run["stages"]["capture"]["status"] == "ok"
    assert not [w for w in run["warnings"] if "ロック" in w]   # 前のロックが残っていない

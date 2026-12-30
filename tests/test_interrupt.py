"""Ctrl+C の扱い（別のプロセスを使わずに確かめる部分）: 元の例外の見分け、記録、片付け。"""
from __future__ import annotations

import contextlib
import json
import signal
import threading
from pathlib import Path

import pytest

from conftest import write_storyboard
from narration_fakes import FakeTTS
from test_make import FakeMedia, _hooks, _opts, _run_json

from explainer_reel_kit import browser as br
from explainer_reel_kit import cli
from explainer_reel_kit import interrupt as it
from explainer_reel_kit import marks as mk
from explainer_reel_kit.capture.web import capture as wc
from explainer_reel_kit.config import KitConfig
from explainer_reel_kit.narration import synth
from explainer_reel_kit.reel.make import MakeInterrupted, MakeStop, Maker, make

QUIET = lambda *_: None  # noqa: E731


@pytest.fixture(autouse=True)
def _restore_sigint():
    """exit_interrupted() は、このあとの Ctrl+C を無視する設定にする。テストの後で戻す。"""
    old = signal.getsignal(signal.SIGINT)
    yield
    signal.signal(signal.SIGINT, old)


def _masked() -> Exception:
    """Ctrl+C の後の片付けで、別の例外が起きた形。"""
    try:
        try:
            raise KeyboardInterrupt
        finally:
            raise RuntimeError("Target page, context or browser has been closed")
    except RuntimeError as e:
        return e


# ------------------------------------------------------------------ 見分け・後回し

def test_from_interrupt_follows_the_chain():
    assert it.from_interrupt(KeyboardInterrupt()) and it.from_interrupt(_masked())
    wrapped = ValueError("x")
    wrapped.__cause__ = _masked()
    assert it.from_interrupt(wrapped)
    assert not it.from_interrupt(RuntimeError("x")) and not it.from_interrupt(None)
    loop = RuntimeError("a")
    loop.__cause__ = ValueError("b")
    loop.__cause__.__context__ = loop      # 輪になっていても終わる
    assert not it.from_interrupt(loop)


def test_hold_interrupt_delays_until_the_block_is_done():
    before, steps = signal.getsignal(signal.SIGINT), []
    with pytest.raises(KeyboardInterrupt):
        with it.hold_interrupt():
            signal.raise_signal(signal.SIGINT)
            steps.append("書き終えた")
    assert steps == ["書き終えた"] and signal.getsignal(signal.SIGINT) is before
    with it.hold_interrupt(drop=True):
        signal.raise_signal(signal.SIGINT)
    assert signal.getsignal(signal.SIGINT) is before


def test_hold_interrupt_outside_the_main_thread():
    done = []

    def work():
        with it.hold_interrupt():
            done.append(1)

    t = threading.Thread(target=work)
    t.start()
    t.join()
    assert done == [1]


# ------------------------------------------------------------------ erkit make の記録

def test_error_while_cleaning_up_is_recorded_as_interrupted(tmp_path):
    class Media(FakeMedia):
        def capture(self, *a, **kw):
            raise _masked()

    lines: list[str] = []
    with pytest.raises(MakeInterrupted):
        make(_opts(tmp_path), KitConfig(), _hooks(Media(), engine=FakeTTS()), log=lines.append)
    run = _run_json(tmp_path / "out" / "20261106_hello-kit")
    assert run["status"] == run["stages"]["capture"]["status"] == "interrupted"
    assert "traceback" not in run and "--from capture" in run["resume"]
    assert any("Ctrl+C で止めました: capture" in s for s in lines)


def test_failure_is_still_a_failure(tmp_path):
    with pytest.raises(MakeStop):
        make(_opts(tmp_path), KitConfig(), _hooks(FakeMedia(fail_capture=True), engine=FakeTTS()), log=QUIET)
    assert _run_json(tmp_path / "out" / "20261106_hello-kit")["status"] == "failed"


def test_second_ctrl_c_does_not_lose_the_record(tmp_path):
    """表示の途中で Ctrl+C をもう一度押されても、run.json は interrupted のまま残る。"""
    class Media(FakeMedia):
        def capture(self, *a, **kw):
            raise KeyboardInterrupt

    def log(s: str) -> None:
        if "Ctrl+C" in s:
            signal.raise_signal(signal.SIGINT)

    with pytest.raises(MakeInterrupted):
        make(_opts(tmp_path), KitConfig(), _hooks(Media(), engine=FakeTTS()), log=log)
    run = _run_json(tmp_path / "out" / "20261106_hello-kit")
    assert run["status"] == "interrupted" and run["finished_at"] and run["resume"]


@pytest.mark.parametrize("nth", [1, 2])     # 1: 止めた段を書くとき、2: 終わりの時刻を書くとき
def test_ctrl_c_while_the_record_is_written(tmp_path, monkeypatch, nth):
    class Media(FakeMedia):
        def capture(self, *a, **kw):
            raise KeyboardInterrupt

    real, writes, lines = Maker.write_run, [], []

    def write_run(self):
        if self.run["status"] == "interrupted":
            writes.append(1)
            if len(writes) == nth:
                signal.raise_signal(signal.SIGINT)
        real(self)

    monkeypatch.setattr(Maker, "write_run", write_run)
    with pytest.raises(BaseException) as e:      # 後回しにしないと、KeyboardInterrupt がそのまま出る
        make(_opts(tmp_path), KitConfig(), _hooks(Media(), engine=FakeTTS()), log=lines.append)
    assert e.type is MakeInterrupted
    run = _run_json(tmp_path / "out" / "20261106_hello-kit")
    assert len(writes) == 2 and run["status"] == "interrupted" and run["finished_at"]
    assert any("続きから作る" in s for s in lines)


def test_ctrl_c_after_the_command_has_stopped_is_ignored():
    """2 度押しの 2 度目が、終わりかけに届いても、終了コードは 130 のまま。"""
    assert it.exit_interrupted() == 130
    signal.raise_signal(signal.SIGINT)


def test_ctrl_c_between_a_copied_wav_and_its_record(tmp_path, monkeypatch):
    """--reuse-run で前の WAV を写すときも、WAV と記録はそろえて書く。"""
    data = {"speaker": 808373280, "items": [{"id": "a", "text": "一つ目。"}, {"id": "b", "text": "二つ目。"}]}
    before, now, real = tmp_path / "before", tmp_path / "now", synth._atomic_write
    synth.run_synth(synth.parse_input(data), before, FakeTTS(), log=QUIET)

    def write(path, payload):
        real(path, payload)
        if path == now / "a.wav":
            signal.raise_signal(signal.SIGINT)

    monkeypatch.setattr(synth, "_atomic_write", write)
    with pytest.raises(KeyboardInterrupt):
        synth.run_synth(synth.parse_input(data), now, FakeTTS(), reuse_from=before, log=QUIET)
    made = json.loads((now / "durations.json").read_text(encoding="utf-8"))
    assert (now / "a.wav").is_file() and [i["id"] for i in made["items"]] == ["a"]


def test_ctrl_c_between_a_wav_and_its_record(tmp_path, monkeypatch):
    """WAV を書いた直後に止めても、記録まで書いてから止まる（次の実行が「上書きしません」で止まらない）。"""
    real, data = synth._atomic_write, {"speaker": 808373280, "items": [{"id": "a", "text": "一つ目。"},
                                                                       {"id": "b", "text": "二つ目。"}]}

    def write(path, payload):
        real(path, payload)
        if path.name == "a.wav":
            signal.raise_signal(signal.SIGINT)

    monkeypatch.setattr(synth, "_atomic_write", write)
    with pytest.raises(KeyboardInterrupt):
        synth.run_synth(synth.parse_input(data), tmp_path, FakeTTS(), log=QUIET)
    monkeypatch.setattr(synth, "_atomic_write", real)
    tts = FakeTTS()
    doc = synth.run_synth(synth.parse_input(data), tmp_path, tts, log=QUIET)
    assert doc["complete"] and [t for t, *_ in tts.spoken] == ["二つ目。"]


# ------------------------------------------------------------------ 撮影の片付け（偽のブラウザ）

class _FakePage:
    """s02 の撮影の途中（画像を書いた後）で止まるページ。"""

    url = "http://127.0.0.1/"
    viewport_size = None
    shots = 0

    def screenshot(self, path, **kw):
        type(self).shots += 1
        Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 8 + (100).to_bytes(4, "big") + (50).to_bytes(4, "big"))
        if type(self).shots == 2:
            raise KeyboardInterrupt

    def __getattr__(self, name):
        return lambda *a, **kw: None


class _FakeBrowser:
    version = "1"

    def new_context(self, **kw):
        ctx = _FakePage()
        ctx.new_page = _FakePage
        return ctx

    def close(self):
        raise RuntimeError("Connection closed while reading from the driver")


def test_capture_stopped_while_writing_leaves_no_half_written_image(tmp_path, monkeypatch, capsys):
    story = write_storyboard(tmp_path / "t.storyboard.json", [
        {"id": s, "image": {"source": "web", "ref": f"{s}.png", "label": "実キャプチャ"},
         "capture": {"url": "http://127.0.0.1/", "steps": ["テスト"]}} for s in ("s01", "s02", "s03")])
    (tmp_path / "t.actions.yaml").write_text(json.dumps({
        "schema": wc.ACTIONS_SCHEMA, "reel_id": "t", "scenes": {"s01": {"reset": True}, "s02": {}, "s03": {}}}),
        encoding="utf-8")
    caps = tmp_path / "caps"
    caps.mkdir()
    for s in ("s02", "s03"):
        (caps / f"{s}.png").write_bytes("前に撮った画像".encode())
    monkeypatch.setattr(_FakePage, "shots", 0)
    monkeypatch.setattr(br, "sync_playwright", lambda: contextlib.nullcontext())
    monkeypatch.setattr(br, "launch", lambda *a, **kw: _FakeBrowser())
    assert cli.main(["capture", str(story), "--out", str(caps)]) == it.EXIT_INTERRUPTED
    err = capsys.readouterr().err
    assert "s01（3 件のうち 1 件）" in err and "--only s02 s03" in err and "Connection closed" not in err
    assert (caps / "s01.png").is_file() and not (caps / "s02.png").exists()
    assert not mk.marks_path(caps / "s02.png").exists()
    assert (caps / "s03.png").read_bytes() == "前に撮った画像".encode()      # まだ撮っていないシーンは変えない
    assert not (caps / ".erkit-captures.lock").exists()


def test_close_reports_errors_unless_stopping():
    with pytest.raises(RuntimeError, match="Connection closed"):
        br.close(_FakeBrowser())
    with pytest.raises(KeyboardInterrupt):
        try:
            raise KeyboardInterrupt
        finally:
            assert br.close(_FakeBrowser()) == ""


def test_other_commands_say_they_were_stopped(monkeypatch, capsys):
    def stopped(args):
        raise _masked()

    monkeypatch.setattr(cli, "_cmd_check", stopped)
    assert cli.main(["check", "x.storyboard.md"]) == it.EXIT_INTERRUPTED
    assert "中断しました（Ctrl+C）" in capsys.readouterr().err
    monkeypatch.setattr(cli, "_cmd_check", lambda args: (_ for _ in ()).throw(RuntimeError("x")))
    with pytest.raises(RuntimeError):
        cli.main(["check", "x.storyboard.md"])

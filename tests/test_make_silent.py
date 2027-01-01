"""erkit make の音なし（--silent・台本の silent: true）。音声合成エンジンを使わないこと、声ありの動画が黙って無音にならないこと。"""
from __future__ import annotations

import json
import shutil
import socket
import wave
from pathlib import Path

import pytest

from conftest import EXAMPLE, ROOT
from narration_fakes import FakeTTS
from reel_helpers import ffprobe_sec, needs_ffmpeg
from test_make import _hooks, _opts, _run_json

from explainer_reel_kit import storyboard as sb
from explainer_reel_kit.cli import main as erkit
from explainer_reel_kit.config import KitConfig, VoiceCredit
from explainer_reel_kit.narration.errors import NarrationError, OverwriteRefusedError
from explainer_reel_kit.narration.silent import MIN_CHUNK_SEC, chunk_seconds, make_silent
from explainer_reel_kit.narration.synth import _load_previous, parse_input, run_synth
from explainer_reel_kit.narration.tts import SILENT_ENGINE, available_engines, get_engine
from explainer_reel_kit.reel.make import Hooks, MakeError, make
from explainer_reel_kit.storyboard.duration import SEC_PER_CHAR, count_chars

SNS = ROOT / "samples" / "window-condensation" / "window-condensation-sns.storyboard.md"
TEXT = "冬の朝、窓にびっしり水滴が。\n\nこの水、どこから来たのでしょう。"
QUIET = lambda s: None  # noqa: E731


def _input(text: str = TEXT, **kw):
    return parse_input({"version": 1, "speaker": 808373280, "items": [{"id": "s01", "text": text}], **kw})


def _example(tmp_path: Path, *front: str, slot: float | None = None) -> Path:
    root = tmp_path / "examples"
    shutil.copytree(EXAMPLE.parent, root)
    path = root / EXAMPLE.name
    text = path.read_text(encoding="utf-8").replace("schema_version: kit-1.0.0", "\n".join(("schema_version: kit-1.3.0", *front)), 1)
    if slot is not None:
        text = text.replace("## outro\n```yaml\n", f"## outro\n```yaml\nslot_sec: {slot}\n", 1)
    path.write_text(text, encoding="utf-8")
    return path


def _durations(out: Path) -> dict:
    return json.loads((out / "work" / "narration" / "durations.json").read_text(encoding="utf-8"))


def _frames(path: Path) -> bytes:
    with wave.open(str(path)) as w:
        return w.readframes(w.getnframes())


# ------------------------------------------------------------------ 無音の WAV と時刻

def test_make_silent_writes_zero_wavs_with_estimated_seconds(tmp_path):
    d = make_silent(_input(), tmp_path, log=QUIET)
    item, = d["items"]
    assert d["engine"] == SILENT_ENGINE
    assert set(_frames(tmp_path / item["wav"])) == {0}
    # 文の長さは、尺の見込みと同じ 1 字あたりの秒
    assert item["audio_sec"] == pytest.approx(count_chars(TEXT) * SEC_PER_CHAR, abs=0.01)


def test_short_sentences_stay_readable():
    assert chunk_seconds(_input("はい。")) == [("はい。", MIN_CHUNK_SEC)]


def test_slot_stretches_and_too_short_slot_stops(tmp_path):
    n = _input("冬の朝、窓にびっしり水滴が。")
    (_, sec), = chunk_seconds(n, {"s01": 9.0})
    assert sec == pytest.approx(9.0 - n.pre_pause_sec - n.post_pause_sec)
    with pytest.raises(NarrationError, match="s01: 枠 1.5 秒では短すぎます"):
        chunk_seconds(n, {"s01": 1.5})


def test_silent_and_voiced_wavs_are_not_reused(tmp_path):
    """分割の指紋はエンジンを含まない。音なしの後に声ありで作ると、無音の WAV を使い回さずに合成する（逆も）。"""
    n = _input()
    make_silent(n, tmp_path, log=QUIET)
    with pytest.raises(OverwriteRefusedError):   # 同じフォルダなら、黙って使い回さずに止まる
        run_synth(n, tmp_path, FakeTTS(), log=QUIET)
    logs: list[str] = []
    tts = FakeTTS()
    run_synth(n, tmp_path, tts, force=True, log=logs.append)
    assert len(tts.spoken) == 2 and any("音なしで作った記録" in m for m in logs)
    assert _load_previous(tmp_path / "durations.json", QUIET)[0]   # 声ありの記録は、声ありだけが使い回せる
    assert _load_previous(tmp_path / "durations.json", QUIET, silent=True)[0] == {}
    make_silent(n, tmp_path, log=QUIET)
    tts = FakeTTS()   # 別のフォルダへの使い回し（--reuse-run）でも同じ
    run_synth(n, tmp_path / "b", tts, reuse_from=tmp_path, log=QUIET)
    assert len(tts.spoken) == 2


def test_silent_is_not_a_selectable_engine():
    assert SILENT_ENGINE not in available_engines()
    with pytest.raises(Exception, match="--silent"):
        get_engine(SILENT_ENGINE, None)


# ------------------------------------------------------------------ 台本

def test_storyboard_silent_schema():
    doc = sb.load_storyboard(SNS)
    assert not sb.is_silent(doc)
    doc["reel"]["silent"] = True
    assert sb.is_silent(doc) and sb.validate_storyboard(doc, base_dir=SNS.parent).errors == []
    doc["reel"]["voice"] = {"speaker": 1}
    assert any(e.startswith("[silent]") for e in sb.validate_storyboard(doc, base_dir=SNS.parent).errors)
    del doc["reel"]["voice"]
    doc["reel"]["silent"] = "yes"
    assert sb.validate_storyboard(doc, base_dir=SNS.parent).errors
    doc["reel"].update(silent=True, schema_version="kit-1.2.0")
    assert any("[version]" in e and "silent" in e for e in sb.validate_storyboard(doc, base_dir=SNS.parent).errors)


def test_voice_synth_refuses_a_silent_storyboard(tmp_path, capsys):
    path = _example(tmp_path, "silent: true")
    assert erkit(["voice", "synth", str(path), "--out-dir", str(tmp_path / "v")]) != 0
    assert "音なし" in capsys.readouterr().err


# ------------------------------------------------------------------ erkit make

class NoEngine:
    """呼ばれたら失敗するエンジン。"""

    def __getattr__(self, name):
        raise AssertionError(f"音声合成エンジンが使われました: {name}")


@pytest.mark.parametrize("how", ["option", "storyboard"])
def test_make_silent_does_not_touch_the_engine(tmp_path, how):
    path = _example(tmp_path, *(["silent: true"] if how == "storyboard" else []), slot=12.0)
    logs: list[str] = []
    res = make(_opts(tmp_path, storyboard=path, serve=path.parent / "hello-page", silent=how == "option"),
               KitConfig(credits=[VoiceCredit("声", "クレジット", (KitConfig().voice_speaker,))]), _hooks(engine=NoEngine()), log=logs.append)
    run = _run_json(res.out_dir)
    assert run["silent"] == {"value": True, "source": "command" if how == "option" else "storyboard"}
    assert run["engine"] is None and run["speaker"] is None and run["credit"] is None
    assert run["stages"]["voice"]["silent"] is True and run["warnings"] == []
    d = _durations(res.out_dir)
    assert d["engine"] == SILENT_ENGINE
    assert next(i for i in d["items"] if i["id"] == "outro")["slide_sec"] == pytest.approx(12.0)
    assert any("音声: なし" in m for m in logs)


def test_voiced_make_still_stops_without_the_engine(tmp_path):
    """指定が無ければ声あり。エンジンが無いからといって、音なしには切り替えない。"""
    path = _example(tmp_path)
    hooks = _hooks()
    hooks = Hooks(capture=hooks.capture, diagram=hooks.diagram, exporter=hooks.exporter, now=hooks.now)
    with socket.socket() as s:   # 空いている（だれも待っていない）ポート
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with pytest.raises(MakeError, match="音声合成エンジン"):
        make(_opts(tmp_path, storyboard=path, serve=path.parent / "hello-page", engine_url=f"http://127.0.0.1:{port}"),
             KitConfig(), hooks, log=QUIET)
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("extra", [{"engine": "aivisspeech"}, {"engine_url": "http://127.0.0.1:1"}, {"speaker": 3},
                                   {"dictionaries": [Path("d.json")]}, {"reuse_run": Path("old")}])
def test_silent_with_voice_options_stops(tmp_path, extra):
    with pytest.raises(MakeError, match="一緒に指定できません"):
        make(_opts(tmp_path, silent=True, **extra), KitConfig(), _hooks(engine=NoEngine()), log=QUIET)
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("first", [True, False])
def test_from_keeps_silent_or_voiced(tmp_path, first):
    def go(silent, **kw):
        return make(_opts(tmp_path, silent=silent, **kw), KitConfig(),
                    _hooks(engine=NoEngine() if silent else FakeTTS()), log=QUIET)
    out = go(first).out_dir
    before = (out / "run.json").read_bytes()
    with pytest.raises(MakeError, match="音なし.*声あり|声あり.*音なし"):
        go(not first, from_stage="deck", out_dir=out)
    assert (out / "run.json").read_bytes() == before
    go(first, from_stage="deck", out_dir=out)


@needs_ffmpeg
def test_voiced_but_silent_track_warns(tmp_path):
    """声ありで作ったのに、エンジンが無音を返した: 完成させるが、注意を残す。"""
    from explainer_reel_kit.narration.silent import silent_wav

    class Mute(FakeTTS):
        def synthesize(self, text, voice, *, speed, volume):
            return silent_wav(44100)

    res = make(_opts(tmp_path, storyboard=SNS, serve=None), KitConfig(), _hooks(engine=Mute()), log=QUIET)
    assert any("無音です" in w for w in _run_json(res.out_dir)["warnings"])


@needs_ffmpeg
def test_cli_makes_the_vertical_sample_without_any_engine(tmp_path, monkeypatch, capsys):
    """本物の前提の確かめのまま（差し替えなし）、縦長の見本を音なしで MP4 と検証まで。ネットワークは使わない。"""
    real = socket.socket

    def no_network(*a, **k):
        raise AssertionError("ネットワークを使おうとしました")

    monkeypatch.setattr(socket, "socket", no_network)
    code = erkit(["make", str(SNS), "--silent", "--out-dir", str(tmp_path / "o")])
    monkeypatch.setattr(socket, "socket", real)
    out = capsys.readouterr().out
    assert code == 0, out
    mp4 = tmp_path / "o" / "window_condensation_sns.mp4"
    run = _run_json(tmp_path / "o")
    assert run["stages"]["verify"]["ok"] is True and "音声: なし（--silent）" in out
    assert abs(ffprobe_sec(mp4, "v:0") - ffprobe_sec(mp4, "a:0")) <= 0.1

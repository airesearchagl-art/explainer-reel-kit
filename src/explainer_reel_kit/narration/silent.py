"""音なし（reel.silent / erkit make --silent）: 音声合成エンジンを使わずに、文の時刻だけを決める。

ナレーションの段の代わりに、分割ごとに長さだけを決めた無音の WAV と durations.json を作る。後の段（スライド・書き出し・
字幕・検証・mux）は声ありと同じものを使う。

- 1 字あたりの秒は、尺の見込み（storyboard.duration.SEC_PER_CHAR）と同じ。1 分割は短くても MIN_CHUNK_SEC 秒
- 固定尺の枠（slot_sec）がある場面は、枠いっぱいに文の時間を伸び縮みさせる（声と違い、無音は伸ばせる）。
  1 字 MIN_SEC_PER_CHAR 秒より速くなる枠は、読めないので止める
- 声の仕組みと混ざらないようにする: この「エンジン」は名前で選べない（``--engine``・設定の ``voice.engine`` では使えず、
  使えるのは台本の ``reel.silent`` と ``--silent`` だけ）。記録（durations.json の engine）は ``silent`` で、声ありの実行は
  この WAV を使い回さない（synth.run_synth）
"""
from __future__ import annotations

import dataclasses
import io
import wave
from pathlib import Path
from typing import Any, Callable, Mapping

from ..storyboard.duration import SEC_PER_CHAR, count_chars
from .errors import NarrationError
from .synth import NarrationInput, run_synth
from .textproc import split_paragraph_chunks
from .tts import SILENT_ENGINE, EngineInfo, Voice

SAMPLE_RATE = 44100
MIN_CHUNK_SEC = 0.8        # 短い文（「はい。」など）も、字幕を読める長さだけ出す
MIN_SEC_PER_CHAR = 0.1     # これより速いと読めない（1 秒に 10 字）


def silent_wav(frames: int, rate: int = SAMPLE_RATE) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\0\0" * frames)
    return out.getvalue()


def chunk_seconds(narration: NarrationInput, slots: Mapping[str, float] | None = None) -> list[tuple[str, float]]:
    """合成の分割の順に (文章, 秒)。slots: 固定尺の枠 {item の id: 秒}。枠が短すぎれば NarrationError。"""
    out: list[tuple[str, float]] = []
    short: list[str] = []
    for item in narration.items:
        chunks = [c for group in split_paragraph_chunks(item.text) for c in group]
        secs = [max(MIN_CHUNK_SEC, count_chars(c) * SEC_PER_CHAR) for c in chunks]
        slot = (slots or {}).get(item.id)
        if slot is not None and secs:
            room = slot - narration.pre_pause_sec - narration.post_pause_sec
            least = sum(count_chars(c) for c in chunks) * MIN_SEC_PER_CHAR
            if room < least:
                need = least + narration.pre_pause_sec + narration.post_pause_sec
                short.append(f"{item.id}: 枠 {slot:g} 秒では短すぎます（{sum(map(count_chars, chunks))} 字。{need:.1f} 秒以上にするか、文を短くする）")
                continue
            k = room / sum(secs)
            secs = [s * k for s in secs]
        out += zip(chunks, secs)
    if short:
        raise NarrationError("音なしの字幕が、固定尺の枠（slot_sec）では読めない速さになります:\n  " + "\n  ".join(short))
    return out


class SilentEngine:
    """決めた長さの無音を、分割の順に返す（TTSEngine の形。run_synth だけが使う）。"""

    name = SILENT_ENGINE
    url = ""

    def __init__(self, plan: list[tuple[str, float]], voice: int):
        self._plan = list(plan)
        self._voice = voice

    def check(self) -> EngineInfo:
        return EngineInfo(self.name, self.url, "-")

    def voices(self) -> list[Voice]:
        return [Voice(self._voice, "音なし", "", "音なし")]

    def synthesize(self, text: str, voice: int, *, speed: float, volume: float) -> bytes:
        planned, sec = self._plan.pop(0)
        if planned != text:
            raise NarrationError(f"音なしの文の並びが合いません: {text}")   # 起きたら作りの誤り
        return silent_wav(int(sec * SAMPLE_RATE))   # 切り捨て（枠を 1 フレームでも超えないように）

    def reading(self, text: str, voice: int) -> str | None:
        return None


def make_silent(narration: NarrationInput, out_dir: Path, *, slots: Mapping[str, float] | None = None,
                log: Callable[[str], None] = print) -> dict[str, Any]:
    """無音の WAV と durations.json を作る（いつも作り直す。読みの辞書は使わない）。戻り値は durations.json の中身。"""
    narration = dataclasses.replace(narration, engine=SILENT_ENGINE, engine_url=None, speed=1.0, volume=1.0)
    engine = SilentEngine(chunk_seconds(narration, slots), narration.speaker)
    return run_synth(narration, out_dir, engine, force=True, fresh=True, log=log)


__all__ = ["MIN_CHUNK_SEC", "MIN_SEC_PER_CHAR", "SilentEngine", "chunk_seconds", "make_silent", "silent_wav"]

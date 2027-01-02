"""文の切れ目を読点の間と取り違えない（interactive.align）と、ずれた時刻に気づくこと（check_sentences・verify の speech）。

声の代わりに、断片ごとの長さの音と、決めた長さの無音を並べた WAV を使う。
"""
from __future__ import annotations

import json
import math
import random
import struct
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from interactive_helpers import RATE, timeline_doc, wav_bytes, write_doc
from reel_helpers import needs_ffmpeg

from explainer_reel_kit.interactive import sync
from explainer_reel_kit.interactive.align import align, check_sentences, phrases_of
from explainer_reel_kit.interactive.convert import from_storyboard
from explainer_reel_kit.interactive.moras import latin_words, mora_weight
from explainer_reel_kit.interactive.timeline import Timeline
from explainer_reel_kit.narration.fit import fit_slots

# 実際に取り違えた声の形: 「包み、」の後の間が 0.16 秒、次の文の切れ目が 0.12 秒。（断片, 声の秒, 後ろの間の秒）
SPOKEN = [("まず、", 0.28, 0.16), ("基礎をつくります。", 1.10, 0.20),
          ("柱と梁、", 0.70, 0.16), ("床が、", 0.45, 0.14), ("一階から順に立ち上がります。", 2.04, 0.20),
          ("外装で包み、", 1.01, 0.16), ("屋根をかけます。", 0.95, 0.12),
          ("設備と内装が入り、", 1.72, 0.17), ("色が付いて完成です。", 1.30, 0.0)]
EDGE = 0.1


def _pcm(parts) -> tuple[bytes, list[float]]:
    """(PCM, 断片の声の始まりの秒)。頭と終わりに EDGE 秒の無音。"""
    pcm, starts, n = bytearray(), [], 0

    def add(sec: float, tone: bool) -> None:
        nonlocal n
        k = round(sec * RATE)
        pcm.extend(b"".join(struct.pack("<h", int(9000 * math.sin(2 * math.pi * 330 * i / RATE) if tone else 0)) for i in range(k)))
        n += k

    add(EDGE, False)
    for _, voice, gap in parts:
        starts.append(n / RATE)
        add(voice, True)
        add(gap, False)
    add(EDGE, False)
    return bytes(pcm), starts


def _text(parts) -> str:
    return "".join(p for p, _, _ in parts)


def _sentence_starts(parts, starts) -> list[float]:
    """2 つ目からの文の、声の始まり。"""
    return [t for (p, _, _), t in zip(parts[:-1], starts[1:]) if p.endswith("。")]


def _item(tmp_path: Path, parts=SPOKEN, sid: str = "s01") -> tuple[dict, Path, list[float]]:
    pcm, starts = _pcm(parts)
    wav = tmp_path / f"{sid}.wav"
    wav.write_bytes(wav_bytes(pcm))
    frames = len(pcm) // 2
    rec = {"id": sid, "wav": wav.name, "audio_sec": round(frames / RATE, 3), "slide_sec": round(frames / RATE + 0.8, 2),
           "sample_rate": RATE, "chunk_frames": [frames], "chunk_sentences": [_text(parts).count("。")],
           "paragraph_starts_sec": [0.0]}
    return rec, wav, starts


# ---------------------------------------------------------------- 切れ目を選ぶ

def test_a_short_sentence_gap_is_not_replaced_by_a_longer_comma_pause(tmp_path):
    rec, wav, starts = _item(tmp_path)
    m = sync.measure(_text(SPOKEN), rec, wav)
    got = [a for a, _ in m["paragraphs"][0][1:]]
    want = [t - 0.1 for t in _sentence_starts(SPOKEN, starts)]   # 声の始まりの 0.1 秒前
    assert got == pytest.approx(want, abs=0.02)
    assert m["snapped"] == 3 and m["timing"] == "measured"


def test_motion_and_subtitles_follow_the_voice(tmp_path):
    """場面の動きの時刻（T.at）と字幕が、その語の声に合う。"""
    rec, wav, starts = _item(tmp_path)
    doc = {"reel": {"id": "r", "title": "T"}, "intro": {"summary": "s"}, "outro": {"summary": "s"},
           "scenes": [{"id": "s01", "heading": "見る", "narration": _text(SPOKEN)}]}
    adv = round(rec["slide_sec"] * 1000)
    timings = [SimpleNamespace(id="intro", start_ms=0, adv_ms=1000, transition_ms=0),
               SimpleNamespace(id="s01", start_ms=1000, adv_ms=adv, transition_ms=0),
               SimpleNamespace(id="outro", start_ms=1000 + adv, adv_ms=1000, transition_ms=0)]
    tl, _ = from_storyboard(doc, timings, {"pre_pause_sec": 0.3, "items": [rec]}, {"s01": _text(SPOKEN)}, wav_dir=tmp_path)
    at = {p: 1.3 + t for (p, _, _), t in zip(SPOKEN, starts)}     # 動画の中の、断片の声の始まり
    T = Timeline(tl)
    assert T.at("s01-4", "設備と") == pytest.approx(at["設備と内装が入り、"] - 0.1, abs=0.02)
    assert T.at("s01-3", "外装で") == pytest.approx(at["外装で包み、"] - 0.1, abs=0.02)
    cue = next(c for c in tl["cues"] if c["text"].startswith("設備と"))
    assert cue["start_frame"] / 30 == pytest.approx(at["設備と内装が入り、"] - 0.1, abs=0.05)


@pytest.mark.parametrize("parts", [
    # 文字の重みで按分した所（約 1.1 秒）には、文の切れ目より「きっ」の後の無音のほうが近い。無音の下限を下げるだけでは取り違える
    [("北西の壁です。", 0.75, 0.12), ("きっ", 0.20, 0.10), ("と合います。", 0.75, 0.0)],
    [("ゆっくり", 0.50, 0.09), ("はっきり読みます。", 0.95, 0.12), ("き", 0.13, 0.10), ("っと聞こえます。", 0.80, 0.14),
     ("次へ進みます。", 0.85, 0.0)],
])
def test_short_silences_inside_words_are_not_used(tmp_path, parts):
    """促音などの短い無音（0.1 秒ほど）が文の切れ目（0.12 秒）のすぐ隣にあっても、選ばない。"""
    rec, wav, starts = _item(tmp_path, parts)
    got = [a for a, _ in sync.measure(_text(parts), rec, wav)["paragraphs"][0][1:]]
    assert got == pytest.approx([t - 0.1 for t in _sentence_starts(parts, starts)], abs=0.03)


def test_slot_squeezed_narration_keeps_the_sentences_on_the_voice(tmp_path):
    """固定尺の枠で文の間の無音を詰めると、読点の間とほとんど同じ長さになる。それでも文の切れ目を選ぶ。"""
    parts = [(p, v, 0.5 if p.endswith("。") and g else 0.19 if g else 0.0) for p, v, g in SPOKEN]
    rec, _, starts = _item(tmp_path, parts)
    (tmp_path / "durations.json").write_text(json.dumps({"pre_pause_sec": 0.3, "post_pause_sec": 0.5, "items": [rec]}), encoding="utf-8")
    need = 0.3 + rec["audio_sec"] + 0.5
    fit_slots(tmp_path, {"s01": round(need - 1.3, 2)}, log=lambda m: None)
    new = json.loads((tmp_path / "durations.json").read_text(encoding="utf-8"))["items"][0]
    cuts = new["fit"]["cuts"]
    assert new["wav"] == "s01.fit.wav" and len(cuts) >= 3
    got = [a for a, _ in sync.measure(_text(parts), new, tmp_path / new["wav"])["paragraphs"][0][1:]]
    want = [sync.map_sec(t, cuts) - 0.1 for t in _sentence_starts(parts, starts)]
    assert got == pytest.approx(want, abs=0.03)


def test_one_sentence_per_chunk_keeps_the_exact_boundaries(tmp_path):
    """取り込んだ声（Google Vids）は 1 文ずつの分割なので、無音を探さずに境目がそのまま決まる。"""
    rec, wav, _ = _item(tmp_path)
    a = round(3.21 * RATE)
    rec.update(chunk_frames=[a, rec["chunk_frames"][0] - a], chunk_sentences=[1, 1])
    m = sync.measure("一つ目の文です。二つ目の文です。", rec, wav)
    assert m["paragraphs"][0][1][0] == pytest.approx(3.21, abs=1e-4) and m["snapped"] == 0


#: 実際の声（27 秒）で測った無音の秒と、それに合わせた長さの文（tests/test_vids_voice.py の MEASURED と同じ）
REAL_RUNS = [(1.68, 1.91), (3.31, 4.49), (6.11, 7.61), (8.22, 8.47), (9.92, 10.74), (11.5, 11.8), (13.2, 13.81), (14.54, 14.76),
             (15.89, 17.17), (19.06, 19.5), (20.41, 21.6), (23.57, 23.75), (24.68, 25.87), (26.29, 26.44), (27.12, 27.36)]
REAL_TEXTS = ["きょうは朝から晴れたので、ふとんを干した。", "にわにでて、そらをみてみよか。", "こっちは、はこのなかに本が二冊。",
              "もういっこは、ガラスのびんのなかにクッキー。", "ほな、どっちから開けたろ？", "つくえのうえとたなのうえ、ふたつをみる。",
              "はこのおおきさがちごても、入るのは、おなじかずだけやで。", "つづきは、またあしたな。"]


def test_gaps_of_a_real_voice():
    al = align(0.0, 27.36, REAL_TEXTS, REAL_RUNS)
    assert [g[0] for g in al.gaps] == [3.31, 6.11, 9.92, 13.2, 15.89, 20.41, 24.68]
    assert min(al.margin) > 3


TEXTS = ["水滴は、外から入った水ではありません。", "部屋の空気には、目に見えない水が混じっています。", "まず、窓を見ます。",
         "暖かい空気が冷たい窓に触れると、空気が冷えて、水滴になります。", "換気をします。", "寝る前に窓を開け、加湿器を止めて、湿気を外へ出します。",
         "一階は入口、二階は書架、三階は執務の階です。", "これで終わりです。"]


def _layout(rng: random.Random, texts, moras=None) -> tuple[float, list[tuple[float, float]], list[float]]:
    """断片の長さを目安から ±15%、読点の間と文の間を同じ 0.1〜0.3 秒から選んだ声。戻り値 (全体の秒, 無音, 次の文の声の始まり)。"""
    t, runs, starts = EDGE, [(0.0, EDGE)], []
    for k, s in enumerate(texts):
        ps = phrases_of(s)
        for j, p in enumerate(ps):
            voice = (moras[s][j] if moras else mora_weight(p)) * 0.13 * rng.uniform(0.85, 1.15)
            if voice > 0.8:                                     # 語の中の短い無音
                x = t + voice * rng.uniform(0.3, 0.7)
                runs.append((x, x + rng.uniform(0.04, 0.09)))
            t += voice
            last = j == len(ps) - 1
            gap = EDGE if last and k == len(texts) - 1 else rng.uniform(0.1, 0.3)
            runs.append((t, t + gap))
            t += gap
            if last and k < len(texts) - 1:
                starts.append(t)
    return t, runs, starts


#: （文、手で数えた断片ごとの拍）。英字の語は、語として読む声と 1 字ずつ読む声の両方
AS_WORDS = [("SketchUpを開き、PowerPointへ貼り付けます。", (11, 14)), ("次に、AivisSpeechで声を作ります。", (3, 17)),
            ("Excelの表を、Notionに移します。", (8, 10)), ("CADの図面を、Revitで開きます。", (7, 9))]
SPELLED = [("SketchUpを開き、PowerPointへ貼り付けます。", (21, 14)), ("BIMのデータを、IFCで書き出します。", (11, 13)),
           ("GitHubで、変更を確かめます。", (14, 11)), ("DXFの図面を、NASに置きます。", (13, 11))]
NUMBERS = [("幅は1000ミリ、高さは2400ミリです。", (7, 15)), ("縮尺は、100分の1です。", (5, 9)), ("湿度は60%、室温は20℃です。", (13, 11)),
           ("床面積は、1,200㎡です。", (7, 15)), ("1000分の1の図を、5000分の1に直します。", (11, 15))]


@pytest.mark.parametrize("extra", [AS_WORDS, SPELLED, NUMBERS], ids=["英字を語として読む声", "1字ずつ読む声", "数と単位"])
def test_latin_words_and_numbers_do_not_confuse_the_boundaries(extra):
    """英字の語・数を含む文を混ぜても、切れ目を選べて、正しい時刻に余計な印を付けない（100 通りずつ）。"""
    plain = [(s, tuple(mora_weight(p) for p in phrases_of(s))) for s in TEXTS]
    rng = random.Random(40)
    wrong = marked = 0
    for _ in range(100):
        picked = rng.sample(extra, 2) + rng.sample(plain, 2)
        rng.shuffle(picked)
        texts = [s for s, _ in picked]
        end, runs, starts = _layout(rng, texts, dict(picked))
        al = align(0.0, end, texts, runs)
        wrong += sum(g is None or abs(g[1] - t) > 0.02 for g, t in zip(al.gaps, starts))
        edges = [0.0, *[t - 0.1 for t in starts], end]
        found = check_sentences([[{"id": str(k), "spoken": s, "start_sec": edges[k], "end_sec": edges[k + 1]}
                                  for k, s in enumerate(texts)]], runs)
        marked += any(r["kind"] != "unclear" for r in found)
    assert wrong <= 4 and marked <= 4, (wrong, marked)


def test_many_voices_where_commas_and_sentence_ends_pause_alike():
    """間の長さでは区別できない声でも、切れ目を選べる（200 通り）。まれに外すときは「紛らわしい」と分かる。"""
    rng = random.Random(20270102)
    wrong = quiet = total = 0
    for _ in range(200):
        texts = rng.sample(TEXTS, 4)
        end, runs, starts = _layout(rng, texts)
        al = align(0.0, end, texts, runs)
        for g, want, margin in zip(al.gaps, starts, al.margin):
            total += 1
            if g is None or abs(g[1] - want) > 0.02:
                wrong += 1
                quiet += margin > 2
    assert total == 600 and wrong <= 12 and quiet == 0, (wrong, quiet)


def test_a_long_paragraph_is_quick_and_right():
    texts = TEXTS * 4
    end, runs, starts = _layout(random.Random(3), texts)
    al = align(0.0, end, texts, runs)
    assert [g[1] for g in al.gaps] == pytest.approx(starts, abs=1e-6)


def test_missing_gaps_and_silent_audio():
    al = align(0.0, 4.0, ["一つ目です。", "二つ目です。", "三つ目です。"], [(0.0, 0.1), (1.35, 1.5), (3.9, 4.0)])
    assert al.gaps[0] == (1.35, 1.5) and al.gaps[1] is None and 2.3 < al.times[1] < 3.1
    al = align(0.0, 3.0, ["一つ目です。", "二つ目です。"], [(0.0, 3.0)])      # 音なし
    assert al.gaps == [None] and 0 < al.times[0] < 3
    assert align(0.0, 3.0, ["一つだけ。"], []).gaps == []


def test_phrases_and_weights():
    assert phrases_of("柱と梁、床が、立つ。") == ["柱と梁、", "床が、", "立つ。"]
    assert phrases_of("費用は1,200円です。") == ["費用は1200円です。"]
    assert mora_weight("1,200") == 5 and mora_weight("100分") == pytest.approx(3.7) and mora_weight("60%") == 9   # せんにひゃく
    assert mora_weight("９ｋｇ") == mora_weight("9kg") == 7 and mora_weight("0.5") == 6
    assert latin_words("SketchUpとBIMとPC、12mm") == ["SketchUp", "BIM"]     # 2 字の語と単位は、読み方が 1 通り
    assert mora_weight("SketchUp") < 8 < mora_weight("SketchUp", {"SketchUp": True})
    assert mora_weight("きょう") == 2 and mora_weight("がっこう") == 4 and mora_weight("。") > 0


# ---------------------------------------------------------------- ずれに気づく

def _sentences(parts, starts, end: float, moved: dict[int, float] | None = None) -> list[dict]:
    """正しい時刻の文（moved: {文の番号（0 から）: 秒} だけ、始まりをずらす）。"""
    texts = [s + "。" for s in _text(parts).split("。") if s]
    edges = [0.0, *[t - 0.1 for t in _sentence_starts(parts, starts)], end]
    for k, d in (moved or {}).items():
        edges[k] += d
    return [{"id": f"s01-{k + 1}", "scene": "s01", "paragraph": 1, "spoken": s, "start_sec": round(edges[k], 3),
             "end_sec": round(edges[k + 1], 3)} for k, s in enumerate(texts)]


def test_check_finds_the_sentence_that_runs_ahead_of_the_voice(tmp_path):
    rec, wav, starts = _item(tmp_path)
    runs = sync.item_silences(wav)
    assert check_sentences([_sentences(SPOKEN, starts, rec["audio_sec"])], runs) == []
    # 1 文だけの段落は、時刻が合成の記録から正確に決まる。声の長さが目安と合わなくても挙げない
    alone = [[dict(e, spoken=s)] for e, s in zip(_sentences(SPOKEN, starts, rec["audio_sec"]),
                                                 ["基礎をつくります。", "柱と梁と床が立ち上がります。", "屋根。", "設備と内装が入って完成です。"])]
    assert check_sentences(alone, runs) == []
    found = check_sentences([_sentences(SPOKEN, starts, rec["audio_sec"], {3: -1.07})], runs)   # 4 文目が約 1 秒早い
    shift = next(r for r in found if r["kind"] == "shift")
    assert shift["id"] == "s01-4" and shift["shift_sec"] == pytest.approx(1.07, abs=0.03)
    assert any(r["kind"] == "length" and r["id"] == "s01-3" and r["ratio"] < 0.7 for r in found)   # 長さでも分かる


def test_check_marks_what_it_cannot_decide():
    """同じ形の断片が並び、どちらの間が文の切れ目か決められないとき・切れ目に無音が無いとき。"""
    sents = [{"id": "a", "spoken": "ああああ、ああああ。", "start_sec": 0.0, "end_sec": 0.92},
             {"id": "b", "spoken": "ああああ、ああああ。", "start_sec": 0.92, "end_sec": 2.1}]
    found = check_sentences([sents], [(0.0, 0.05), (0.92, 1.04), (1.08, 1.2), (2.05, 2.1)])
    assert [(r["id"], r["kind"]) for r in found] == [("b", "unclear")]
    sents = [{"id": "a", "spoken": "あああああ。", "start_sec": 0.0, "end_sec": 1.05},
             {"id": "b", "spoken": "ううううう。", "start_sec": 1.05, "end_sec": 2.1}]
    found = check_sentences([sents], [(0.0, 0.05), (2.05, 2.1)])
    assert [(r["id"], r["kind"]) for r in found] == [("b", "no_gap")]


@needs_ffmpeg
def test_verify_reports_a_shifted_timeline_from_the_finished_mp4(tmp_path):
    """ほかの手順は中間データどおりに描けたかを見るだけ。speech は MP4 の声と比べるので、中間データの誤りに気づく。"""
    from explainer_reel_kit.interactive.render import Project, Renderer
    from explainer_reel_kit.interactive.verify import Verifier

    rec, wav, starts = _item(tmp_path)
    frames = math.ceil(rec["audio_sec"] * 30)
    video = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=black:s=64x36:r=30", "-i", str(wav),
                    "-frames:v", str(frames), "-c:a", "aac", str(video)], check=True)

    def run(moved, src=video):
        doc = timeline_doc(frames, scenes=[("s01", 0, frames)], cues=[],
                           sentences=_sentences(SPOKEN, starts, rec["audio_sec"], moved))
        v = Verifier(Renderer(Project(timeline=write_doc(tmp_path / "tl.json", doc))), src, tmp_path / "checks", log=lambda m: None)
        v.speech()
        v.report()
        return v.load()["speech"], (tmp_path / "checks" / "検証結果.md").read_text(encoding="utf-8")

    res, md = run(None)
    assert res["ok"] is True and res["boundaries"] == 3 and "| 声と文の時刻 | OK |" in md
    res, md = run({3: -1.07})
    assert res["ok"] is False and "s01-4" in md and "声より約 1.1 秒早い" in md and "--from export" in md
    mute = tmp_path / "mute.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-an", "-c:v", "copy", str(mute)], check=True)
    res, md = run(None, mute)
    assert res["ok"] is None and "| 声と文の時刻 | 省略 |" in md

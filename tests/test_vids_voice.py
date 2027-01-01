"""Google Vids の声（voice.engine: google-vids）。原稿の書き出し、音の取り込みと切り分け、速さの上限、社外秘の確かめ、erkit make。"""
from __future__ import annotations

import array
import json
import math
import re
import socket
import subprocess
import wave
from pathlib import Path

import pytest

from conftest import EXAMPLE, ROOT
from narration_fakes import FakeTTS
from reel_helpers import needs_ffmpeg

from explainer_reel_kit import config as kit_config
from explainer_reel_kit import doctor
from explainer_reel_kit import storyboard as sb
from explainer_reel_kit.cli import main as erkit
from explainer_reel_kit.narration import vids
from explainer_reel_kit.narration.adapter import storyboard_to_narration_input
from explainer_reel_kit.narration.errors import InputError, NarrationError, OverwriteRefusedError
from explainer_reel_kit.narration.synth import parse_input, run_synth
from explainer_reel_kit.narration.textproc import PronunciationDictionary
from explainer_reel_kit.reel.make import MakeError, MakeOptions, Maker

SAMPLE = ROOT / "samples" / "kansai-voice" / "kansai-voice.storyboard.md"
KORI = vids.VidsSettings("Kori", 1.15)
RATE = vids.SAMPLE_RATE
QUIET = lambda m: None  # noqa: E731


def _copy(tmp_path: Path, *changes: tuple[str, str]) -> Path:
    path = tmp_path / "sb" / SAMPLE.name
    path.parent.mkdir(exist_ok=True)
    text = SAMPLE.read_text(encoding="utf-8")
    for a, b in changes:
        assert text.count(a) >= 1, a
        text = text.replace(a, b, 1)
    path.write_text(text, encoding="utf-8")
    return path


def _speech(path: Path, lines: list[str], *, gap: float = 0.8, comma: float = 0.25, freq: float = 220.0) -> Path:
    """文ごとに高さの違う音（読点で短く、文の間で長く切れる）。Google Vids の音の代わり。"""
    out = array.array("h", [0] * int(0.3 * RATE))
    for k, line in enumerate(lines):
        for part in [p for p in re.split("[、。？]", line) if p]:
            f = freq + 40 * k
            out.extend(int((3000 + 600 * (k % 4)) * math.sin(2 * math.pi * f * i / RATE)) for i in range(int(len(part) * 0.12 * RATE)))
            out.extend([0] * int(comma * RATE))
        out.extend([0] * int((gap - comma) * RATE))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(out.tobytes())
    return path


def _lines(path: Path) -> list[str]:
    return [s.text for s in vids.storyboard_sentences(sb.load_storyboard(path))]


def _imported(tmp_path: Path, path: Path) -> Path:
    """取り込みまで済んだ置き場所。"""
    out = tmp_path / "vids"
    vids.import_audio(sb.load_storyboard(path), _speech(tmp_path / "all.wav", _lines(path)), out, KORI)
    return out


def _opts(path: Path, tmp_path: Path, **kw) -> MakeOptions:
    return MakeOptions(storyboard=path, output_root=tmp_path / "out", captures_root=tmp_path / "cap", **kw)


@pytest.fixture
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("ネットワークへつなごうとした")
    monkeypatch.setattr(socket.socket, "connect", refuse)


# ------------------------------------------------------------------ 台本・設定

def test_sample_passes_strict_check():
    assert erkit(["check", str(SAMPLE), "--strict"]) == 0


@pytest.mark.parametrize("change,needle", [
    (("confidentiality: general ", "confidentiality: confidential "), "区分が general"),
    (("confidentiality: general ", "# "), "区分が general"),          # 未記入も社外秘の扱い
    (("speed: 1.15", "speed: 1.26"), "1.0〜1.25"),
    (("speed: 1.15", "speed: 0.9"), "1.0〜1.25"),
    (("speaker: Kori", "speaker: 808373280"), "名前で書いてください"),
    (("schema_version: kit-1.3.0", "schema_version: kit-1.1.0"), "kit-1.3.0 以降"),
])
def test_check_rejects(tmp_path, change, needle):
    path = _copy(tmp_path, change)
    errors = sb.validate_storyboard(sb.load_storyboard(path), base_dir=path.parent).errors
    assert any(needle in e for e in errors), errors


def test_speed_and_voice_come_from_storyboard_then_config_then_default():
    cfg = kit_config.parse_config({"voice": {"google_vids": {"speaker": "romy", "speed": 1.2}}})
    assert vids.resolve_settings({}, cfg) == vids.VidsSettings("Romy", 1.2)
    assert vids.resolve_settings({"speaker": "Kori", "speed": 1.25}, cfg) == vids.VidsSettings("Kori", 1.25)
    assert vids.resolve_settings({"speaker": "Kori"}, kit_config.KitConfig()) == KORI
    with pytest.raises(InputError, match="声の名前がありません"):
        vids.resolve_settings({}, kit_config.KitConfig())
    for bad in ({"speed": 1.3}, {"speaker": 3}):
        with pytest.raises(kit_config.ConfigError, match="google_vids"):
            kit_config.parse_config({"voice": {"google_vids": bad}})
    assert kit_config.load_config(ROOT / "config" / "kit.example.yaml").voice_engine == "aivisspeech"


def test_aivisspeech_input_is_unchanged():
    """書かなければ今までどおり AivisSpeech。--engine で方法を替えたら、台本の声と速さ（別の方法のもの）は使わない。"""
    doc = sb.load_storyboard(EXAMPLE)
    assert storyboard_to_narration_input(doc) == storyboard_to_narration_input(doc, engine="aivisspeech")
    kansai = sb.load_storyboard(SAMPLE)
    data = storyboard_to_narration_input(kansai, engine="aivisspeech")
    assert data["speaker"] == kit_config.DEFAULT_SPEAKER and "speed" not in data and "engine" not in data
    assert storyboard_to_narration_input(kansai)["engine"] == "google-vids"


# ------------------------------------------------------------------ 社外秘・外へ出さない

@pytest.mark.parametrize("line", ["confidentiality: confidential ", "# "])
def test_confidential_never_reaches_vids(tmp_path, line, capsys):
    """台本に書いても、--engine・設定で選んでも、原稿を書き出す前・作る前に止まる。"""
    marked = _copy(tmp_path, ("confidentiality: general ", line))
    plain = tmp_path / "plain.storyboard.md"
    text = re.sub(r"voice:\n(  .*\n)+", "", marked.read_text(encoding="utf-8"))
    plain.write_text(text, encoding="utf-8")
    cfg = tmp_path / "kit.yaml"
    cfg.write_text("voice: {engine: google-vids, google_vids: {speaker: Kori}}\n", encoding="utf-8")
    root = ["--output-root", str(tmp_path / "out")]
    wav = _speech(tmp_path / "a.wav", ["あ。"])
    for path in (marked, plain):
        assert erkit(["voice", "vids-export", str(path), "--speaker", "Kori", *root]) == 2
        assert erkit(["voice", "vids-import", str(path), str(wav), "--speaker", "Kori", *root]) == 2
    assert erkit(["voice", "synth", str(plain), "--config", str(cfg), *root]) == 2
    assert erkit(["make", str(marked), *root]) == 2
    assert erkit(["make", str(plain), "--engine", "google-vids", "--speaker", "Kori", *root]) == 1
    assert erkit(["make", str(plain), "--config", str(cfg), *root]) == 1
    assert not (tmp_path / "out").exists()
    assert "社外秘" in capsys.readouterr().err


@pytest.mark.parametrize("other,stops", [("kansai-voice-sns", True), ("kansai", True), ("kansai-voice2", False)])
@pytest.mark.parametrize("line", ["confidentiality: confidential ", "# "])
def test_confidential_storyboard_of_the_same_subject_is_refused(tmp_path, capsys, other, stops, line):
    """本編と SNS 版のどちらかが社外秘なら、general の側の原稿も書き出さない。"""
    path = _copy(tmp_path)
    text = path.read_text(encoding="utf-8").replace("id: kansai-voice", f"id: {other}", 1).replace("confidentiality: general ", line, 1)
    (path.parent / "other.storyboard.md").write_text(text, encoding="utf-8")
    root = ["--output-root", str(tmp_path / "out")]
    assert erkit(["voice", "vids-export", str(path), *root]) == (2 if stops else 0)
    assert (tmp_path / "out").exists() is not stops
    if stops:
        assert "other.storyboard.md が社外秘" in capsys.readouterr().err
        assert erkit(["voice", "vids-import", str(path), str(_speech(tmp_path / "a.wav", _lines(path))), *root]) == 2
        assert not (tmp_path / "out").exists()


def test_unreadable_storyboard_beside_stops_the_export(tmp_path, capsys):
    path = _copy(tmp_path)
    (path.parent / "broken.storyboard.json").write_text("{", encoding="utf-8")
    assert erkit(["voice", "vids-export", str(path), "--output-root", str(tmp_path / "out")]) == 2
    assert "broken.storyboard.json" in capsys.readouterr().err and not (tmp_path / "out").exists()


def test_general_with_offline_is_allowed(tmp_path):
    """--offline: 取り込んだ音を読むだけなので、作れる。"""
    m = Maker(_opts(SAMPLE, tmp_path, offline=True, dry_run=True), log=QUIET)
    assert all(c["ok"] for c in m.guard_network(m.stages_to_run()))


# ------------------------------------------------------------------ 原稿の書き出し

def test_export_writes_one_sentence_per_line_and_sends_nothing(tmp_path, no_network):
    doc = sb.load_storyboard(SAMPLE)
    d = PronunciationDictionary({"関西弁": "かんさいべん"})
    res = vids.export_script(doc, tmp_path / "v", KORI, dictionary=d)
    lines = res.paste.read_text(encoding="utf-8").splitlines()
    assert len(lines) == len(res.sentences) == 8 and lines[3].startswith("かんさいべんっぽく")
    assert res.sentences[3].text.startswith("関西弁っぽく")   # 台本の文はそのまま（字幕・照らし合わせに使う）
    assert res.reread is None
    steps = (tmp_path / "v" / vids.STEPS_FILENAME).read_text(encoding="utf-8")
    assert "**Kori**" in steps and "1.15 倍" in steps and "Google に渡ります" in steps


def test_export_command_shows_the_place(tmp_path, capsys):
    assert erkit(["voice", "vids-export", str(SAMPLE), "--speaker", "romy", "--output-root", str(tmp_path)]) == 0
    assert (tmp_path / "vids" / "kansai-voice" / "Romy" / vids.PASTE_FILENAME).is_file()
    assert "Google に渡ります" in capsys.readouterr().out


# ------------------------------------------------------------------ 切り分け

#: 実際の声（27 秒）で測った無音の秒と、それに合わせた長さの文。読点の間（0.15〜0.44 秒）も混ざっている
MEASURED = [(1.68, 1.91), (3.31, 4.49), (6.11, 7.61), (8.22, 8.47), (9.92, 10.74), (11.5, 11.8), (13.2, 13.81), (14.54, 14.76),
            (15.89, 17.17), (19.06, 19.5), (20.41, 21.6), (23.57, 23.75), (24.68, 25.87), (26.29, 26.44), (27.12, 27.36)]
MEASURED_TEXTS = ["きょうは朝から晴れたので、ふとんを干した。", "にわにでて、そらをみてみよか。", "こっちは、はこのなかに本が二冊。",
                  "もういっこは、ガラスのびんのなかにクッキー。", "ほな、どっちから開けたろ？", "つくえのうえとたなのうえ、ふたつをみる。",
                  "はこのおおきさがちごても、入るのは、おなじかずだけやで。", "つづきは、またあしたな。"]


def test_split_finds_the_sentence_gaps_not_the_commas():
    cuts = vids.split_speech(MEASURED, 27.36, MEASURED_TEXTS)
    assert [c.end for c in cuts] == [3.31, 6.11, 9.92, 13.2, 15.89, 20.41, 24.68, 27.12]
    assert [c.start for c in cuts] == [0.0, 4.49, 7.61, 10.74, 13.81, 17.17, 21.6, 25.87]
    assert not any(c.marks for c in cuts)


def test_split_marks_what_is_doubtful_and_stops_when_a_sentence_is_missing():
    cuts = vids.split_speech([(1.0, 1.3), (2.3, 2.6)], 3.6, ["ああああああ。", "いいいいいい、いいいいいい。"])
    assert any("紛らわしい" in m for c in cuts for m in c.marks)
    with pytest.raises(InputError, match="文は 3 ですが、音の切れ目.*1 しかありません"):
        vids.split_speech([(1.0, 1.5)], 3.0, ["あ。", "い。", "う。"])
    with pytest.raises(InputError, match="声が見つかりません"):
        vids.split_speech([(0.0, 3.0)], 3.0, ["あ。"])


def _drop(runs, total, cuts, k):
    """k 番目（0 から）の文の声と、その隣の間が抜けた音の、無音の区間。"""
    a, b = (cuts[k].start, cuts[k + 1].start) if k + 1 < len(cuts) else (cuts[k - 1].end, cuts[k].end)
    return [(s, e) for s, e in runs if e <= a] + [(s - b + a, e - b + a) for s, e in runs if s >= b], total - b + a


def _double(runs, total, cuts, k):
    """k 番目（0 から）の文を 2 回読んだ音の、無音の区間。"""
    a, b = cuts[k].start, cuts[k].end
    d = b - a + 0.9
    again = [(b, b + 0.9)] + [(s + d, e + d) for s, e in runs if s >= a and e <= b]
    return sorted([(s, e) for s, e in runs if e <= b] + again + [(s + d, e + d) for s, e in runs if s >= b]), total + d


@pytest.mark.parametrize("change", [_drop, _double])
@pytest.mark.parametrize("k", range(8))
def test_split_marks_a_missing_or_doubled_sentence(change, k):
    """8 文のどれが抜けても、2 回読まれても、切れ目の数は足りてしまう。必ず印が付く。"""
    cuts = vids.split_speech(MEASURED, 27.36, MEASURED_TEXTS)
    runs, total = change(MEASURED, 27.36, cuts, k)
    assert any(c.marks for c in vids.split_speech(runs, total, MEASURED_TEXTS))


def test_split_uses_the_usual_speed_when_there_is_nothing_to_compare():
    """読み直しの 1 文だけの音: 比べる文が無いので、前に取り込んだ音の速さと比べる。"""
    text = ["ああああああああああ。"]
    assert not vids.split_speech([], 1.5, text, 0.15)[0].marks
    assert "長さが文と合わない" in vids.split_speech([], 4.0, text, 0.15)[0].marks


def test_parse_numbers():
    assert vids.parse_numbers("7, 1-3", 8) == [1, 2, 3, 7]
    for bad in ("0", "9", "3-1", "a", ""):
        with pytest.raises(InputError):
            vids.parse_numbers(bad, 8)


# ------------------------------------------------------------------ 取り込み

@needs_ffmpeg
def test_import_one_reread_sentence_keeps_the_others(tmp_path):
    path = _copy(tmp_path)
    out = tmp_path / "vids"
    vids.export_script(sb.load_storyboard(path), out, KORI)
    _imported(tmp_path, path)
    before = vids.load_voice(out)
    assert [c["text"] for c in before["sentences"]] == _lines(path)
    assert (out / vids.LISTEN_FILENAME).read_text(encoding="utf-8").count("<audio") == 8

    path = _copy(tmp_path, ("いつもの声でいくで。", "いつもの声で、いくで。"))
    doc = sb.load_storyboard(path)
    again = _speech(tmp_path / "again.wav", ["それ以外は、いつもの声で、いくで。"], freq=500)
    with pytest.raises(InputError, match="原稿を書き出した後に、台本の文が変わっています.*5 番"):
        vids.import_audio(doc, again, out, KORI, numbers=[5])
    res = vids.export_script(doc, out, KORI)
    assert res.reread_numbers == [5] and res.reread.read_text(encoding="utf-8") == "それ以外は、いつもの声で、いくで。\n"
    with pytest.raises(InputError, match=r"音の無い文がほかにもあります.*5（s02-2）"):
        vids.import_audio(doc, again, out, KORI, numbers=[7])
    after = vids.import_audio(doc, again, out, KORI, numbers=[5]).voice
    clips = [[c["clip"] for c in v["sentences"]] for v in (before, after)]
    assert [i for i, (a, b) in enumerate(zip(*clips), 1) if a != b] == [5]
    assert after["sentences"][4]["source"]["name"] == "again.wav"
    assert sorted(f"clips/{p.name}" for p in (out / "clips").iterdir()) == sorted(clips[1])   # 使わなくなった切り出しは残さない
    with pytest.raises(InputError, match="--force"):
        vids.import_audio(doc, again, out, KORI)   # 全部の取り込み直しは、黙って上書きしない


@needs_ffmpeg
def test_import_with_range_and_hand_written_cuts(tmp_path):
    path = _copy(tmp_path)
    doc, lines = sb.load_storyboard(path), _lines(path)
    one = _speech(tmp_path / "one.wav", lines)
    with wave.open(str(one)) as w:
        sec, data = w.getnframes() / RATE, w.readframes(w.getnframes())
    two = tmp_path / "two.wav"   # 別の声の後に続けて入っている
    with wave.open(str(two), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(data * 2)
    a = vids.import_audio(doc, one, tmp_path / "a", KORI).voice["sentences"]
    b = vids.import_audio(doc, two, tmp_path / "b", KORI, start=sec).voice["sentences"]
    assert [c["source"]["start"] for c in b] == pytest.approx([c["source"]["start"] + sec for c in a], abs=0.01)
    cuts = tmp_path / "b" / vids.CUTS_FILENAME
    cuts.write_text(re.sub(r"end: [\d.]+", f"end: {a[0]['source']['end'] + sec - 0.5:.2f}", cuts.read_text(encoding="utf-8"), count=1),
                    encoding="utf-8")
    c = vids.import_audio(doc, two, tmp_path / "b", KORI, start=sec, cuts=cuts, force=True).voice["sentences"]
    assert c[0]["sec"] == pytest.approx(b[0]["sec"] - 0.5, abs=0.02) and c[1]["sec"] == pytest.approx(b[1]["sec"], abs=0.02)
    cuts.write_text("cuts:\n  - {start: 0, end: 1}\n", encoding="utf-8")
    with pytest.raises(InputError, match="文の数（8）"):
        vids.import_audio(doc, two, tmp_path / "b", KORI, cuts=cuts, force=True)


@needs_ffmpeg
@pytest.mark.parametrize("k", range(8))
def test_nothing_is_made_while_a_sentence_may_be_missing(tmp_path, no_network, capsys, k):
    """1 文抜けた音: 取り込めても、確かめるまで voice synth も make も止まり、何も作らない。"""
    path, root = _copy(tmp_path), ["--output-root", str(tmp_path / "out")]
    lines = _lines(path)
    wav = _speech(tmp_path / "a.wav", lines[:k] + lines[k + 1:])
    assert erkit(["voice", "vids-import", str(path), str(wav), *root]) == 0
    assert "確かめるまで、動画は作れません" in capsys.readouterr().err
    made = sorted(p.name for p in (tmp_path / "out").iterdir())
    assert erkit(["voice", "synth", str(path), *root]) == 2
    assert "文と声がずれているかもしれない" in capsys.readouterr().err
    with pytest.raises(MakeError, match="文と声がずれているかもしれない.*全部聞いて.*--cuts.*cuts.yaml --force"):
        Maker(_opts(path, tmp_path), log=QUIET).execute()
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == made == ["vids"]


@needs_ffmpeg
def test_marked_voice_goes_on_after_a_person_checked_it(tmp_path, no_network, capsys):
    """抜けは無いが、文の間が読点の間と紛らわしい音。聞いて確かめ、表示されたとおりに取り込み直すと進める。"""
    path, root = _copy(tmp_path), ["--output-root", str(tmp_path / "out")]
    wav = _speech(tmp_path / "a.wav", _lines(path), gap=0.55, comma=0.5)
    assert erkit(["voice", "vids-import", str(path), str(wav), *root]) == 0
    capsys.readouterr()
    assert erkit(["voice", "synth", str(path), *root]) == 2
    shown = capsys.readouterr().err
    folder = vids.voice_dir(tmp_path / "out", "kansai-voice", "Kori")
    before = vids.load_voice(folder)
    capsys.readouterr()
    assert _run_shown(shown, wav) == 0
    assert "かもしれない" not in capsys.readouterr().err
    after = vids.load_voice(folder)
    assert [c["source"] for c in after["sentences"]] == [c["source"] for c in before["sentences"]]
    assert not any(c["marks"] for c in after["sentences"])
    assert erkit(["voice", "synth", str(path), *root]) == 0


def _run_shown(message: str, source: Path) -> int:
    """画面に出た取り込みのコマンドを、そのまま動かす（動画だけは、保存した場所のパスにする）。"""
    line = message[message.index("erkit voice vids-import"):].strip().splitlines()[0]
    argv = [a.replace("\0", " ") for a in re.sub(r"(['\"])(.*?)\1", lambda m: m.group(2).replace(" ", "\0"), line).split()[1:]]
    return erkit([str(source) if a == source.name else a for a in argv])


@needs_ffmpeg
@pytest.mark.parametrize("k", range(8))
def test_rereading_only_the_marked_sentences_does_not_clear_the_rest(tmp_path, k):
    """1 文抜けた音の、印の付いた文だけを読み直しても通さない（印の無い文もずれている）。"""
    path, out = _copy(tmp_path), tmp_path / "vids"
    doc, lines = sb.load_storyboard(path), _lines(path)
    res = vids.import_audio(doc, _speech(tmp_path / "bad.wav", lines[:k] + lines[k + 1:]), out, KORI)
    marked = [c["no"] for c in res.marked]
    assert marked and len(marked) < 8 and all(c["doubt"] for c in res.voice["sentences"])
    before = (out / vids.VOICE_FILENAME).read_bytes()
    again = _speech(tmp_path / "again.wav", [lines[n - 1] for n in marked])
    with pytest.raises(InputError, match="差し替えでは直りません。全部の文を Google Vids で作り直し、--force"):
        vids.import_audio(doc, again, out, KORI, numbers=marked)
    with pytest.raises(InputError, match="差し替えでは直りません"):   # 声を作る前、原稿を書き出すときにも止める
        vids.export_script(doc, out, KORI, numbers=marked)
    assert (out / vids.VOICE_FILENAME).read_bytes() == before
    fixed = vids.import_audio(doc, _speech(tmp_path / "good.wav", lines), out, KORI, force=True)
    assert not any(c["doubt"] for c in fixed.voice["sentences"])
    vids.ready_voice(out, vids.storyboard_sentences(doc), "Kori", path)


@needs_ffmpeg
def test_marked_reread_has_a_way_out(tmp_path, capsys):
    """一部の読み直しに印が付いたとき: 表示のコマンドか、その番号を全部含む音なら進める。足りなければ断る。全部の cuts.yaml は残る。"""
    path, out = _copy(tmp_path), tmp_path / "v i d s"   # 空白のあるパスでも、表示のコマンドは動く
    doc, lines = sb.load_storyboard(path), _lines(path)
    sents = vids.storyboard_sentences(doc)

    def part(name, numbers, **kw):
        return _speech(tmp_path / name, [lines[n - 1] for n in numbers], **kw)

    vids.import_audio(doc, _speech(tmp_path / "all.wav", lines), out, KORI)
    cuts = (out / vids.CUTS_FILENAME).read_bytes()
    close = part("close.wav", [3, 5], gap=0.55, comma=0.5)
    for way in ("shown", "remade", "more"):
        assert vids.import_audio(doc, close, out, KORI, numbers=[3, 5]).marked
        with pytest.raises(InputError, match="文と声がずれているかもしれない") as e:
            vids.ready_voice(out, sents, "Kori", path)
        with pytest.raises(InputError, match="（5 番）.*--sentences 3,5 で取り込みます"):
            vids.import_audio(doc, part("three.wav", [3]), out, KORI, numbers=[3])
        if way == "shown":
            assert _run_shown(str(e.value), close) == 0
        elif way == "remade":
            vids.import_audio(doc, part("good.wav", [3, 5]), out, KORI, numbers=[3, 5])
        else:
            vids.import_audio(doc, part("more.wav", [3, 5, 6]), out, KORI, numbers=[3, 5, 6])
        assert not any(c["doubt"] for c in vids.ready_voice(out, sents, "Kori", path)["sentences"])
    assert vids.import_audio(doc, part("one.wav", [3]), out, KORI, numbers=[3, 5]).marked   # 2 文のつもりが 1 文しかない
    assert (out / vids.CUTS_FILENAME).read_bytes() == cuts


@needs_ffmpeg
def test_old_cuts_are_not_used_for_a_new_recording(tmp_path):
    """作り直した音に前の cuts.yaml を当てると、ずれていても印が付かないので断る。"""
    path, out = _copy(tmp_path), tmp_path / "vids"
    doc, lines = sb.load_storyboard(path), _lines(path)
    vids.import_audio(doc, _speech(tmp_path / "bad.wav", lines[1:]), out, KORI)
    good = _speech(tmp_path / "good.wav", lines)
    with pytest.raises(InputError, match="別の音から作った切れ目"):
        vids.import_audio(doc, good, out, KORI, cuts=out / vids.CUTS_FILENAME, force=True)
    vids.import_audio(doc, good, out, KORI, force=True)


EDITS = {
    "直す": [("いつもの声でいくで。", "いつもの声で、いくで。")],
    "入れ替え": [("ひとつは、このパソコンの中で作る声。", "@@"), ("もうひとつは、グーグルのビッズで作る声。", "ひとつは、このパソコンの中で作る声。"),
             ("@@", "もうひとつは、グーグルのビッズで作る声。")],
}
CHANGED = {"直す": [5], "入れ替え": [2, 3]}


@needs_ffmpeg
@pytest.mark.parametrize("edit", EDITS)
@pytest.mark.parametrize("close", [False, True])   # True: 文の間が読点の間と紛らわしい音（切れ目の印も付く）
def test_old_recording_after_the_storyboard_changed(tmp_path, capsys, edit, close):
    """台本を直した・入れ替えた後に前と同じ音を取り込み直すと、何度くり返しても、--cuts を付けても止まる。"""
    path, out = _copy(tmp_path), tmp_path / "vids"
    wav = _speech(tmp_path / "all.wav", _lines(path), **({"gap": 0.55, "comma": 0.5} if close else {}))
    vids.import_audio(sb.load_storyboard(path), wav, out, KORI)
    path = _copy(tmp_path, *EDITS[edit])
    doc, sents, changed = sb.load_storyboard(path), vids.storyboard_sentences(sb.load_storyboard(path)), CHANGED[edit]
    cuts = out / vids.CUTS_FILENAME
    for given in (None, None, cuts, None, cuts, cuts):
        res = vids.import_audio(doc, wav, out, KORI, cuts=given, force=True)
        assert [c["no"] for c in res.voice["sentences"] if vids.CHANGED_MARK in c["marks"]] == changed
        with pytest.raises(InputError, match="かもしれない") as e:
            vids.ready_voice(out, sents, "Kori", path)
    assert f"作り直し、--sentences {','.join(map(str, changed))} で" in str(e.value)
    again = _speech(tmp_path / "again.wav", [sents[n - 1].text for n in changed])
    vids.import_audio(doc, again, out, KORI, numbers=changed)   # その文だけを作り直せば進める
    vids.ready_voice(out, sents, "Kori", path)
    vids.import_audio(doc, wav, out, KORI, cuts=cuts, force=True)   # 差し替えた後に前の音へ戻しても、忘れない
    with pytest.raises(InputError, match="かもしれない"):
        vids.ready_voice(out, sents, "Kori", path)


@needs_ffmpeg
def test_old_recording_goes_on_when_a_person_says_the_voice_still_fits(tmp_path, capsys):
    """書き方だけを直したときの出口: 聞いて確かめ、表示のコマンド（--voice-ok）で進める。その後は止まらない。"""
    out = _imported(tmp_path, _copy(tmp_path))
    path, wav = _copy(tmp_path, ("いつもの声でいくで。", "いつもの声で行くで。")), tmp_path / "all.wav"
    doc, sents = sb.load_storyboard(path), vids.storyboard_sentences(sb.load_storyboard(path))
    vids.import_audio(doc, wav, out, KORI, force=True)
    with pytest.raises(InputError, match="5 番は、声を作った後に台本の文が変わったか") as e:
        vids.ready_voice(out, sents, "Kori", path)
    with pytest.raises(InputError, match="--voice-ok の番号は、今回取り込む文に"):
        vids.import_audio(doc, wav, out, KORI, numbers=[5], voice_ok=[3])
    assert "--voice-ok 5" in str(e.value) and _run_shown(str(e.value), wav) == 0
    vids.ready_voice(out, sents, "Kori", path)
    vids.import_audio(doc, wav, out, KORI, force=True)
    vids.ready_voice(out, sents, "Kori", path)
    assert erkit(["voice", "vids-import", str(path), str(wav), "--vids-dir", str(out), "--force", "--voice-ok", "9"]) == 2
    assert "--voice-ok の番号は 1〜8" in capsys.readouterr().err


@needs_ffmpeg
def test_old_recording_after_a_sentence_was_removed(tmp_path):
    """文を消した後に前の音を取り込み直すと、1 つの文に 2 文ぶんの声が入る。--cuts を付けても止まり、元の台本に戻せば進める。"""
    first = _copy(tmp_path)
    out, wav, doc8 = _imported(tmp_path, first), tmp_path / "all.wav", sb.load_storyboard(first)
    path = _copy(tmp_path, ("ひとつだけ、約束があるねん。", ""))
    doc = sb.load_storyboard(path)
    for cuts in (None, out / vids.CUTS_FILENAME, out / vids.CUTS_FILENAME):
        res = vids.import_audio(doc, wav, out, KORI, cuts=cuts, force=True)
        assert any(vids.CHANGED_MARK in c["marks"] for c in res.voice["sentences"])
        with pytest.raises(InputError, match="かもしれない"):
            vids.ready_voice(out, vids.storyboard_sentences(doc), "Kori", path)
    assert vids.import_audio(doc8, wav, out, KORI, force=True).marked == []
    vids.ready_voice(out, vids.storyboard_sentences(doc), "Kori", path)   # 8 文で取り込み、文を消しただけなら、残りの文の音を使う


@needs_ffmpeg
def test_recording_with_a_missing_sentence_can_be_used_for_what_it_holds(tmp_path):
    """2 文のつもりで 1 文しかない音: その 1 文だけとして取り込み直すとき、前の怪しい切れ目の記録で止めない。"""
    path = _copy(tmp_path)
    doc, lines, out = sb.load_storyboard(path), _lines(path), _imported(tmp_path, path)
    one = _speech(tmp_path / "one.wav", [lines[2]])
    assert vids.import_audio(doc, one, out, KORI, numbers=[3, 4]).marked
    vids.import_audio(doc, _speech(tmp_path / "two.wav", lines[2:4]), out, KORI, numbers=[3, 4])
    assert vids.import_audio(doc, one, out, KORI, numbers=[3]).marked == []


@needs_ffmpeg
def test_part_of_the_old_recording_is_remembered_by_time(tmp_path):
    """--start と --end で前の音の一部だけを渡しても、前の文を覚えている。"""
    path = _copy(tmp_path)
    out = _imported(tmp_path, path)
    at = vids.load_voice(out)["sentences"][4]["source"]
    path = _copy(tmp_path, *EDITS["直す"])
    res = vids.import_audio(sb.load_storyboard(path), tmp_path / "all.wav", out, KORI, numbers=[5],
                            start=at["start"] - 0.2, end=at["end"] + 0.2)
    assert res.marked[0]["marks"] == [vids.CHANGED_MARK]


@needs_ffmpeg
def test_records_made_before_this_check_still_work(tmp_path):
    """前の文の記録が無い voice.json・cuts.yaml（前の版で取り込んだもの）も読み、今ある文から記録を始める。"""
    path = _copy(tmp_path)
    out = _imported(tmp_path, path)
    voice = json.loads((out / vids.VOICE_FILENAME).read_text(encoding="utf-8"))
    del voice["recordings"]
    for c in voice["sentences"]:
        del c["spoken"]
    (out / vids.VOICE_FILENAME).write_text(json.dumps(voice, ensure_ascii=False), encoding="utf-8")
    cuts = out / vids.CUTS_FILENAME
    cuts.write_text(re.sub(r", text: \".*?\"", "", cuts.read_text(encoding="utf-8")), encoding="utf-8")
    vids.ready_voice(out, vids.storyboard_sentences(sb.load_storyboard(path)), "Kori", path)
    path = _copy(tmp_path, *EDITS["入れ替え"])
    res = vids.import_audio(sb.load_storyboard(path), tmp_path / "all.wav", out, KORI, cuts=cuts, force=True)
    assert [c["no"] for c in res.marked] == [2, 3]


@needs_ffmpeg
def test_changed_storyboard_while_the_voice_is_doubtful(tmp_path):
    """確かめていない音があるまま台本を直したら、読み直しの原稿に、確かめていない文も入れる。"""
    path, out = _copy(tmp_path), tmp_path / "vids"
    lines = _lines(path)
    vids.import_audio(sb.load_storyboard(path), _speech(tmp_path / "bad.wav", lines[:3] + lines[4:]), out, KORI)
    path = _copy(tmp_path, ("いつもの声でいくで。", "いつもの声で、いくで。"))
    doc = sb.load_storyboard(path)
    assert vids.export_script(doc, out, KORI).reread_numbers == list(range(1, 9))
    vids.import_audio(doc, _speech(tmp_path / "new.wav", _lines(path)), out, KORI, numbers=range(1, 9))
    vids.ready_voice(out, vids.storyboard_sentences(doc), "Kori", path)


@needs_ffmpeg
def test_removed_sentence_keeps_the_other_recordings(tmp_path):
    path = _copy(tmp_path)
    out, before = _imported(tmp_path, path), _lines(path)
    path = _copy(tmp_path, ("ひとつだけ、約束があるねん。", ""))
    sents = vids.storyboard_sentences(sb.load_storyboard(path))
    voice = vids.ready_voice(out, sents, "Kori", path)
    assert [c["text"] for c in voice["sentences"]] == before[:5] + before[6:]
    assert [c["no"] for c in voice["sentences"]] == list(range(1, 8))
    assert len(_synth(path, out, tmp_path / "n")["items"]) > 1


@needs_ffmpeg
def test_other_voice_and_broken_record(tmp_path):
    path = _copy(tmp_path)
    doc, out = sb.load_storyboard(path), _imported(tmp_path, path)
    with pytest.raises(InputError, match="Romy の文を混ぜられません"):
        vids.import_audio(doc, tmp_path / "all.wav", out, vids.VidsSettings("Romy", 1.15), numbers=[1])
    (out / vids.VOICE_FILENAME).write_text("{}", encoding="utf-8")
    with pytest.raises(InputError, match="記録の形が違います"):
        vids.import_audio(doc, tmp_path / "all.wav", out, KORI, numbers=[1])
    vids.import_audio(doc, tmp_path / "all.wav", out, KORI, force=True)   # 全部なら、壊れた記録があっても取り込める
    vids.ready_voice(out, vids.storyboard_sentences(doc), "Kori", path)


# ------------------------------------------------------------------ 場面ごとの WAV

def _synth(path: Path, folder: Path, out: Path, speed: float = 1.15, **kw) -> dict:
    settings = vids.VidsSettings("Kori", speed)
    data = storyboard_to_narration_input(sb.load_storyboard(path))
    return vids.make_vids(vids.vids_narration(data, settings), out, folder, path, log=QUIET, **kw)


def _crossings(path: Path) -> float:
    """1 秒あたりの、符号の変わる回数（音の高さの目安。無音は数えない）。"""
    with wave.open(str(path)) as w:
        s = array.array("h")
        s.frombytes(w.readframes(w.getnframes()))
    loud = [v for v in s if abs(v) > 0]
    return sum(1 for a, b in zip(loud, loud[1:]) if (a < 0) != (b < 0)) / (len(loud) / RATE)


@needs_ffmpeg
def test_speed_shortens_the_voice_without_changing_the_pitch(tmp_path, no_network):
    path = _copy(tmp_path)
    folder = _imported(tmp_path, path)
    slow, fast = _synth(path, folder, tmp_path / "x1", 1.0), _synth(path, folder, tmp_path / "x125", 1.25)
    assert (slow["engine"], slow["speaker"], fast["speed"]) == ("google-vids", "Kori", 1.25)
    a, b = slow["items"][0], fast["items"][0]   # intro は 1 文（文と文の間が入らない）
    assert b["audio_sec"] == pytest.approx(a["audio_sec"] / 1.25, rel=0.03)
    assert _crossings(tmp_path / "x125" / "intro.wav") == pytest.approx(_crossings(tmp_path / "x1" / "intro.wav"), rel=0.05)
    s01 = fast["items"][1]
    assert len(s01["paragraph_starts_sec"]) == 2 and s01["chunk_sentences"] == [1, 1]


@needs_ffmpeg
def test_level_differences_between_sentences_are_reduced(tmp_path):
    path = _copy(tmp_path)
    clips = vids.load_voice(_imported(tmp_path, path))["sentences"]
    fixed = [c["level_db"] + g for c, g in zip(clips, vids.level_gains(clips))]
    spread = max(c["level_db"] for c in clips) - min(c["level_db"] for c in clips)
    assert spread > 3 and max(fixed) - min(fixed) < 1
    assert all(c["peak_db"] + g <= vids.LEVEL_PEAK_DB + 0.01 for c, g in zip(clips, vids.level_gains(clips)) if g > 0)


@needs_ffmpeg
def test_vids_and_aivisspeech_wavs_are_not_mixed(tmp_path):
    path = _copy(tmp_path)
    folder, out = _imported(tmp_path, path), tmp_path / "n"
    _synth(path, folder, out)
    _synth(path, folder, out)   # 取り込んだ音からは、いつでも作り直せる（読み直しを見落とさない）
    plain = parse_input(storyboard_to_narration_input(sb.load_storyboard(path), engine="aivisspeech"))
    with pytest.raises(OverwriteRefusedError):
        run_synth(plain, out, FakeTTS(), log=QUIET)
    tts = FakeTTS()
    run_synth(plain, tmp_path / "other", tts, reuse_from=out, log=QUIET)
    assert len(tts.spoken) == 8 - 1   # s03 の 2 文は 1 つの分割。ほかはすべて合成する
    run_synth(plain, out, FakeTTS(), force=True, log=QUIET)
    with pytest.raises(OverwriteRefusedError):
        _synth(path, folder, out)
    _synth(path, folder, out, force=True)


@needs_ffmpeg
def test_changed_storyboard_stops_before_making(tmp_path):
    folder = _imported(tmp_path, _copy(tmp_path))
    path = _copy(tmp_path, ("約束があるねん。", "約束があるんや。"))
    with pytest.raises(InputError, match="取り込んだ後に、台本の文が変わっています.*6 番（s03-1）"):
        _synth(path, folder, tmp_path / "n")
    assert not (tmp_path / "n").exists()


@needs_ffmpeg
def test_slot_that_needs_more_than_the_limit_says_so(tmp_path):
    from explainer_reel_kit.narration.fit import fit_slots

    path = _copy(tmp_path)
    _synth(path, _imported(tmp_path, path), tmp_path / "n")
    with pytest.raises(NarrationError, match="話速では収まりません.*上限は 1.25"):
        fit_slots(tmp_path / "n", {"s03": 2.0}, speed=1.15, max_speed=1.25, log=QUIET)
    with pytest.raises(NarrationError, match="話速を上げる"):
        fit_slots(tmp_path / "n", {"s03": 2.0}, speed=1.15, log=QUIET)


# ------------------------------------------------------------------ erkit voice・erkit make

@needs_ffmpeg
def test_commands_from_export_to_durations(tmp_path, no_network, capsys):
    path, root = _copy(tmp_path), ["--output-root", str(tmp_path / "out")]
    assert erkit(["voice", "synth", str(path), *root]) == 2   # まだ取り込んでいない
    assert "vids-export" in capsys.readouterr().err and not (tmp_path / "out").exists()
    assert erkit(["voice", "vids-export", str(path), *root]) == 0
    wav = _speech(tmp_path / "a.wav", _lines(path))
    assert erkit(["voice", "vids-import", str(path), str(wav), *root]) == 0
    assert erkit(["voice", "synth", str(path), *root]) == 0
    out = tmp_path / "out" / "voice" / "kansai-voice"
    assert json.loads((out / "durations.json").read_text(encoding="utf-8"))["speaker"] == "Kori"
    assert erkit(["voice", "synth", str(path), "--dictionary", "architecture", *root]) == 2
    assert erkit(["voice", "synth", str(out / "narration-input.json"), *root]) == 2   # 台本からだけ作る
    assert erkit(["voice", "review", str(path), "--run", str(out), "--no-transcribe"]) == 0
    assert erkit(["voice", "kana", str(path)]) == 2
    assert "調べられません" in capsys.readouterr().err


@pytest.mark.parametrize("argv,needle", [
    (["--speaker", "Kori", "--engine", "aivisspeech"], "声の名前です"),
    (["--vids-dir", "x", "--engine", "aivisspeech"], "google-vids のときだけ"),
    (["--speaker", "7"], "名前で書いてください"),
    (["--engine-url", "http://127.0.0.1:1"], "使いません"),
    (["--silent", "--vids-dir", "x"], "一緒に指定できません"),
])
def test_make_rejects_mixed_up_voice_options(tmp_path, argv, needle, capsys):
    assert erkit(["make", str(SAMPLE), "--output-root", str(tmp_path / "out"), *argv]) == 2
    assert needle in capsys.readouterr().err and not (tmp_path / "out").exists()


def test_make_without_imported_voice_makes_nothing(tmp_path):
    logs: list[str] = []
    m = Maker(_opts(SAMPLE, tmp_path), log=logs.append)
    with pytest.raises(MakeError, match="まだ取り込んでいません.*vids-export.*vids-import"):
        m.execute()
    assert not (tmp_path / "out").exists()


def test_resume_command_carries_the_voice(tmp_path):
    m = Maker(_opts(EXAMPLE, tmp_path, engine="google-vids", speaker="Romy", vids_dir=tmp_path / "v"), log=QUIET)
    assert m.vids == vids.VidsSettings("Romy", 1.15) and m.credit is None
    for text in ("--engine google-vids", "--speaker Romy", "--vids-dir"):
        assert text in m.command("voice")


@needs_ffmpeg
def test_make_reaches_mp4_with_subtitles(tmp_path, no_network):
    """見本の台本を、取り込んだ音から MP4 まで。字幕は元の書き方、場面の長さは取り込んだ音に合う。"""
    path = _copy(tmp_path)
    folder = _imported(tmp_path, path)
    res = Maker(_opts(path, tmp_path, vids_dir=folder), log=QUIET).execute()
    assert res.status == "done" and res.run["stages"]["verify"]["status"] == "ok"
    assert res.run["engine"] == {"name": "google-vids", "url": None, "dir": str(folder), "speed": 1.15}
    assert res.run["speaker"] == "Kori" and res.run["warnings"] == []
    srt = Path(res.run["files"]["srt"]).read_text(encoding="utf-8")
    assert "Google Vids" in srt and "グーグル" not in srt
    d = json.loads((res.out_dir / "work" / "narration" / "durations.json").read_text(encoding="utf-8"))
    total = sum(i["slide_sec"] for i in d["items"])
    sec = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                res.run["files"]["mp4"]], capture_output=True, text=True, check=True).stdout)
    assert sec == pytest.approx(total, abs=0.3)


def test_voice_list_and_doctor_do_not_look_for_an_engine(tmp_path, no_network, capsys):
    assert erkit(["voice", "list", "--engine", "google-vids"]) == 0
    assert "Kori" in capsys.readouterr().out
    rows = doctor.check_engine("google-vids", None, 1)
    assert [r.status for r in rows] == [doctor.SKIP, doctor.SKIP]


def test_folder_name_is_separate_for_each_voice(tmp_path):
    a, b = (vids.voice_dir(tmp_path, "x", v) for v in ("Kori", "Romy"))
    assert a != b and a.parent == b.parent

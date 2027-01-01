"""Google Vids の声（voice.engine: google-vids）。人が Google Vids で作った音を取り込んで、ナレーションにする。

Google Vids の声はブラウザの画面で作るもので、キットから呼ぶ口は無い（画面の自動の操作・有料の API は入れていない）。
そのため、エンジンにつなぐ代わりに、次の 2 つのコマンドで受け渡す。

1. ``erkit voice vids-export <台本>``: そのまま貼れる原稿（1 文 1 行）と手順を書き出す
2. 人が Google Vids で声を作り、MP4 に書き出す
3. ``erkit voice vids-import <台本> <音>``: 音を文ごとに切り分けて ``voice.json`` と ``clips/`` に置く

``erkit make``・``erkit voice synth`` は、取り込んだ音から場面ごとの WAV と durations.json を作る。その後の段（字幕・場面の
時間合わせ・音量そろえ・書き出し）は、ほかの声と同じものを使う。

- 置き場所: ``<出力先のルート>/vids/<台本の id>/<声>/``（声ごとに分けるので、Kori と Romy を両方置ける）
- 原稿が Google に渡るので、区分が ``general`` の台本だけで使える（未記入も confidential の扱い）
- 速さは 1.0〜1.25 倍（既定 1.15 倍）。高さを変えずに速める（ffmpeg の atempo）。範囲の外は止める
- 取り込んだ音は、いつも ``voice.json`` から作り直す（同じ文の読み直しを、前の WAV の使い回しで見落とさないため）
"""
from __future__ import annotations

import array
import dataclasses
import difflib
import hashlib
import html
import io
import json
import math
import re
import subprocess
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

import yaml

from .. import storyboard as sb
from ..storyboard import (VIDS_ENGINE, VIDS_MAX_SPEED, VIDS_MIN_SPEED, VIDS_SPEED, VIDS_VOICES, vids_speed_error,
                          vids_speaker_error)
from .errors import InputError, NarrationError, OutputError
from .fit import silences
from .synth import DURATIONS_FILENAME, NarrationInput, _atomic_write, parse_input, run_synth
from .textproc import DEFAULT_MAX_CHARS, PronunciationDictionary, split_chunk_sentences, split_sentences
from .tts import EngineInfo, Voice

SAMPLE_RATE = 44100
VOICE_FORMAT, VOICE_VERSION = "explainer-reel-kit/vids-voice", 1
VOICE_FILENAME = "voice.json"
SCRIPT_FILENAME = "script.json"
PASTE_FILENAME = "原稿_貼り付け用.txt"
REREAD_FILENAME = "原稿_読み直し.txt"
STEPS_FILENAME = "手順.md"
CUTS_FILENAME = "cuts.yaml"
REREAD_CUTS_FILENAME = "cuts_読み直し.yaml"   # --sentences で取り込んだ分。全部の cuts.yaml は残す
LISTEN_FILENAME = "listen.html"
CHANGED_MARK = "同じ音なのに、台本の文が変わっている"

# 切り分け
MIN_GAP_SEC = 0.15          # 文の切れ目になりうる無音
LEAD_SEC, TAIL_SEC = 0.03, 0.08   # 声の前後に残す長さ
FADE_IN_SEC, FADE_OUT_SEC = 0.006, 0.024
# 選んだ切れ目の無音が、次のどれかより短ければ「切れ目が紛らわしい」。文が抜けると、代わりに読点の間が選ばれるため。
# 実際の声 4 つでは、文の間が 0.60 秒以上（真ん中の値の 0.51 倍以上）、読点の間が 0.44 秒以下だった
CLOSE_GAP_RATIO = 1.3       # 選ばなかった無音（読点の間）のうち、いちばん長いもののこの倍
SHORT_GAP_RATIO = 0.45      # 選んだ切れ目の真ん中の値のこの倍
SHORT_GAP_SEC = 0.5          # 逆に、文の中にこれ以上の無音が残れば「文の中の間が長い」
ODD_RATE = 1.7              # 1 字あたりの秒が、真ん中の値のこの倍（か逆数）を外れたら「長さが合わない」

# 並べるとき
PAUSE_MIN_SEC, PAUSE_MAX_SEC, PAUSE_DEFAULT_SEC = 0.2, 0.6, 0.35   # 同じ場面の文と文の間（速さをかけた後の秒）
LEVEL_RANGE_DB = 4.0        # 文ごとの音量のばらつきを直す幅
LEVEL_PEAK_DB = -1.0        # 直した後の山の上限（全体の音量そろえは、音声の合成の段）


# ------------------------------------------------------------------ 設定・文

@dataclass(frozen=True)
class VidsSettings:
    speaker: str
    speed: float


def resolve_settings(voice: Mapping[str, Any] | None, cfg: Any, speaker: Any = None) -> VidsSettings:
    """声の名前と速さ: 引数 ＞ 台本の voice ＞ 設定の voice.google_vids ＞ 既定（速さだけ）。範囲の外は InputError。"""
    voice = voice or {}
    name = speaker if speaker is not None else voice.get("speaker")
    if name is None:
        name = cfg.vids_speaker
    if name is None:
        raise InputError("Google Vids の声の名前がありません。台本の voice.speaker（または設定の voice.google_vids.speaker、"
                         f"--speaker）に書いてください（{voices_text()}）")
    problem = vids_speaker_error(name)
    if problem:
        raise InputError(problem)
    speed = voice.get("speed")
    if speed is None:
        speed = cfg.vids_speed if cfg.vids_speed is not None else VIDS_SPEED
    problem = vids_speed_error(speed)
    if problem:
        raise InputError(problem)
    return VidsSettings(canonical_voice(str(name)), float(speed))


def canonical_voice(name: str) -> str:
    name = " ".join(name.split())
    return next((k for k in VIDS_VOICES if k.casefold() == name.casefold()), name)


def voices_text() -> str:
    return "、".join(f"{k}: {v}" for k, v in VIDS_VOICES.items())


def require_general(doc: Mapping[str, Any]) -> None:
    """原稿が Google に渡るので、区分が general の台本だけ。"""
    if sb.confidentiality(doc) != sb.GENERAL:
        raise InputError(
            "この台本は社外秘（confidential）の扱いです。Google Vids の声は、ナレーションの原稿を Google に渡すため使えません。"
            " 声を AivisSpeech（voice.engine: aivisspeech。この PC の中だけで作る）にしてください"
            "（公開済みの情報だけの台本なら、人が確かめて confidentiality: general と書く）")


def require_general_subject(doc: Mapping[str, Any], storyboard: Path) -> None:
    """同じフォルダにある同じ題材の台本（本編 ``x`` と ``x-sns``）も general か。片方が社外秘なら、原稿を Google に渡さない。"""
    require_general(doc)
    try:
        path = sb.confidential_sibling(doc["reel"]["id"], Path(storyboard).parent)
    except sb.UnreadableSibling as e:
        raise InputError(str(e)) from e
    if path is not None:
        raise InputError(f"同じ題材の台本 {path.name} が社外秘（confidential）の扱いです。Google Vids の声は、原稿を Google に渡すため使えません。"
                         " 声を AivisSpeech（voice.engine: aivisspeech）にしてください（区分を general に変えるのは人だけです）")


def voice_dir(root: Path, reel_id: str, speaker: str) -> Path:
    """取り込んだ音の置き場所: <出力先のルート>/vids/<台本の id>/<声>/"""
    return Path(root) / "vids" / reel_id / speaker.replace(" ", "-")


@dataclass(frozen=True)
class Sentence:
    no: int        # 台本の始めからの番号（1 から）
    item: str      # intro / シーンの id / outro
    label: str     # 場面の中の番号（s02-1。erkit voice review と同じ）
    text: str


def sentences_of(items: Sequence[tuple[str, str]]) -> list[Sentence]:
    """(item の id, ナレーション) の並び → 文の並び。文の分け方は、合成と同じ（textproc）。"""
    out: list[Sentence] = []
    for item, text in items:
        out += [Sentence(len(out) + i, item, f"{item}-{i}", s) for i, s in enumerate(split_sentences(text), 1)]
    return out


def storyboard_sentences(doc: Mapping[str, Any]) -> list[Sentence]:
    nodes = [("intro", doc["intro"])] + [(s["id"], s) for s in doc["scenes"]] + [("outro", doc["outro"])]
    return sentences_of([(sid, str(n.get("narration") or "")) for sid, n in nodes])


def parse_numbers(text: str, count: int, flag: str = "--sentences") -> list[int]:
    """``--sentences 3,7-9`` → [3, 7, 8, 9]。"""
    out: set[int] = set()
    for part in text.split(","):
        m = re.fullmatch(r"\s*(\d+)(?:\s*-\s*(\d+))?\s*", part)
        if not m:
            raise InputError(f"{flag} は 3,7-9 のように書いてください: {text}")
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if not 1 <= a <= b <= count:
            raise InputError(f"{flag} の番号は 1〜{count} にしてください: {part.strip()}")
        out |= set(range(a, b + 1))
    return sorted(out)


# ------------------------------------------------------------------ 原稿の書き出し

def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise InputError(f"記録を読めません: {path}: {e}") from e


def _write_text(path: Path, text: str) -> None:
    _atomic_write(path, text.encode("utf-8"))


def _mkdir(path: Path) -> None:
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise OutputError(f"フォルダを作れません: {path}: {e}") from e


@dataclass(frozen=True)
class Exported:
    out: Path
    sentences: list[Sentence]
    paste: Path                 # 全部の原稿
    reread: Path | None         # 読み直す文だけの原稿（取り込んだ音があるとき・--sentences のとき）
    reread_numbers: list[int]


def export_script(doc: Mapping[str, Any], out: Path, settings: VidsSettings, *,
                  dictionary: PronunciationDictionary | None = None, numbers: Sequence[int] | None = None) -> Exported:
    """貼り付け用の原稿・手順・文の一覧を書く。取り込んだ音がもうあれば、変わった文だけの原稿も書く。"""
    require_general(doc)
    dictionary = dictionary or PronunciationDictionary.empty()
    sents = storyboard_sentences(doc)
    if not sents:
        raise InputError("ナレーションの文がありません")
    _mkdir(out)
    paste = {s.no: dictionary.apply(s.text) for s in sents}
    if (out / VOICE_FILENAME).is_file():
        voice = load_voice(out)
        if numbers is None:
            kept = _match([s.text for s in sents], [c["text"] for c in voice["sentences"]])
            numbers = [s.no for s in sents if s.no - 1 not in kept]
            if numbers:   # 確かめていない文が残っていると差し替えられないので、一緒に作り直す
                numbers = sorted(set(numbers) | _doubtful(sents, voice))
        elif numbers:
            _refuse_left_doubtful(out, voice, sents, numbers)
    _write_text(out / PASTE_FILENAME, "".join(f"{paste[s.no]}\n" for s in sents))
    reread = out / REREAD_FILENAME
    if numbers:
        _write_text(reread, "".join(f"{paste[n]}\n" for n in numbers))
    elif reread.exists():
        reread.unlink()
    _write_text(out / SCRIPT_FILENAME, json.dumps(
        {"format": "explainer-reel-kit/vids-script", "version": 1, "reel_id": doc["reel"]["id"], "voice": settings.speaker,
         "sentences": [{"no": s.no, "id": s.label, "text": s.text, "paste": paste[s.no]} for s in sents]},
        ensure_ascii=False, indent=2) + "\n")
    _write_text(out / STEPS_FILENAME, _steps(doc, settings, sents, paste, list(numbers or [])))
    return Exported(out, sents, out / PASTE_FILENAME, reread if numbers else None, list(numbers or []))


def _steps(doc: Mapping[str, Any], settings: VidsSettings, sents: list[Sentence], paste: Mapping[int, str],
           numbers: list[int]) -> str:
    table = "".join(f"| {s.no} | {s.label} | {paste[s.no]} |\n" for s in sents)
    again = ""
    if numbers:
        joined = ",".join(map(str, numbers))
        again = (f"\n## 読み直す文だけを作るとき\n\n`{REREAD_FILENAME}`（{joined} 番）だけを貼って声を作り、"
                 f"取り込むときに `--sentences {joined}` を付けます。ほかの文は、前に取り込んだ音をそのまま使います。\n")
    return f"""# Google Vids で声を作る手順（{doc["reel"]["id"]}・{settings.speaker}）

この原稿は Google に渡ります。公開してよい情報だけかを、貼る前に確かめてください。

1. Google Vids で新しい動画を作り、場面を 1 つにします
2. ナレーションの欄に `{PASTE_FILENAME}` の中身を全部貼ります（1 文 1 行。改行は残す）
3. 声を **{settings.speaker}** にして、ナレーションを入れます。速さは Vids では変えません（キットが {settings.speed:g} 倍にします）
4. 動画を MP4 で書き出し、この PC に保存します
5. 取り込みます: `erkit voice vids-import 台本のパス 保存した動画のパス`
6. `{LISTEN_FILENAME}` を開き、**全部の文を聞いて**、抜け・順番・読み違い・切れ目を確かめます（順番が入れ替わった音は、キットでは見つけられません）

読み違えた文は、漢字をかなにする・読点を足すなどして、その文だけ作り直せます。台本を直してから、もう一度原稿を書き出してください
（画面の字幕は、段落の後の `<!-- subtitle: … -->` で元の書き方のままにできます）。
{again}
## 文の一覧

| 番号 | 場面 | 貼り付ける文 |
|---|---|---|
{table}"""


# ------------------------------------------------------------------ 音の読み込みと切り分け

def _ffmpeg(cmd: list[str], what: str) -> subprocess.CompletedProcess:
    try:
        res = subprocess.run(cmd, capture_output=True)
    except FileNotFoundError as e:
        raise NarrationError(f"ffmpeg がありません（{what}に使います）。erkit doctor で確かめてください") from e
    if res.returncode != 0:
        raise NarrationError(f"{what}に失敗しました: {res.stderr.decode('utf-8', 'replace').strip()[-600:]}")
    return res


def decode(source: Path, out: Path, *, ffmpeg: str = "ffmpeg", start: float | None = None, end: float | None = None) -> None:
    """動画・音のファイルの音を、44.1 kHz モノラル 16 bit の WAV にする（start・end は元の秒）。"""
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(source), "-map", "0:a:0"]
    if start:
        cmd += ["-ss", f"{start:.3f}"]
    if end is not None:
        cmd += ["-to", f"{end:.3f}"]
    _ffmpeg(cmd + ["-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le", str(out)], f"音の読み込み（{source.name}）")


def captions_of(source: Path, ffmpeg: str = "ffmpeg") -> str | None:
    """動画に入っている自動の字幕（機械の聞き取り）。無ければ None。確かめの参考にだけ使う。"""
    try:
        res = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(source), "-map", "0:s:0", "-f", "srt", "-"],
                             capture_output=True)
    except OSError:
        return None
    if res.returncode != 0:
        return None
    lines = [ln.strip() for ln in res.stdout.decode("utf-8", "replace").splitlines()]
    return "".join(ln for ln in lines if ln and not ln.isdigit() and "-->" not in ln) or None


_KANJI = re.compile(r"[一-鿿々〆ヶ0-9０-９]")
_MARK = re.compile(r"[\s、。，．,.!?！？「」『』（）()・…]")


def weight(text: str) -> float:
    """読む長さの目安（漢字・数字は 1 字で約 2 拍、記号は間の分だけ）。"""
    return max(sum(1.9 if _KANJI.match(c) else 0.4 if _MARK.match(c) else 1.0 for c in text), 1.0)


@dataclass(frozen=True)
class Cut:
    start: float       # 元のファイルの秒（声の始まり）
    end: float
    marks: tuple[str, ...] = ()


def split_speech(runs: Sequence[tuple[float, float]], total: float, texts: Sequence[str],
                 usual_rate: float | None = None) -> list[Cut]:
    """無音の区間と文の並びから、文ごとの区間を決める。

    文の数 − 1 個の切れ目を、無音の長さと、文の長さ（字数の目安）への合い方の両方で選ぶ。
    usual_rate: 前に取り込んだ音の、重み 1 あたりの秒。文が 2 つ以下で、比べる文が無いときの目安。
    """
    a = next((e for s, e in runs if s <= 1e-6), 0.0)
    b = next((s for s, e in runs if e >= total - 1e-6 and s > 0), total)
    gaps = [(s, e) for s, e in runs if s > a and e < b and e - s >= MIN_GAP_SEC]
    n = len(texts)
    if b - a < 0.1:
        raise InputError("声が見つかりません（音が無いか、とても小さい）。書き出した動画に声が入っているか確かめてください")
    if len(gaps) < n - 1:
        raise InputError(f"文は {n} ですが、音の切れ目（{MIN_GAP_SEC} 秒以上の無音）は {len(gaps)} しかありません。"
                         f"抜けた文が無いか、1 文 1 行で貼ったかを確かめてください。切れ目の秒を自分で書くなら --cuts で渡せます")
    ws = [weight(t) for t in texts]
    rate = (b - a - sum(e - s for s, e in gaps)) / sum(ws)   # 1 字（重み 1）あたりの秒の目安

    def fit(k: int, s: float, e: float) -> float:
        return -2.0 * math.log(max(e - s, 0.02) / (ws[k] * rate)) ** 2

    def gain(g: tuple[float, float]) -> float:
        return 2.0 * math.log(min(g[1] - g[0], 1.2) / MIN_GAP_SEC)

    # best[j]: 文 k が gaps[j] の前で終わるときの、いちばんよい点と 1 つ前の切れ目
    best: list[dict[int, tuple[float, int]]] = [{j: (fit(0, a, g[0]) + gain(g), -1) for j, g in enumerate(gaps)}]
    for k in range(1, n - 1):
        row: dict[int, tuple[float, int]] = {}
        for j, g in enumerate(gaps):
            cands = [(p + fit(k, gaps[i][1], g[0]) + gain(g), i) for i, (p, _) in best[-1].items() if i < j]
            if cands:
                row[j] = max(cands)
        best.append(row)
    picked: list[int] = []
    if n > 1:
        j = max((p + fit(n - 1, gaps[i][1], b), i) for i, (p, _) in best[n - 2].items())[1]
        for k in range(n - 2, -1, -1):
            picked.append(j)
            j = best[k][j][1]
        picked.reverse()
    edges = [a] + [x for i in picked for x in gaps[i]] + [b]
    spans = [(edges[2 * k], edges[2 * k + 1]) for k in range(n)]
    chosen = set(picked)
    left = [(s, e) for i, (s, e) in enumerate(gaps) if i not in chosen]
    rest = max((e - s for s, e in left), default=0.0)
    lengths = sorted(gaps[i][1] - gaps[i][0] for i in picked)
    short = max(CLOSE_GAP_RATIO * rest, SHORT_GAP_SEC, SHORT_GAP_RATIO * lengths[len(lengths) // 2]) if picked else 0.0
    rates = sorted((y - x) / w for (x, y), w in zip(spans, ws))
    mid = rates[len(rates) // 2] if n > 2 else usual_rate
    out = []
    for k, (x, y) in enumerate(spans):
        marks = []
        near = [gaps[i][1] - gaps[i][0] for i in (picked[k - 1:k] if k else []) + picked[k:k + 1]]
        if any(g < short for g in near):
            marks.append("切れ目が紛らわしい")
        if any(s >= x and e <= y and e - s >= SHORT_GAP_SEC for s, e in left):   # 2 回読んだ・言い直した
            marks.append("文の中の間が長い")
        if mid and not 1 / ODD_RATE <= (y - x) / ws[k] / mid <= ODD_RATE:
            marks.append("長さが文と合わない")
        out.append(Cut(x, y, tuple(marks)))
    return out


def load_cuts(path: Path, count: int) -> list[Cut]:
    """人が書いた（直した）切れ目: ``cuts: [{start: 秒, end: 秒}, …]``。文の順に、文の数だけ。"""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        raise InputError(f"切れ目のファイルを読めません: {path}: {e}") from e
    rows = data.get("cuts") if isinstance(data, dict) else None
    if not isinstance(rows, list) or len(rows) != count:
        raise InputError(f"{path.name}: cuts を文の数（{count}）だけ書いてください"
                         + (f"（今は {len(rows)}）" if isinstance(rows, list) else ""))
    out: list[Cut] = []
    for i, r in enumerate(rows, 1):
        try:
            a, b = float(r["start"]), float(r["end"])
        except (TypeError, KeyError, ValueError) as e:
            raise InputError(f"{path.name}: {i} 番目に start と end（秒）を書いてください") from e
        if not (math.isfinite(a) and math.isfinite(b) and 0 <= a < b) or (out and a < out[-1].end):
            raise InputError(f"{path.name}: {i} 番目の秒が正しくありません（start < end、前の文より後）: {a:g}〜{b:g}")
        out.append(Cut(a, b))
    return out


def _cuts_texts(path: Path) -> list[str | None]:
    """cuts.yaml の行ごとの、その音を作ったときの文（手で書いた行には無い）。"""
    rows = yaml.safe_load(path.read_text(encoding="utf-8-sig"))["cuts"]
    return [str(r["text"]) if r.get("text") is not None else None for r in rows]


# ------------------------------------------------------------------ 取り込み

def _recordings(voice: Mapping[str, Any] | None) -> dict[str, list[dict[str, Any]]]:
    """これまでに取り込んだ音の記録: {音の sha256: [{start, end, text, sure}, …]}。

    text はその音を作ったときの台本の文。台本を直した後に同じ音を取り込み直しても、前の文を忘れないために残す。
    sure は、切れ目の怪しくない（または人が確かめた）取り込みの秒か。
    """
    if voice is None:
        return {}
    if "recordings" in voice:
        return {k: [dict(r) for r in v] for k, v in voice["recordings"].items()}
    out: dict[str, list[dict[str, Any]]] = {}   # この記録が無かったころの voice.json
    for c in voice["sentences"]:
        src = c["source"]
        out.setdefault(src["sha256"], []).append({"start": src["start"], "end": src["end"], "text": c["text"], "sure": not c["doubt"]})
    return out


def _spoken_at(rows: Sequence[Mapping[str, Any]], start: float, end: float, sure_only: bool) -> str | None:
    """この秒の声を作ったときの文（2 文ぶんを含んでいれば、つないだ文）。記録が無ければ None。"""
    mid = (start + end) / 2
    sure = [r for r in rows if r["sure"] and (start <= (r["start"] + r["end"]) / 2 < end or r["start"] <= mid < r["end"])]
    if sure:
        return "".join(r["text"] for r in sure)
    if sure_only:
        return None
    # 怪しい切れ目の記録は、同じ切れ目で取り込み直したときだけ信じる
    return next((r["text"] for r in rows if abs(r["start"] - start) < 0.02 and abs(r["end"] - end) < 0.02), None)


def _remember(rows: list[dict[str, Any]], start: float, end: float, text: str, sure: bool, replace: bool) -> None:
    """記録に足す。確かな秒の記録は、人が --voice-ok で言ったとき（replace）だけ書き換える。"""
    hit = [r for r in rows if r["start"] < end and start < r["end"]]
    if any(r["sure"] for r in hit) and not replace:
        return
    rows[:] = sorted([r for r in rows if r not in hit] + [{"start": start, "end": end, "text": text, "sure": sure}],
                     key=lambda r: r["start"])


def _db(x: float) -> float:
    return 20 * math.log10(max(x, 1e-6))


def _level(samples: array.array) -> tuple[float, float]:
    """(声のある所の音量 dBFS, 山 dBFS)。10 ms の窓で、山の窓から 40 dB 下までを声とみなす。"""
    win = SAMPLE_RATE // 100
    env = [math.sqrt(sum(v * v for v in samples[i:i + win]) / win) for i in range(0, max(len(samples) - win, 1), win)]
    top = max(env, default=0.0)
    act = [e * e for e in env if e > top * 0.01]
    rms = math.sqrt(sum(act) / len(act)) if act else 0.0
    return round(_db(rms / 32768), 2), round(_db(max((abs(v) for v in samples), default=0) / 32768), 2)


def _clip(samples: array.array, a: int, b: int) -> array.array:
    """[a, b) を切り出し、前後をなだらかにする（つなぎ目の雑音を防ぐ）。"""
    y = samples[a:b]
    fi, fo = int(FADE_IN_SEC * SAMPLE_RATE), int(FADE_OUT_SEC * SAMPLE_RATE)
    for i in range(min(fi, len(y))):
        y[i] = int(y[i] * i / fi)
    for i in range(min(fo, len(y))):
        y[len(y) - 1 - i] = int(y[len(y) - 1 - i] * i / fo)
    return y


def _wav(pcm: bytes) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm)
    return out.getvalue()


def _read_pcm(path: Path) -> bytes:
    try:
        with wave.open(str(path), "rb") as r:
            if (r.getnchannels(), r.getsampwidth(), r.getframerate()) != (1, 2, SAMPLE_RATE):
                raise InputError(f"取り込んだ音の形式が違います（44.1 kHz モノラル 16 bit）: {path}")
            return r.readframes(r.getnframes())
    except (OSError, wave.Error, EOFError) as e:
        raise InputError(f"取り込んだ音を読めません: {path}: {e}。erkit voice vids-import をやり直してください") from e


def _match(new: Sequence[str], old: Sequence[str]) -> dict[int, int]:
    """並びを保ったまま、同じ文を対応させる: {new の位置: old の位置}。"""
    m = difflib.SequenceMatcher(None, list(old), list(new), autojunk=False)
    return {j + k: i + k for i, j, n in m.get_matching_blocks() for k in range(n)}


@dataclass(frozen=True)
class Imported:
    out: Path
    voice: dict[str, Any]
    numbers: list[int]       # 今回取り込んだ文
    marked: list[dict[str, Any]]
    script_checked: bool     # 書き出した原稿の記録と照らし合わせたか
    captions: str | None


def import_audio(doc: Mapping[str, Any], source: Path, out: Path, settings: VidsSettings, *,
                 numbers: Sequence[int] | None = None, start: float | None = None, end: float | None = None,
                 cuts: Path | None = None, voice_ok: Sequence[int] = (), force: bool = False, ffmpeg: str = "ffmpeg") -> Imported:
    """Google Vids で作った音を文ごとに分け、``clips/`` と ``voice.json`` に置く。

    numbers: その文だけを差し替える（音には、その文だけが順に入っている）。ほかの文は前の音のまま。
    voice_ok: 前と同じ音で台本の文だけを変えたが、今の文と声が合っていると人が聞いて確かめた文。
    """
    require_general(doc)
    if not source.is_file():
        raise InputError(f"音のファイルがありません: {source}")
    if start is not None and start < 0 or end is not None and end <= (start or 0):
        raise InputError("--start と --end は、0 以上で start < end にしてください")
    sents = storyboard_sentences(doc)
    script_checked = _check_script(out / SCRIPT_FILENAME, sents)
    previous = None
    if (out / VOICE_FILENAME).is_file():
        try:
            previous = load_voice(out)
        except InputError:
            if numbers is not None or not force:
                raise   # 全部を --force で取り込み直すときは、壊れた記録を捨ててよい
    kept: dict[int, dict[str, Any]] = {}
    if numbers is None:
        if previous is not None and not force:
            raise InputError(f"取り込んだ音がもうあります: {out}。全部を取り込み直すなら --force、"
                             "一部の文だけを差し替えるなら --sentences 番号 を付けてください")
        targets = list(sents)
    else:
        if previous is None:
            raise InputError("--sentences は、全部の文を一度取り込んだ後で使います（取り込んだ音がありません: " f"{out}）")
        targets = [s for s in sents if s.no in set(numbers)]
        found = _match([s.text for s in sents], [c["text"] for c in previous["sentences"]])
        kept = {s.no: previous["sentences"][found[s.no - 1]] for s in sents if s.no - 1 in found}
        lost = [s for s in sents if s.no not in set(numbers) and s.no not in kept]
        if lost:
            raise InputError("音の無い文がほかにもあります。一緒に作って --sentences に入れてください: "
                             + "、".join(f"{s.no}（{s.label}）" for s in lost))
        if previous.get("voice") != settings.speaker:
            raise InputError(f"取り込んである声は {previous.get('voice')} です。{settings.speaker} の文を混ぜられません: {out}")
        _refuse_left_doubtful(out, previous, sents, numbers)

    outside = sorted(set(voice_ok) - {s.no for s in targets})
    if outside:
        raise InputError(f"--voice-ok の番号は、今回取り込む文にしてください: {','.join(map(str, outside))}")

    _mkdir(out / "clips")
    offset = start or 0.0
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "source.wav"
        decode(source, wav, ffmpeg=ffmpeg, start=start, end=end)
        runs, total, rate = silences(wav)
        samples = array.array("h")
        samples.frombytes(_read_pcm(wav))
    if not total:
        raise InputError(f"音がありません: {source}")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    if cuts is not None:
        _check_cuts_source(cuts, source, digest)
        spans = [dataclasses.replace(c, start=c.start - offset, end=c.end - offset) for c in load_cuts(cuts, len(targets))]
        if spans[0].start < 0 or spans[-1].end > total / rate + 0.05:
            raise InputError(f"{cuts.name}: 秒が音の長さ（{offset:g}〜{offset + total / rate:.2f} 秒）の外です")
        margin = (0.0, 0.0)      # 書かれた秒のとおりに切る
    else:
        known = sorted(c["sec"] / weight(c["text"]) for c in kept.values())
        spans = split_speech([(a / rate, b / rate) for a, b in runs], total / rate, [s.text for s in targets],
                             known[len(known) // 2] if known else None)
        margin = (LEAD_SEC, TAIL_SEC)

    shifted = any(c.marks for c in spans)   # 切れ目が 1 か所でも怪しければ、この音の文は全部ずれているかもしれない
    recordings = _recordings(previous)
    known_rows = recordings.setdefault(digest, [])
    before = [dict(r) for r in known_rows]
    asked = _cuts_texts(cuts) if cuts is not None else [None] * len(targets)
    made: dict[int, dict[str, Any]] = {}
    for s, c, row_text in zip(targets, spans, asked):
        a = max(0, int((c.start - margin[0]) * rate))
        b = min(total, int((c.end + margin[1]) * rate))
        clip = _clip(samples, a, b)
        data = _wav(clip.tobytes())
        level, peak = _level(clip)
        if peak < -60:
            raise InputError(f"{s.no} 番の文（{s.text}）の区間に声がありません: {c.start + offset:.2f}〜{c.end + offset:.2f} 秒")
        marks = list(c.marks)
        begin, finish = round(a / rate + offset, 3), round(b / rate + offset, 3)
        spoken = row_text or _spoken_at(before, begin, finish, sure_only=cuts is not None) or s.text
        if s.no in voice_ok:
            spoken = s.text
        if spoken != s.text:   # --cuts では消さない（切れ目を確かめただけで、変えた文と声が合うかは別のこと）
            marks.append(CHANGED_MARK)
        _remember(known_rows, begin, finish, spoken, not shifted, s.no in voice_ok)
        name = f"clips/{s.no:03d}-{hashlib.sha256(data).hexdigest()[:10]}.wav"
        _atomic_write(out / name, data)
        made[s.no] = {"text": s.text, "clip": name, "sec": round(len(clip) / rate, 3),
                      "level_db": level, "peak_db": peak,
                      "source": {"name": source.name, "sha256": digest, "start": begin, "end": finish}, "spoken": spoken,
                      "marks": marks, "doubt": shifted or bool(marks)}
    voice = {"format": VOICE_FORMAT, "version": VOICE_VERSION, "engine": VIDS_ENGINE, "reel_id": doc["reel"]["id"],
             "voice": settings.speaker, "last_import": {"source": source.name, "sentences": sorted(set(numbers)) if numbers else None},
             "recordings": recordings,
             "sentences": [{"no": s.no, "id": s.label, **{k: v for k, v in (made.get(s.no) or kept[s.no]).items()
                                                          if k not in ("no", "id")}} for s in sents]}
    _write_text(out / VOICE_FILENAME, json.dumps(voice, ensure_ascii=False, indent=2) + "\n")
    used = {c["clip"] for c in voice["sentences"]}
    for c in (previous or {}).get("sentences", []):   # 前の取り込みの、もう使わない切り出しだけを消す
        if c["clip"] not in used:
            (out / c["clip"]).unlink(missing_ok=True)
    _write_text(out / _cuts_name(numbers), _cuts_text(source, digest, targets, made))
    captions = captions_of(source, ffmpeg)
    _write_text(out / LISTEN_FILENAME, _listen_page(voice, set(made), captions))
    return Imported(out, voice, [s.no for s in targets], [c for c in voice["sentences"] if c["no"] in made and c["marks"]],
                    script_checked, captions)


def _check_script(path: Path, sents: Sequence[Sentence]) -> bool:
    """書き出した原稿と、今の台本の文が同じか。記録が無ければ False（確かめていない）。"""
    if not path.is_file():
        return False
    data = _read_json(path)
    old = [str(x.get("text")) for x in data.get("sentences") or []] if isinstance(data, dict) else []
    if old != [s.text for s in sents]:
        raise InputError("原稿を書き出した後に、台本の文が変わっています: " + changes_text(sents, old)
                         + "。erkit voice vids-export で書き出し直し、変わった文の声を作ってから取り込んでください")
    return True


def changes_text(sents: Sequence[Sentence], old: Sequence[str]) -> str:
    same = _match([s.text for s in sents], old)
    changed = [s for s in sents if s.no - 1 not in same]
    head = "、".join(f"{s.no} 番（{s.label}）「{s.text}」" for s in changed[:5]) + (f" ほか {len(changed) - 5} 文" if len(changed) > 5 else "")
    removed = len(old) - len(same)
    return "。".join(x for x in (f"変わった・足した文 {head}" if changed else "",
                                f"なくなった文 {removed}" if removed and not changed else "") if x)


def _cuts_name(numbers: Sequence[int] | None) -> str:
    return REREAD_CUTS_FILENAME if numbers else CUTS_FILENAME


def _recheck_command(folder: Path, voice: Mapping[str, Any], speaker: str, storyboard: Path | str) -> str:
    """最後の取り込みを、聞いて確かめた切れ目で取り込み直すコマンド（確かめていない文は、いつも最後の取り込みの中にある）。"""
    from ..reel.make import quote_arg

    last = voice["last_import"]
    numbers = last["sentences"]
    command = ["erkit", "voice", "vids-import", str(storyboard), str(last["source"]), "--speaker", speaker,
               "--vids-dir", str(folder), "--cuts", str(Path(folder) / _cuts_name(numbers))]
    command += ["--sentences", ",".join(map(str, numbers))] if numbers else ["--force"]
    changed = [c["no"] for c in voice["sentences"] if CHANGED_MARK in c["marks"]]
    if changed:
        command += ["--voice-ok", ",".join(map(str, changed))]
    return " ".join(quote_arg(c) for c in command)


def recheck_text(folder: Path, voice: Mapping[str, Any], speaker: str, storyboard: Path | str) -> str:
    """印の付いた取り込みの後にすること。"""
    numbers = voice["last_import"]["sentences"]
    marks = {m for c in voice["sentences"] for m in c["marks"]}
    if marks == {CHANGED_MARK}:
        changed = [c["no"] for c in voice["sentences"] if c["marks"]]
        remake = ("全部の文を作り直し、--force で" if len(changed) == len(voice["sentences"]) else
                  f"その文を Google Vids で作り直し、--sentences {','.join(map(str, changed))} で")
        return (f"{','.join(map(str, changed))} 番は、声を作った後に台本の文が変わったか、順番が入れ替わっています。"
                f"{remake}取り込んでください（--cuts は付けない）。"
                f"{Path(folder) / LISTEN_FILENAME} で聞いて、前の声のままで今の文と合っていたら、次で取り込み直すと進めます"
                "（動画は保存した場所のパスに）: " + _recheck_command(folder, voice, speaker, storyboard))
    again = f"同じ番号（--sentences {','.join(map(str, numbers))}）で" if numbers else "--force を付けて"
    return (f"{Path(folder) / LISTEN_FILENAME} で、印の無い文も含めて全部聞いてください。"
            f"文が抜けていたり、順番が違ったりしたら、Google Vids で作り直して{again}取り込みます（--cuts は付けない）。"
            f"切れ目がずれていたら {_cuts_name(numbers)} の秒を直します。"
            "全部の文と声が合っていたら、次で取り込み直すと進めます（動画は保存した場所のパスに）: "
            + _recheck_command(folder, voice, speaker, storyboard))


def _names(rows: Sequence[Mapping[str, Any]]) -> str:
    return "、".join(f"{c['no']} 番「{c['text']}」" for c in rows[:5]) + (f" ほか {len(rows) - 5} 文" if len(rows) > 5 else "")


def _refuse_doubtful(folder: Path, voice: Mapping[str, Any], sents: Sequence[Sentence], speaker: str, storyboard: Path | str) -> None:
    """確かめていない文（doubt）が残っている音では、何も作らない。"""
    left = _doubtful(sents, voice)
    if left:
        whole = len(voice["sentences"]) == len(sents)
        raise InputError("取り込んだ声に、文と声がずれているかもしれない所があります（"
                         f"{_names([c for c in voice['sentences'] if c['marks'] or (c['doubt'] and not whole)])}）。"
                         + (recheck_text(folder, voice, speaker, storyboard) if whole else _remake_text(sents, left)))


def _remake_text(sents: Sequence[Sentence], numbers: Iterable[int]) -> str:
    need = sorted(set(numbers))
    return ("全部の文を Google Vids で作り直し、--force を付けて取り込みます" if len(need) == len(sents) else
            f"確かめていない文も一緒に Google Vids で作り直し、--sentences {','.join(map(str, need))} で取り込みます")


def _doubtful(sents: Sequence[Sentence], voice: Mapping[str, Any]) -> set[int]:
    """今の台本の番号で、取り込んだ音をまだ確かめていない文。"""
    found = _match([s.text for s in sents], [c["text"] for c in voice["sentences"]])
    return {j + 1 for j, i in found.items() if voice["sentences"][i]["doubt"]}


def _refuse_left_doubtful(folder: Path, voice: Mapping[str, Any], sents: Sequence[Sentence], numbers: Sequence[int]) -> None:
    """一部の差し替え: 確かめていない文が差し替えの外に残るなら断る。

    切れ目の怪しい音は、印の無い文もずれているかもしれない。印の付いた文だけを差し替えて、印を消させない。
    """
    left = sorted(_doubtful(sents, voice) - set(numbers))
    if not left:
        return
    same = [c["text"] for c in voice["sentences"]] == [s.text for s in sents]
    raise InputError(f"前に取り込んだ音に、文と声がずれているかもしれない文が残っています（{','.join(map(str, left))} 番）。"
                     f"この番号だけの差し替えでは直りません。{_remake_text(sents, [*left, *numbers])}"
                     + (f"。前の音を聞いて合っていたなら、先にそれを確かめ済みにできます: "
                        + _recheck_command(folder, voice, str(voice["voice"]), "台本のパス") if same else ""))


def _check_cuts_source(path: Path, source: Path, digest: str) -> None:
    """cuts.yaml が別の音のものなら止める（作り直した音に前の秒を当てると、ずれても印が付かない）。手で書いたものは、記録が無ければ通す。"""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return   # load_cuts が止める
    made_for = data.get("source_sha256") if isinstance(data, dict) else None
    if made_for is not None and made_for != digest:
        raise InputError(f"{path.name} は、{source.name} とは別の音から作った切れ目です。作り直した音は、--cuts を付けずに取り込んでください")


def _cuts_text(source: Path, digest: str, targets: Sequence[Sentence], made: Mapping[int, Mapping[str, Any]]) -> str:
    def row(s: Sentence) -> str:
        c = made[s.no]
        now = "" if c["spoken"] == s.text else f"　今の台本: {s.text}"
        return (f"  - {{start: {c['source']['start']:.2f}, end: {c['source']['end']:.2f}, "
                f"text: {json.dumps(c['spoken'], ensure_ascii=False)}}}   # {s.no}（{s.label}）{now}\n")
    rows = "".join(row(s) for s in targets)
    return (f"# {source.name} を文ごとに分けた秒。全部の文を聞いて、切れ目がずれていたら秒を直し、--cuts にこのファイルを渡して取り込み直す\n"
            "# --cuts で取り込むと、聞いて確かめた切れ目として扱い、切れ目の印を付けない。text は声を作ったときの文なので、直さない\n"
            f'source_sha256: "{digest}"\n'
            f"cuts:\n{rows}")


def _listen_page(voice: Mapping[str, Any], fresh: set[int], captions: str | None) -> str:
    esc = html.escape
    rows = "".join(
        f'<tr{" class=m" if c["marks"] else ""}><td>{c["no"]}</td><td>{esc(c["id"])}</td><td>{esc(c["text"])}'
        f'<div class="s">{esc("・".join(c["marks"]))}</div></td>'
        f'<td><audio controls preload="none" src="{esc(c["clip"])}"></audio>'
        f'<div class="s">{c["sec"]:.2f} 秒（{esc(c["source"]["name"])} の {c["source"]["start"]:.2f} 秒から）'
        f'{"" if c["no"] in fresh else "　前に取り込んだ音"}</div></td></tr>' for c in voice["sentences"])
    cap = (f"<h2>動画に入っていた自動の字幕</h2><p>機械の聞き取りです。原稿と違う所は、読み違いかどうかを聞いて確かめてください。</p>"
           f"<p>{esc(captions)}</p>") if captions else ""
    return f"""<!doctype html>
<html lang="ja"><head><meta charset="utf-8"><title>取り込んだ声の確かめ</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
body{{font-family:"Noto Sans JP","Yu Gothic UI",sans-serif;margin:16px;color:#222;background:#fff}}
table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #ccc;padding:6px;vertical-align:top;font-size:14px}}
th{{background:#f3f3f3}}.s{{color:#555;font-size:12px;margin-top:4px}}.m{{background:#fff4e0}}audio{{width:240px;height:32px}}
</style></head><body>
<h1>取り込んだ声の確かめ（{esc(voice["voice"])}）</h1>
<p><b>全部の文を聞いて</b>、文と声が合っているか、文の順番が違わないか、頭や終わりが切れていないか、読み違いが無いかを確かめます。
速さは、動画を作るときに変えます（ここでは元の速さ）。</p>
<p>色の付いた行は、分け方が怪しい所です。1 文抜けていると、印の付いた文の近くで、文と声が 1 つずつずれていることがあります。
文の順番が入れ替わった音には、印が付きません。</p>
<table><tr><th>番号</th><th>場面</th><th>文</th><th>声</th></tr>{rows}</table>
{cap}</body></html>
"""


# ------------------------------------------------------------------ 取り込んだ音から、場面ごとの WAV を作る

def load_voice(folder: Path) -> dict[str, Any]:
    path = Path(folder) / VOICE_FILENAME
    data = _read_json(path)
    ok = isinstance(data, dict) and data.get("format") == VOICE_FORMAT and data.get("version") == VOICE_VERSION \
        and isinstance(data.get("sentences"), list) and isinstance(data.get("last_import"), dict) and all(
            isinstance(c, dict) and {"text", "clip", "level_db", "peak_db", "source", "marks", "doubt", "sec"} <= set(c)
            and re.fullmatch(r"clips/[0-9A-Za-z-]+\.wav", str(c["clip"])) for c in data["sentences"])
    if not ok:
        raise InputError(f"取り込んだ音の記録の形が違います: {path}。erkit voice vids-import をやり直してください")
    return data


def ready_voice(folder: Path, sents: Sequence[Sentence], speaker: str, storyboard: Path | str) -> dict[str, Any]:
    """台本と声に合う、取り込んだ音。足りなければ、次にすることを書いて InputError。"""
    folder = Path(folder)
    if not (folder / VOICE_FILENAME).is_file():
        raise InputError(f"Google Vids の声（{speaker}）をまだ取り込んでいません: {folder}。"
                         f"① erkit voice vids-export {storyboard} で原稿を書き出す ② Google Vids で声を作って MP4 に書き出す"
                         f" ③ erkit voice vids-import {storyboard} に MP4 を渡して取り込む")
    voice = load_voice(folder)
    if voice.get("voice") != speaker:
        raise InputError(f"取り込んだ声は {voice.get('voice')} で、台本・引数の声は {speaker} です: {folder}")
    old = [str(c["text"]) for c in voice["sentences"]]
    found = _match([s.text for s in sents], old)
    if len(found) != len(sents):
        raise InputError("取り込んだ後に、台本の文が変わっています: " + changes_text(sents, old)
                         + "。erkit voice vids-export で変わった文の原稿を書き出し、その文の声を作って、"
                           "erkit voice vids-import に --sentences を付けて取り込んでください")
    _refuse_doubtful(folder, voice, sents, speaker, storyboard)
    if len(old) != len(sents):   # 台本から文を消しただけなら、残りの文の音をそのまま使う
        voice = {**voice, "sentences": [{**voice["sentences"][found[s.no - 1]], "no": s.no, "id": s.label} for s in sents]}
    missing = [c["clip"] for c in voice["sentences"] if not (folder / c["clip"]).is_file()]
    if missing:
        raise InputError(f"取り込んだ音のファイルがありません: {folder / missing[0]}。erkit voice vids-import をやり直してください")
    return voice


def level_gains(clips: Sequence[Mapping[str, Any]]) -> list[float]:
    """文ごとの音量を、真ん中の文にそろえる増幅（dB）。±4 dB まで、山が -1 dBFS を超えない所まで。"""
    levels = sorted(float(c["level_db"]) for c in clips)
    mid = levels[len(levels) // 2]
    return [round(min(max(mid - float(c["level_db"]), -LEVEL_RANGE_DB), LEVEL_RANGE_DB,
                      max(LEVEL_PEAK_DB - float(c["peak_db"]), 0.0)), 2) for c in clips]


def pauses(clips: Sequence[Mapping[str, Any]], speed: float) -> list[float]:
    """文の後に置く間（秒）。元の音で続いている文は元の間（速さをかけて 0.2〜0.6 秒に収める）、別の音なら決まった長さ。"""
    out = []
    for c, nxt in zip(clips, list(clips[1:]) + [None]):
        sec = PAUSE_DEFAULT_SEC
        if nxt is not None and nxt["source"]["sha256"] == c["source"]["sha256"] \
                and nxt["source"]["start"] >= c["source"]["end"]:
            sec = min(max((nxt["source"]["start"] - c["source"]["end"]) / speed, PAUSE_MIN_SEC), PAUSE_MAX_SEC)
        out.append(sec)
    return out


class VidsEngine:
    """取り込んだ音を、文の順に返す（TTSEngine の形。:func:`make_vids` だけが使う）。"""

    name = VIDS_ENGINE
    url = ""

    def __init__(self, folder: Path, voice: Mapping[str, Any], items: Sequence[tuple[str, str]], *,
                 ffmpeg: str = "ffmpeg", max_chars: int = DEFAULT_MAX_CHARS):
        self._folder, self._ffmpeg, self._voice = Path(folder), ffmpeg, str(voice["voice"])
        self._clips = list(voice["sentences"])
        self._gains = level_gains(self._clips)
        # 合成の分割の順に (文章, 文の位置の並び, 場面の最後の分割か)
        self._plan: list[tuple[str, list[int], bool]] = []
        k = 0
        for _, text in items:
            chunks = [c for group in split_chunk_sentences(text, max_chars) for c in group]
            for i, chunk in enumerate(chunks):
                self._plan.append(("".join(chunk), list(range(k, k + len(chunk))), i == len(chunks) - 1))
                k += len(chunk)

    def check(self) -> EngineInfo:
        return EngineInfo(self.name, self.url, "-")

    def voices(self) -> list[Voice]:
        return [Voice(self._voice, self._voice, "", "Google Vids")]  # type: ignore[arg-type]  # 声は名前で選ぶ

    def reading(self, text: str, voice: Any) -> str | None:
        return None

    def synthesize(self, text: str, voice: Any, *, speed: float, volume: float) -> bytes:
        planned, idx, last = self._plan.pop(0)
        if planned != text:
            raise NarrationError(f"取り込んだ文の並びが合いません: {text}")   # 起きたら作りの誤り
        wait = pauses(self._clips, speed)
        pcm = b""
        for i in idx:
            pcm += self._render(self._clips[i], self._gains[i], speed, volume)
            if not (last and i == idx[-1]):   # 場面の最後の後ろは、スライドの余白に任せる
                pcm += b"\0\0" * int(wait[i] * SAMPLE_RATE)
        return _wav(pcm)

    def _render(self, clip: Mapping[str, Any], gain_db: float, speed: float, volume: float) -> bytes:
        path = self._folder / clip["clip"]
        filters = []
        if abs(gain_db) > 0.005 or volume != 1.0:
            filters.append(f"volume={10 ** (gain_db / 20) * volume:.6f}")
        if speed != 1.0:
            filters.append(f"atempo={speed:g}")   # 高さを変えずに速める
        if not filters:
            return _read_pcm(path)
        return _ffmpeg([self._ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(path), "-af", ",".join(filters),
                        "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", "-"], "声の速さ・音量の調整").stdout


def vids_narration(data: Mapping[str, Any], settings: VidsSettings) -> NarrationInput:
    """台本から作った入力 → NarrationInput（声は名前、速さは Google Vids の決まり）。"""
    plain = {k: v for k, v in data.items() if k != "engine"}
    return dataclasses.replace(parse_input({**plain, "speaker": 0, "speed": 1.0}), engine=VIDS_ENGINE, engine_url=None,
                               speaker=settings.speaker, speed=settings.speed)  # type: ignore[arg-type]


def make_vids(narration: NarrationInput, out_dir: Path, folder: Path, storyboard: Path | str, *, force: bool = False,
              ffmpeg: str = "ffmpeg", log: Callable[[str], None] = print) -> dict[str, Any]:
    """取り込んだ音から、場面ごとの WAV と durations.json を作る。戻り値は durations.json の中身。

    Google Vids の声で作った WAV はいつも作り直す。ほかの声の WAV があるときは、--force が無ければ上書きしない。
    """
    items = [(i.id, i.text) for i in narration.items]
    voice = ready_voice(folder, sentences_of(items), str(narration.speaker), storyboard)
    engine = VidsEngine(folder, voice, items, ffmpeg=ffmpeg)
    return run_synth(narration, out_dir, engine, force=force or _made_with_vids(Path(out_dir)), fresh=True, log=log)


def _made_with_vids(out_dir: Path) -> bool:
    try:
        return json.loads((out_dir / DURATIONS_FILENAME).read_text(encoding="utf-8")).get("engine") == VIDS_ENGINE
    except (OSError, ValueError, AttributeError):
        return False


__all__ = ["VIDS_ENGINE", "VIDS_MAX_SPEED", "VIDS_MIN_SPEED", "Cut", "Exported", "Imported", "Sentence", "VidsEngine",
           "VidsSettings", "export_script", "import_audio", "load_voice", "make_vids", "parse_numbers", "ready_voice",
           "recheck_text", "require_general", "require_general_subject",
           "resolve_settings", "sentences_of", "split_speech", "storyboard_sentences", "vids_narration", "voice_dir"]

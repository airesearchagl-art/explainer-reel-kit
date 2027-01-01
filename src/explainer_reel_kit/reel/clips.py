"""動画クリップ: 書き出した無音 MP4 の、そのシーンの区間の「画像の枠」の中だけを動画で上書きする（段 ``clips``）。

- 定義は台本の外: 台本と同じフォルダの ``clips/<reel id>.yaml``（形式名 ``explainer-reel-kit/clips@1``）::

      format: explainer-reel-kit/clips@1
      scenes:
        s03:
          path: ../media/exterior.mp4    # この定義ファイルからの相対パスか、絶対パス
          sha256: 0123…                  # 任意。書けば合成の前に確かめる
          start: 2.0                     # 任意。動画の中の秒（省略は 0）
          end: 12.0                      # 任意。動画の中の秒（省略は動画の終わり）

- 台本のスキーマは変えない。動画のシーンは画像のシーンのまま（``image.source: manual``、画像は動画の 1 コマ。
  ``erkit clips poster`` で作る）。.pptx には動画を埋め込まない
- 合成の前に確かめて止める（終了コード 2）: 定義の誤り、台本に無いシーン、動画が無い・読めない、使う区間が動画の長さの外、
  sha256 の不一致、動画のシーンに注釈（赤枠・矢印・拡大）・変形の切替・文字だけのカード・manual でない画像、
  interactive で場面の指定（scenes.yaml・場面コード）のあるシーン
- 長さが合わないとき: 動画の区間がシーンより短ければ最後のコマで止めて埋める（くり返さない）。長ければシーンの終わりで切り、
  切った秒数を警告に出す。ナレーションの長さ・ほかのシーン・音声の位置は変えない
- 素材の音は使わない。区分の表示・見出し・字幕・背景は、書き出した映像のまま残る（枠の中だけを上書きする）
- 動画を重ねる区間: slides はシーンの切替の後から次のシーンの始めまで（画像は始めから見えている）。interactive は画像の
  フェードが終わってから、シーンの終わりまで
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import yaml

FORMAT = "explainer-reel-kit/clips@1"
KEYS = {"path", "sha256", "start", "end"}
END_TOLERANCE_SEC = 0.05     # end が動画の長さを少し超える（丸め）のは許す
CUT_TOLERANCE_SEC = 0.05     # これより短い切り落としは警告にしない（1 コマ程度）
NO_CLIP_RECIPES = {"highlight_box": "赤枠", "arrow_move": "矢印", "morph_transition": "変形の切替"}
CRF = "18"

Runner = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]


class ClipsError(Exception):
    """定義・素材の誤りで始められない（erkit make では終了コード 2）。"""

    exit_code = 2


class ClipsToolMissing(ClipsError):
    """ffmpeg / ffprobe が無い（前提が足りない。erkit make では終了コード 1）。"""

    exit_code = 1


@dataclass
class ClipSpec:
    scene: str
    ref: str                 # 定義に書いたパス
    path: Path               # 解決したパス
    start: float
    end: float | None        # None: 動画の終わりまで（probe の後は動画の長さが入る）
    sha256: str | None = None
    duration: float | None = None
    width: int | None = None
    height: int | None = None

    def use_sec(self) -> float:
        assert self.end is not None
        return self.end - self.start

    def record(self) -> dict[str, Any]:
        return {"scene": self.scene, "ref": self.ref, "path": str(self.path), "sha256": self.sha256,
                "start": self.start, "end": self.end, "duration": self.duration,
                "size": [self.width, self.height] if self.width else None}


@dataclass
class ClipPlan:
    spec: ClipSpec
    f0: int                  # 無音 MP4 の中で重ね始めるコマ（このコマから）
    f1: int                  # 重ね終えるコマ（このコマの前まで。次のシーンの最初のコマ）
    fps: float
    rect: tuple[int, int, int, int]   # 画像の枠（x, y, w, h。無音 MP4 の画素）
    use_sec: float = 0.0     # 動画から使う秒
    hold_sec: float = 0.0    # 最後のコマで止める秒
    cut_sec: float = 0.0     # シーンの終わりで切った秒

    @property
    def t0(self) -> float:
        return self.f0 / self.fps

    @property
    def t1(self) -> float:
        return self.f1 / self.fps

    def record(self, fps: float | None = None) -> dict[str, Any]:
        return {**self.spec.record(), "t0": round(self.t0, 3), "t1": round(self.t1, 3),
                "f0": self.f0, "f1": self.f1, "rect": list(self.rect),
                "use_sec": round(self.use_sec, 3), "hold_sec": round(self.hold_sec, 3), "cut_sec": round(self.cut_sec, 3)}


@dataclass
class ClipsResult:
    output: Path
    plans: list[ClipPlan]
    fps: float
    size: tuple[int, int]
    warnings: list[str] = field(default_factory=list)
    info: list[str] = field(default_factory=list)
    command: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- 定義

def definition_path(storyboard: Path, reel_id: str) -> Path:
    return Path(storyboard).resolve().parent / "clips" / f"{reel_id}.yaml"


def _sec(v: Any, where: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ClipsError(f"{where} は秒（数）で書いてください: {v!r}")
    if v < 0:
        raise ClipsError(f"{where} は 0 以上にしてください: {v}")
    return float(v)


def is_outside_pc(ref: str) -> bool:
    """この PC の外を指すパスか（URL・ネットワークの場所 \\\\server\\share・//server/share）。"""
    return bool(re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", ref)) or ref.startswith("\\\\") or ref.startswith("//")


def load_definition(path: Path) -> list[ClipSpec]:
    """定義ファイルを読む（形の誤りは ClipsError）。動画はまだ確かめない。"""
    path = Path(path)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        raise ClipsError(f"動画クリップの定義を読めません: {path}: {e}") from e
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ClipsError(f"{path}: 先頭に format: {FORMAT} と書いてください")
    extra = sorted(set(data) - {"format", "scenes"})
    if extra:
        raise ClipsError(f"{path}: 知らない項目があります: {', '.join(extra)}（format と scenes だけ）")
    scenes = data.get("scenes")
    if not isinstance(scenes, dict) or not scenes:
        raise ClipsError(f"{path}: scenes に、シーンの id ごとに動画を 1 本書いてください")
    out: list[ClipSpec] = []
    for sid, item in scenes.items():
        where = f"{path.name} の scenes.{sid}"
        if not isinstance(item, dict):
            raise ClipsError(f"{where}: path などを書いてください")
        unknown = sorted(set(item) - KEYS)
        if unknown:
            raise ClipsError(f"{where}: 知らない項目があります: {', '.join(unknown)}（{' / '.join(sorted(KEYS))}）")
        ref = item.get("path")
        if not isinstance(ref, str) or not ref.strip():
            raise ClipsError(f"{where}.path に動画のパスを書いてください")
        ref = ref.strip()
        start = _sec(item.get("start", 0), f"{where}.start")
        end = _sec(item["end"], f"{where}.end") if item.get("end") is not None else None
        if end is not None and end <= start:
            raise ClipsError(f"{where}: end（{end:g}）は start（{start:g}）より後にしてください")
        sha = item.get("sha256")
        if sha is not None and (not isinstance(sha, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", sha.strip())):
            raise ClipsError(f"{where}.sha256 は 64 桁の 16 進数で書いてください")
        p = Path(ref)
        resolved = p if p.is_absolute() or is_outside_pc(ref) else (path.parent / p)
        out.append(ClipSpec(str(sid), ref, resolved, start, end, sha.strip().lower() if sha else None))
    return out


def scene_problems(scene: Mapping[str, Any]) -> list[str]:
    """動画を入れられないシーンの理由（空なら入れられる）。"""
    why: list[str] = []
    recipe = scene.get("recipe")
    params = scene.get("recipe_params") if isinstance(scene.get("recipe_params"), dict) else {}
    if recipe in NO_CLIP_RECIPES:
        why.append(f"レシピ {recipe}（{NO_CLIP_RECIPES[recipe]}）")
    for key, what in (("mark", "注釈の mark"), ("box", "赤枠の box"), ("to", "矢印の to"), ("zoom", "拡大の zoom"),
                      ("card", "文字だけのカード")):
        if key in params:
            why.append(f"recipe_params.{key}（{what}）")
    image = scene.get("image") if isinstance(scene.get("image"), dict) else {}
    if image.get("source") != "manual":
        why.append(f"image.source が {image.get('source')!r}（manual にして、画像は動画の 1 コマにする）")
    return why


def check_definition(specs: Sequence[ClipSpec], doc: Mapping[str, Any], *, confidential: bool,
                     custom_scenes: Sequence[str] = ()) -> None:
    """台本と突き合わせる（動画はまだ開かない）。誤りは ClipsError（まとめて出す）。"""
    by_id = {s["id"]: s for s in doc.get("scenes") or [] if isinstance(s, dict)}
    errors: list[str] = []
    for c in specs:
        if c.scene in ("intro", "outro"):
            errors.append(f"{c.scene}: intro・outro には動画を入れられません（台本のシーンだけ）")
            continue
        sc = by_id.get(c.scene)
        if sc is None:
            errors.append(f"{c.scene}: 台本にこのシーンがありません（台本のシーン: {', '.join(by_id) or 'なし'}）")
            continue
        why = scene_problems(sc)
        if why:
            errors.append(f"{c.scene}: 動画のシーンには注釈（赤枠・矢印）などを書けません: " + "、".join(why))
        if c.scene in custom_scenes:
            errors.append(f"{c.scene}: interactive の場面の指定（scenes.yaml・場面コード）があるシーンには、動画を入れられません"
                          "（既定の場面だけ）")
        if confidential and is_outside_pc(c.ref):
            errors.append(f"{c.scene}: 社外秘の台本では、この PC の外の動画を使いません: {c.ref}")
        elif is_outside_pc(c.ref):
            errors.append(f"{c.scene}: 動画はこの PC のファイルにしてください（URL・ネットワークの場所は使えません）: {c.ref}")
    if errors:
        raise ClipsError("動画クリップの定義に誤りがあります:\n  " + "\n  ".join(errors))


def _run(cmd: Sequence[str]) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(list(cmd), capture_output=True, text=True, encoding="utf-8", errors="replace")


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def probe_video(ffprobe: str, path: Path, runner: Runner = _run) -> tuple[float, int, int, str]:
    """(長さの秒, 幅, 高さ, フレームレート)。読めなければ ClipsError。"""
    res = runner([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                  "stream=width,height,duration,r_frame_rate:format=duration", "-of", "json", str(path)])
    if res.returncode != 0:
        raise ClipsError(f"動画として読めません: {path}: {(res.stderr or '').strip()[-300:]}")
    try:
        data = json.loads(res.stdout or "{}")
        st = (data.get("streams") or [{}])[0]
        w, h = int(st["width"]), int(st["height"])
        dur = st.get("duration") or (data.get("format") or {}).get("duration")
        dur = float(dur)
    except (ValueError, KeyError, TypeError, IndexError):
        raise ClipsError(f"動画として読めません（映像の流れか長さが無い）: {path}") from None
    if dur <= 0 or w <= 0 or h <= 0:
        raise ClipsError(f"動画として読めません（長さ・大きさが 0）: {path}")
    return dur, w, h, str(st.get("r_frame_rate") or "30/1")


def check_media(specs: Sequence[ClipSpec], ffprobe: str = "ffprobe", runner: Runner = _run) -> None:
    """動画が在って読めて、使う区間が長さの中か（sha256 も）。結果は specs に書き込む。誤りはまとめて ClipsError。"""
    if shutil.which(ffprobe) is None and not Path(ffprobe).is_file():
        raise ClipsToolMissing(f"動画クリップを確かめるのに ffprobe が要ります: {ffprobe}（erkit doctor で確かめる）")
    errors: list[str] = []
    for c in specs:
        if not c.path.is_file():
            errors.append(f"{c.scene}: 動画がありません: {c.path}")
            continue
        if c.sha256 and sha256_of(c.path) != c.sha256:
            errors.append(f"{c.scene}: 動画の sha256 が定義と違います（差し替えたなら、erkit clips poster で表示される値に直す）: "
                          f"{c.path}")
            continue
        try:
            dur, w, h, _ = probe_video(ffprobe, c.path, runner)
        except ClipsError as e:
            errors.append(f"{c.scene}: {e}")
            continue
        c.duration, c.width, c.height = round(dur, 3), w, h
        if c.start >= dur:
            errors.append(f"{c.scene}: start（{c.start:g} 秒）が動画の長さ（{dur:.2f} 秒）の外です")
        elif c.end is not None and c.end > dur + END_TOLERANCE_SEC:
            errors.append(f"{c.scene}: end（{c.end:g} 秒）が動画の長さ（{dur:.2f} 秒）の外です")
        else:
            c.end = min(c.end, dur) if c.end is not None else dur
    if errors:
        raise ClipsError("動画クリップの素材に誤りがあります:\n  " + "\n  ".join(errors))


def validate(storyboard: Path, doc: Mapping[str, Any], *, confidential: bool, custom_scenes: Sequence[str] = (),
             ffprobe: str = "ffprobe", runner: Runner = _run) -> tuple[Path, list[ClipSpec]] | None:
    """合成の前の確かめ。定義が無ければ None。"""
    path = definition_path(storyboard, doc["reel"]["id"])
    if not path.is_file():
        return None
    specs = load_definition(path)
    check_definition(specs, doc, confidential=confidential, custom_scenes=custom_scenes)
    check_media(specs, ffprobe, runner)
    return path, specs


# ---------------------------------------------------------------- 区間と枠

FRAME_EPS = 1e-6


def _fps(rate: str) -> float:
    try:
        if "/" in rate:
            a, b = rate.split("/", 1)
            return float(a) / float(b) if float(b) else 30.0
        return float(rate)
    except ValueError:
        return 30.0


def frames_up(sec: float, fps: float) -> int:
    """秒をコマの数に切り上げる（ちょうどのときはそのまま）。"""
    return int(math.ceil(sec * fps - FRAME_EPS))


def slides_frames(pptx: Path, ids: Sequence[str], video_sec: float | None, fps: float) -> dict[str, tuple[int, int]]:
    """slides: シーンごとの (切替の後の最初のコマ, 次のシーンの最初のコマ)。

    PowerPoint の「ビデオの作成」は、スライド 1 枚ごとの表示時間（切替効果＋自動切替）を**コマの長さに切り上げて**
    書き出す（例 1000/33 fps なら 1 コマ 33 ms）。そのため、スライドの ms を足した時刻は、後ろのスライドほど早くずれる。
    ここでは 1 枚ごとに切り上げたコマ数を足して、切替のコマを決める（zoom: per_mark で分けたスライドも 1 枚ずつ数える）。
    Morph の追加時間の補正（mux と同じ決め方）は、切り上げた合計との差から求めるので、二重にならない。
    """
    from .mux import NS, SLIDE_NAME_PREFIX, _slide_names, _transition_info, morph_drift
    import zipfile

    from lxml import etree

    with zipfile.ZipFile(pptx) as zf:
        roots = [etree.fromstring(zf.read(n)) for n in _slide_names(zf)]
    names = []
    for r in roots:
        c = r.find("p:cSld", NS)
        names.append(c.get("name", "") if c is not None else "")
    if roots and all(n.startswith(SLIDE_NAME_PREFIX) for n in names):
        scene_of = [n[len(SLIDE_NAME_PREFIX):].split("#")[0] for n in names]
    else:
        scene_of = list(ids)
    if list(dict.fromkeys(scene_of)) != list(ids) or len(scene_of) != len(roots):
        raise ClipsError(f".pptx のシーン {list(dict.fromkeys(scene_of))} が台本の id {list(ids)} と一致しません")
    slides = []   # (シーン, 表示のコマ数, 切替効果のコマ数, Morph か)
    for root, sid in zip(roots, scene_of):
        try:
            adv, trans, morph = _transition_info(root)
        except KeyError:
            raise ClipsError(f"{sid}: スライドに自動切替（advTm）がありません") from None
        slides.append((sid, frames_up((adv + trans) / 1000, fps), frames_up(trans / 1000, fps), morph))
    total = sum(s[1] for s in slides)
    morphs = sum(1 for s in slides if s[3])
    extra, _, _ = morph_drift(video_sec, total / fps, morphs)   # Morph 1 か所の追加の秒（切り上げた合計との差）
    out: dict[str, list[float]] = {}
    t, seen_morphs = 0, 0
    for sid, n, trans_n, morph in slides:
        seen_morphs += int(morph)
        start = t + seen_morphs * extra * fps
        if sid not in out:
            out[sid] = [start + trans_n, start + n]
        else:
            out[sid][1] = start + n
        t += n
    return {sid: (int(round(a)), int(round(b))) for sid, (a, b) in out.items()}


def slides_rects(image_rects: Mapping[str, Mapping[str, float]], size: tuple[int, int]) -> dict[str, tuple[int, int, int, int]]:
    """deck の記録（スライドに対する 0〜1 の比）→ 無音 MP4 の画素。"""
    w, h = size
    out = {}
    for sid, r in image_rects.items():
        x, y = int(round(r["left"] * w)), int(round(r["top"] * h))
        out[sid] = (x, y, int(round(r["width"] * w)), int(round(r["height"] * h)))
    return out


def interactive_layout(timeline_path: Path, size: tuple[int, int]) -> tuple[dict[str, tuple[int, int]],
                                                                        dict[str, tuple[int, int, int, int]]]:
    """interactive: 中間データ（render-timeline.json）から、シーンごとの (画像が出そろったコマ, 次のシーンの最初のコマ)
    と画像の枠。

    画像の枠は既定の場面と同じ決め方（interactive.scenes.fit_box: 縦横比を保って IMAGE_BOX に収める）。
    """
    from PIL import Image

    from ..interactive.canvas import canvas_of_size
    from ..interactive.scenes import IMAGE_FADE, fit_box

    tl = json.loads(Path(timeline_path).read_text(encoding="utf-8"))
    fps = float(tl["fps"])
    cv = canvas_of_size(tl["width"], tl["height"])
    sx, sy = size[0] / cv.w, size[1] / cv.h
    times, rects = {}, {}
    for sc in tl["scenes"]:
        start, end = int(sc["start_frame"]), int(sc["end_frame"])
        appear = (sc.get("appear") or {}).get("image", start / fps + 0.3)
        times[sc["id"]] = (min(frames_up(appear + IMAGE_FADE, fps), end), end)
        img = sc.get("image")
        if isinstance(img, str):
            p = Path(img) if Path(img).is_absolute() else Path(timeline_path).parent / img
            if p.is_file():
                with Image.open(p) as im:
                    x, y, w, h = fit_box(*im.size, cv.image_box)
                rects[sc["id"]] = (int(round(x * sx)), int(round(y * sy)), int(round(w * sx)), int(round(h * sy)))
    return times, rects


def plan(specs: Sequence[ClipSpec], frames: Mapping[str, tuple[int, int]],
         rects: Mapping[str, tuple[int, int, int, int]], fps: float) -> tuple[list[ClipPlan], list[str], list[str]]:
    """重ねる区間を決める（frames: シーンごとの (最初のコマ, 次のシーンの最初のコマ)）。戻り値 (計画, 警告, 記録)。"""
    times = frames
    plans, warns, info = [], [], []
    for c in specs:
        if c.scene not in times:
            raise ClipsError(f"{c.scene}: 書き出した映像の中に、このシーンの区間がありません")
        if c.scene not in rects:
            raise ClipsError(f"{c.scene}: 画像の枠の位置が分かりません（画像のシーンにして、作り直す）")
        f0, f1 = times[c.scene]
        slot = max(f1 - f0, 0) / fps
        avail = c.use_sec()
        p = ClipPlan(c, f0, f1, fps, rects[c.scene], use_sec=min(avail, slot))
        if avail > slot + CUT_TOLERANCE_SEC:
            p.cut_sec = avail - slot
            warns.append(f"{c.scene}: 動画の区間（{avail:.2f} 秒）がシーン（{slot:.2f} 秒）より長いため、"
                         f"シーンの終わりで {p.cut_sec:.2f} 秒切りました（使う区間は clips/ の定義の end で選べます）")
        elif avail < slot:
            p.hold_sec = slot - avail
            info.append(f"{c.scene}: 動画の区間（{avail:.2f} 秒）がシーン（{slot:.2f} 秒）より短いため、"
                        f"最後のコマで {p.hold_sec:.2f} 秒止めました")
        plans.append(p)
    return plans, warns, info


# ---------------------------------------------------------------- ffmpeg

PAD_FRAMES = 3   # 最後のコマを、いつもこれだけ余分に足す（丸めで 1 コマ足りず、下の映像が出るのを防ぐ）


def build_command(ffmpeg: str, base: Path, out: Path, plans: Sequence[ClipPlan], rate: str) -> list[str]:
    """無音 MP4 の上に、各シーンの区間だけ動画を重ねる（素材の音は使わない。映像だけ書き直す）。

    rate: 書き出した映像のフレームレート（ffprobe の r_frame_rate。例 1000/33）。重ねる区間は書き出した映像の
    コマの番号で決め（enable はコマの真ん中の時刻で切る）、動画のコマは半コマ早く置く（そのコマで必ず動画が見える）。止める長さには、いつも
    PAD_FRAMES コマ足す（区間の終わりは enable で切るので、次のシーンには出ない）。
    """
    fps = _fps(rate)
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(base)]
    for p in plans:
        cmd += ["-ss", f"{p.spec.start:.3f}", "-t", f"{p.use_sec:.3f}", "-an", "-i", str(p.spec.path)]
    graph, last = [], "0:v"
    for i, p in enumerate(plans, 1):
        x, y, w, h = p.rect
        chain = (f"[{i}:v]fps={rate},scale={w}:{h}:force_original_aspect_ratio=decrease,format=rgba,"
                 f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black@0,"
                 f"tpad=stop_mode=clone:stop_duration={p.hold_sec + PAD_FRAMES / fps:.6f},"
                 f"setpts=PTS-STARTPTS+{(p.f0 - 0.5) / fps:.6f}/TB[c{i}]")
        graph.append(chain)
        # 区間はコマの番号で決める。enable の時刻は、コマの真ん中で切る（f0 から f1-1 のコマだけが入る）
        graph.append(f"[{last}][c{i}]overlay=x={x}:y={y}:eof_action=pass:"
                     f"enable='gte(t,{(p.f0 - 0.5) / fps:.6f})*lt(t,{(p.f1 - 0.5) / fps:.6f})'[v{i}]")
        last = f"v{i}"
    cmd += ["-filter_complex", ";".join(graph), "-map", f"[{last}]", "-an",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", CRF, "-pix_fmt", "yuv420p", "-r", rate,
            "-movflags", "+faststart", str(out)]
    return cmd


def run_clips(base: Path, out: Path, specs: Sequence[ClipSpec], *,
              frames: Callable[[float | None, float, tuple[int, int]], tuple[Mapping[str, tuple[int, int]],
                                                                               Mapping[str, tuple[int, int, int, int]]]],
              ffmpeg: str = "ffmpeg", ffprobe: str = "ffprobe", record: Path | None = None,
              runner: Runner = _run) -> ClipsResult:
    """frames(映像の秒, fps, 大きさ) → (シーンごとのコマの区間, 画像の枠)。書き出した映像を見てから決める。"""
    base_sec, w, h, rate = probe_video(ffprobe, base, runner)
    fps, size = _fps(rate), (w, h)
    times, rects = frames(base_sec, fps, size)
    plans, warns, info = plan(specs, times, rects, fps)
    cmd = build_command(ffmpeg, base, out, plans, rate)
    done = runner(cmd)
    if done.returncode != 0:
        raise ClipsError(f"ffmpeg（動画クリップを重ねる）が失敗しました（終了コード {done.returncode}）: "
                         f"{(done.stderr or '').strip()[-800:]}")
    out_sec = probe_video(ffprobe, out, runner)[0]
    if abs(out_sec - base_sec) > 1.5 / fps:
        warns.append(f"動画クリップを重ねた映像の長さ（{out_sec:.2f} 秒）が、書き出した映像（{base_sec:.2f} 秒）と違います")
    res = ClipsResult(out, plans, fps, size, warns, info, cmd)
    if record is not None:
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps({"format": "explainer-reel-kit/clips-run@1", "base": str(base), "output": str(out),
                                      "fps": fps, "size": list(size), "scenes": [p.record(fps) for p in plans]},
                                     ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return res


def extract_poster(clip: Path, at: float, out: Path, *, ffmpeg: str = "ffmpeg", runner: Runner = _run) -> Path:
    """動画の at 秒の 1 コマを PNG にする（台本の image.ref に置く画像）。"""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    res = runner([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{at:.3f}", "-i", str(clip),
                  "-frames:v", "1", "-an", str(out)])
    if res.returncode != 0 or not out.is_file():
        raise ClipsError(f"1 コマを取り出せません: {clip}（{at} 秒）: {(res.stderr or '').strip()[-300:]}")
    return out


__all__ = ["FORMAT", "ClipPlan", "ClipSpec", "ClipsError", "ClipsResult", "ClipsToolMissing", "build_command", "check_definition",
           "check_media", "definition_path", "extract_poster", "interactive_layout", "is_outside_pc",
           "frames_up", "load_definition", "plan", "run_clips", "scene_problems", "sha256_of", "slides_frames", "slides_rects",
           "validate"]

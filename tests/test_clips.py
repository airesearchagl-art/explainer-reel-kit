"""動画クリップ（KA-11）: 書き出した映像の、そのシーンの区間の画像の枠の中だけを動画で上書きする。

テスト用の動画は ffmpeg の testsrc2 で作る（実際の素材は使わない）。サンプル u-value を写し、s03 を動画のシーンにする
（image.source: manual・注釈なし）。ほかは本物のブラウザ・AivisSpeech・PowerPoint を使わない（偽の撮影・声・書き出し）。
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from reel_helpers import HAS_FFMPEG, ffprobe_sec, needs_ffmpeg
from test_make_interactive import QUIET, _copy_sample, _exporter, _hooks, _opts, _run_json
from interactive_helpers import SentenceEngine

from explainer_reel_kit.cli import main as erkit
from explainer_reel_kit.config import KitConfig
from explainer_reel_kit.reel import clips as cl
from explainer_reel_kit.reel.make import MakeError, make

S03_OLD = """image:
  source: web
  ref: captures/u-value/s03_open.png
  label: 実キャプチャ
recipe: highlight_box
recipe_params:
  mark: input_panel
capture:
  url: http://127.0.0.1:8000/index.html
  viewport: {width: 1600, height: 660}
  steps:
    - 計算ページを開いて、読み込みが終わるのを待つ
    - 左の「条件」の欄が見える状態で撮影する
"""
S03_NEW = """image:
  source: manual
  ref: media/s03_exterior.png
  label: 実キャプチャ
recipe: fade_sequence
slot_sec: 14
capture:
  instructions: 外観の動画（clips/u-value.yaml）の 1 コマ。erkit clips poster で作る
"""


# ------------------------------------------------------------------ 道具

def make_clip(path: Path, seconds: float = 10.0, size: str = "640x360", rate: int = 30, audio: bool = True) -> Path:
    """テスト用の動画（1 色の画面で、色相が 10 秒で 1 周する。どの秒のコマかを色で見分けられる。音つき）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
           "-i", f"color=c=red:s={size}:r={rate}:d={seconds},hue=h=36*t"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=1000:duration={seconds}", "-c:a", "aac", "-shortest"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)]
    subprocess.run(cmd, check=True)
    return path


def frame_at(video: Path, sec: float) -> Image.Image:
    out = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{sec:.3f}", "-i", str(video),
                          "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    w, h = (int(x) for x in subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0",
         str(video)], capture_output=True, text=True, check=True).stdout.strip().split(","))
    return Image.frombytes("RGB", (w, h), out[:w * h * 3])


def mean_diff(a: Image.Image, b: Image.Image) -> float:
    a, b = a.convert("L").resize((160, 90)), b.convert("L").resize((160, 90))
    pa, pb = a.tobytes(), b.tobytes()
    return sum(abs(x - y) for x, y in zip(pa, pb)) / len(pa)


def mean_rgb(im: Image.Image) -> tuple[float, float, float]:
    raw = im.convert("RGB").resize((32, 18)).tobytes()
    n = len(raw) // 3
    return tuple(sum(raw[i::3]) / n for i in range(3))


def color_dist(a: Image.Image, b: Image.Image) -> float:
    return sum(abs(x - y) for x, y in zip(mean_rgb(a), mean_rgb(b))) / 3


def clip_story(tmp_path: Path, *, end: float | None = 10.0, start: float = 0.0, sha: bool = False,
               clip_seconds: float = 10.0, name: str = "reel") -> tuple[Path, Path]:
    """u-value を写し、s03 を動画のシーンにする。戻り値 (台本, 動画)。"""
    story = _copy_sample(tmp_path, name)
    text = story.read_text(encoding="utf-8")
    assert S03_OLD in text
    # 偽の声はナレーションが短いので、s03 は固定尺の枠（14 秒）にする（slot_sec は kit-1.2.0 から）
    text = text.replace("schema_version: kit-1.0.0", "schema_version: kit-1.2.0", 1)
    story.write_text(text.replace(S03_OLD, S03_NEW, 1), encoding="utf-8")
    clip = make_clip(tmp_path / "media-src" / "exterior.mp4", clip_seconds)
    (story.parent / "media").mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (640, 360), (40, 40, 40)).save(story.parent / "media" / "s03_exterior.png")   # 1 コマの代わり
    write_definition(story, {"s03": {"path": str(clip), "start": start,
                                     **({"end": end} if end is not None else {}),
                                     **({"sha256": cl.sha256_of(clip)} if sha else {})}})
    return story, clip


def write_definition(story: Path, scenes: dict, fmt: str = cl.FORMAT) -> Path:
    import yaml

    p = story.parent / "clips" / "u-value.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump({"format": fmt, "scenes": scenes}, allow_unicode=True), encoding="utf-8")
    return p


def _doc_with(scene: dict) -> dict:
    return {"reel": {"id": "r"}, "scenes": [scene]}


MANUAL = {"id": "s01", "recipe": "fade_sequence", "image": {"source": "manual", "ref": "a.png", "label": "実キャプチャ"}}


# ------------------------------------------------------------------ 定義（ffmpeg なしで確かめられるもの）

def test_definition_reads_paths_relative_to_the_file(tmp_path):
    p = tmp_path / "clips" / "r.yaml"
    p.parent.mkdir()
    p.write_text(f"format: {cl.FORMAT}\nscenes:\n  s01:\n    path: ../m/a.mp4\n    start: 1.5\n    end: 4\n", encoding="utf-8")
    [c] = cl.load_definition(p)
    assert (c.scene, c.ref, c.start, c.end, c.sha256) == ("s01", "../m/a.mp4", 1.5, 4.0, None)
    assert c.path == p.parent / "../m/a.mp4"


@pytest.mark.parametrize("body, words", [
    ("scenes: {}\n", "format"),
    (f"format: {cl.FORMAT}\nscenes: {{}}\n", "scenes に"),
    (f"format: {cl.FORMAT}\nscenes:\n  s01: {{path: a.mp4, loop: true}}\n", "知らない項目"),
    (f"format: {cl.FORMAT}\nscenes:\n  s01: {{start: 1}}\n", "path"),
    (f"format: {cl.FORMAT}\nscenes:\n  s01: {{path: a.mp4, start: 5, end: 2}}\n", "start（5）より後"),
    (f"format: {cl.FORMAT}\nscenes:\n  s01: {{path: a.mp4, start: -1}}\n", "0 以上"),
    (f"format: {cl.FORMAT}\nscenes:\n  s01: {{path: a.mp4, sha256: abc}}\n", "64 桁"),
    (f"format: {cl.FORMAT}\nextra: 1\nscenes:\n  s01: {{path: a.mp4}}\n", "知らない項目"),
])
def test_definition_errors(tmp_path, body, words):
    p = tmp_path / "r.yaml"
    p.write_text(body, encoding="utf-8")
    with pytest.raises(cl.ClipsError, match=words):
        cl.load_definition(p)


@pytest.mark.parametrize("scene, words", [
    ({**MANUAL, "recipe": "highlight_box", "recipe_params": {"mark": "a"}}, "赤枠"),
    ({**MANUAL, "recipe": "arrow_move", "recipe_params": {"to": {"x": 0.5, "y": 0.5}}}, "矢印"),
    ({**MANUAL, "recipe_params": {"zoom": True}}, "拡大"),
    ({**MANUAL, "recipe": "morph_transition"}, "変形の切替"),
    ({**MANUAL, "recipe_params": {"card": {"title": "x"}}}, "文字だけのカード"),
    ({**MANUAL, "image": {"source": "web", "ref": "a.png", "label": "実キャプチャ"}}, "manual"),
])
def test_scenes_with_annotations_cannot_have_clips(scene, words):
    with pytest.raises(cl.ClipsError, match="s01: 動画のシーンには注釈") as e:
        cl.check_definition([cl.ClipSpec("s01", "a.mp4", Path("a.mp4"), 0, None)], _doc_with(scene), confidential=False)
    assert words in str(e.value)


def test_unknown_scene_intro_and_custom_scene():
    specs = [cl.ClipSpec(s, "a.mp4", Path("a.mp4"), 0, None) for s in ("s09", "intro", "s01")]
    with pytest.raises(cl.ClipsError) as e:
        cl.check_definition(specs, _doc_with(MANUAL), confidential=False, custom_scenes=["s01"])
    msg = str(e.value)
    assert "s09: 台本にこのシーンがありません" in msg and "intro: intro・outro" in msg and "s01: interactive の場面の指定" in msg


@pytest.mark.parametrize("ref", ["https://example.com/a.mp4", r"\\server\share\a.mp4", "//server/share/a.mp4"])
def test_outside_pc_paths_are_refused(ref):
    assert cl.is_outside_pc(ref)
    for conf, words in ((True, "社外秘の台本では"), (False, "この PC のファイル")):
        with pytest.raises(cl.ClipsError, match=words):
            cl.check_definition([cl.ClipSpec("s01", ref, Path(ref), 0, None)], _doc_with(MANUAL), confidential=conf)
    drive = "C" + r":\media\a.mp4"   # ドライブ文字のパス（この PC の中）
    assert not cl.is_outside_pc(drive) and not cl.is_outside_pc("../media/a.mp4")


def _spec(start=0.0, end=10.0):
    return cl.ClipSpec("s03", "a.mp4", Path("a.mp4"), start, end)


def test_plan_holds_the_last_frame_when_the_clip_is_short():
    [p], warns, info = cl.plan([_spec(0, 4)], {"s03": (300, 480)}, {"s03": (10, 20, 300, 200)}, 30)
    assert (p.f0, p.f1, p.t0, p.t1) == (300, 480, 10.0, 16.0)
    assert (p.use_sec, p.hold_sec, p.cut_sec) == (4.0, 2.0, 0.0) and warns == []
    assert "最後のコマで 2.00 秒止めました" in info[0]


def test_plan_cuts_at_the_scene_end_when_the_clip_is_long():
    [p], warns, _ = cl.plan([_spec(1, 11)], {"s03": (300, 480)}, {"s03": (10, 20, 300, 200)}, 30)
    assert (p.use_sec, p.hold_sec, round(p.cut_sec, 3)) == (6.0, 0.0, 4.0)
    assert "シーンの終わりで 4.00 秒切りました" in warns[0]


def test_command_uses_no_clip_audio_and_only_the_scene_frames(tmp_path):
    [p], _, _ = cl.plan([_spec(2, 6)], {"s03": (303, 485)}, {"s03": (10, 20, 300, 200)}, 1000 / 33)
    cmd = cl.build_command("ffmpeg", tmp_path / "base.mp4", tmp_path / "out.mp4", [p], "1000/33")
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert cmd[cmd.index("-ss") + 1] == "2.000" and cmd[cmd.index("-t") + 1] == "4.000"
    assert "-an" in cmd and cmd[cmd.index("-map") + 1] == "[v1]" and "1:a" not in " ".join(cmd)
    assert cmd[cmd.index("-r") + 1] == "1000/33" and "fps=1000/33" in graph   # 書き出した映像のコマにそろえる
    # 区間はコマの番号で決める（303 から 484 まで。コマの真ん中で切る）。動画のコマは半コマ早く置く
    assert "overlay=x=10:y=20" in graph and f"gte(t,{302.5 * 0.033:.6f})*lt(t,{484.5 * 0.033:.6f})" in graph
    assert f"setpts=PTS-STARTPTS+{302.5 * 0.033:.6f}/TB" in graph
    # 止める長さには、短くないとき（hold 0）でも PAD_FRAMES コマ足す
    assert f"tpad=stop_mode=clone:stop_duration={p.hold_sec + cl.PAD_FRAMES * 0.033:.6f}" in graph
    [q], _, _ = cl.plan([_spec(0, 30)], {"s03": (303, 485)}, {"s03": (10, 20, 300, 200)}, 1000 / 33)
    cmd = cl.build_command("ffmpeg", tmp_path / "b.mp4", tmp_path / "o.mp4", [q], "1000/33")
    assert q.hold_sec == 0 and f"stop_duration={cl.PAD_FRAMES * 0.033:.6f}" in cmd[cmd.index("-filter_complex") + 1]


def test_slides_rects_scale_the_deck_record():
    assert cl.slides_rects({"s03": {"left": 0.1, "top": 0.25, "width": 0.5, "height": 0.5}}, (1920, 1080)) == \
        {"s03": (192, 270, 960, 540)}


# ------------------------------------------------------------------ 素材（ffmpeg が要る）

@needs_ffmpeg
def test_media_checks(tmp_path):
    clip = make_clip(tmp_path / "a.mp4", 3)
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    specs = [cl.ClipSpec("s01", "x", tmp_path / "missing.mp4", 0, None),
             cl.ClipSpec("s02", "x", bad, 0, None),
             cl.ClipSpec("s03", "x", clip, 0, 5),
             cl.ClipSpec("s04", "x", clip, 4, None),
             cl.ClipSpec("s05", "x", clip, 0, None, "0" * 64)]
    with pytest.raises(cl.ClipsError) as e:
        cl.check_media(specs)
    msg = str(e.value)
    assert "s01: 動画がありません" in msg and "s02: 動画として読めません" in msg
    assert "s03: end（5 秒）が動画の長さ（3.00 秒）の外" in msg and "s04: start（4 秒）が動画の長さ" in msg
    assert "s05: 動画の sha256 が定義と違います" in msg
    ok = cl.ClipSpec("s01", "x", clip, 0.5, None, cl.sha256_of(clip))
    cl.check_media([ok])
    assert ok.end == pytest.approx(3.0, abs=0.05) and (ok.width, ok.height) == (640, 360)


@needs_ffmpeg
def test_poster_command_writes_the_scene_image(tmp_path, capsys):
    story, clip = clip_story(tmp_path)
    poster = story.parent / "media" / "s03_exterior.png"
    assert erkit(["clips", "poster", str(story), "--scene", "s03"]) == 2   # 既にある（--force で上書き）
    assert "既にあります" in capsys.readouterr().err
    assert erkit(["clips", "poster", str(story), "--scene", "s03", "--at", "2", "--force"]) == 0
    out = capsys.readouterr().out
    assert "sha256: " + cl.sha256_of(clip) in out and "区分の表示: 実キャプチャ" in out
    with Image.open(poster) as im:
        assert im.size == (640, 360)
    assert erkit(["clips", "poster", str(story), "--scene", "s01"]) == 2


# ------------------------------------------------------------------ erkit make（合成の前に止める）

def _make(story, tmp_path, *, render_mode="interactive", exporter_calls=None, **kw):
    hooks = _hooks(transport=SentenceEngine(), exporter=_exporter([] if exporter_calls is None else exporter_calls))
    return make(_opts(tmp_path, storyboard=story, render_mode=render_mode, **kw), KitConfig(), hooks, log=QUIET)


@needs_ffmpeg
@pytest.mark.parametrize("edit, words", [
    (lambda story, clip: write_definition(story, {"s03": {"path": str(clip.with_name("nai.mp4"))}}), "動画がありません"),
    (lambda story, clip: write_definition(story, {"s03": {"path": str(clip), "end": 30}}), "動画の長さ（10.00 秒）の外"),
    (lambda story, clip: write_definition(story, {"s04": {"path": str(clip)}}), "s04: 動画のシーンには注釈"),
    (lambda story, clip: write_definition(story, {"s01": {"path": str(clip)}}), "s01: interactive の場面の指定"),
])
def test_make_stops_before_synthesis(tmp_path, edit, words):
    story, clip = clip_story(tmp_path)
    edit(story, clip)
    with pytest.raises(MakeError, match=words) as e:
        _make(story, tmp_path)
    assert e.value.exit_code == 2
    assert not (tmp_path / "out").exists()   # 出力フォルダも作っていない（合成の前）


@needs_ffmpeg
def test_dry_run_lists_the_clips_stage(tmp_path, capsys):
    story, _ = clip_story(tmp_path)
    make(_opts(tmp_path, storyboard=story, render_mode="interactive", dry_run=True), KitConfig(), _hooks())
    out = capsys.readouterr().out
    assert "7. clips（動画クリップを重ねる）" in out and "s03（exterior.mp4 の 0〜10 秒）" in out
    assert "u_value.clips.mp4" in out


# ------------------------------------------------------------------ erkit make（interactive・slides で MP4 まで）

@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """同じ台本を、動画を入れずに（base）・10 秒の動画を入れて（clip）、interactive で MP4 まで作る。"""
    if not HAS_FFMPEG:
        pytest.skip("ffmpeg が要ります")
    tmp = tmp_path_factory.mktemp("clips")
    out = {}
    for key in ("base", "clip"):
        story, clip = clip_story(tmp / key, sha=True)
        if key == "base":
            (story.parent / "clips" / "u-value.yaml").unlink()
        res = _make(story, tmp / key)
        out[key] = {"res": res, "run": _run_json(res.out_dir), "mp4": res.out_dir / "u_value.mp4", "clip": clip}
    return out


@needs_ffmpeg
def test_interactive_mp4_with_a_10_second_clip(made):
    run = made["clip"]["run"]
    st = run["stages"]["clips"]
    assert run["status"] == "done" and st["status"] == "ok"
    assert run["stages"]["verify"]["ok"] is True, run["stages"]["verify"]
    [sc] = st["scenes"]
    assert sc["scene"] == "s03" and sc["sha256"] and sc["start"] == 0 and sc["end"] == pytest.approx(10, abs=0.05)
    assert Path(st["video"]).is_file() and (made["clip"]["res"].out_dir / "work" / "clips.json").is_file()
    # 中ほどのコマ: 画像の枠の中は動画（その秒の testsrc2）、1 コマ目の画像（灰色）とは違う
    x, y, w, h = sc["rect"]
    mid = sc["t0"] + min(sc["use_sec"], sc["t1"] - sc["t0"]) / 2
    got = frame_at(made["clip"]["mp4"], mid).crop((x, y, x + w, y + h))
    at = mid - sc["t0"] + sc["start"]
    gray = Image.new("RGB", got.size, (40, 40, 40))
    assert color_dist(got, frame_at(made["clip"]["clip"], at)) < 12            # その秒の動画のコマ
    assert color_dist(got, frame_at(made["clip"]["clip"], (at + 2.5) % 10)) > 40   # 2.5 秒ずれたコマとは違う
    assert color_dist(got, gray) > 40                                             # 1 コマ目の画像（灰色）ではない


@needs_ffmpeg
def test_narration_timing_and_other_scenes_do_not_change(made):
    base, clip = made["base"]["run"], made["clip"]["run"]
    tl = lambda r: json.loads((Path(r["output_dir"]) / "work" / "render-timeline.json").read_text(encoding="utf-8"))
    assert [(s["id"], s["start_frame"], s["end_frame"]) for s in tl(base)["scenes"]] == \
        [(s["id"], s["start_frame"], s["end_frame"]) for s in tl(clip)["scenes"]]
    assert base["stages"]["mux"]["expected_sec"] == clip["stages"]["mux"]["expected_sec"]
    for k in ("video_sec", "audio_sec"):
        assert abs(base["stages"]["mux"][k] - clip["stages"]["mux"][k]) < 0.05
    # 音声は同じ（素材の音は入らない）。ほかのシーンのコマも同じ（再エンコードの差だけ）
    assert pcm_md5(made["base"]["mp4"]) == pcm_md5(made["clip"]["mp4"])
    sc = clip["stages"]["clips"]["scenes"][0]
    for s in tl(clip)["scenes"]:
        if s["id"] == "s03":
            continue
        t = (s["start_frame"] + s["end_frame"]) / 2 / tl(clip)["fps"]
        assert mean_diff(frame_at(made["base"]["mp4"], t), frame_at(made["clip"]["mp4"], t)) < 2, s["id"]
    # s03 でも、動画を重ねる前（画像のフェードの間）と、枠の外（見出し・区分の表示・字幕）は同じ
    x, y, w, h = sc["rect"]
    t = (sc["t0"] + sc["t1"]) / 2
    a, b = frame_at(made["base"]["mp4"], t), frame_at(made["clip"]["mp4"], t)
    assert mean_diff(a.crop((0, 0, a.width, y)), b.crop((0, 0, b.width, y))) < 2          # 見出し
    assert mean_diff(a.crop((0, y + h, a.width, a.height)), b.crop((0, y + h, b.width, b.height))) < 2   # 区分の表示・字幕


@needs_ffmpeg
def test_storyboard_without_clips_keeps_its_output(made):
    run = made["base"]["run"]
    assert run["stages"]["clips"]["status"] == "skipped"
    assert run["stages"]["mux"]["mp4"].endswith("u_value.mp4")
    assert not (made["base"]["res"].out_dir / "work" / "u_value.clips.mp4").exists()


@needs_ffmpeg
def test_long_clip_is_cut_with_a_warning_and_short_clip_holds(tmp_path):
    story, clip = clip_story(tmp_path, clip_seconds=60, end=60)
    res = _make(story, tmp_path / "long")
    run = _run_json(res.out_dir)
    sc = run["stages"]["clips"]["scenes"][0]
    assert sc["cut_sec"] > 0 and any("シーンの終わりで" in w and "秒切りました" in w for w in run["warnings"])
    assert ffprobe_sec(res.out_dir / "u_value.mp4", "v:0") == pytest.approx(run["stages"]["mux"]["video_sec"], abs=0.05)

    write_definition(story, {"s03": {"path": str(clip), "start": 1, "end": 3}})
    res = _make(story, tmp_path / "short")
    run = _run_json(res.out_dir)
    sc = run["stages"]["clips"]["scenes"][0]
    assert sc["use_sec"] == pytest.approx(2) and sc["hold_sec"] > 0 and sc["cut_sec"] == 0
    assert not any("秒切りました" in w for w in run["warnings"])
    # 止めたコマ: 動画の区間の終わりの後も、枠の中は最後のコマのまま（くり返さない）
    x, y, w, h = sc["rect"]
    mp4 = res.out_dir / "u_value.mp4"
    a = frame_at(mp4, sc["t0"] + sc["use_sec"] + 0.3).crop((x, y, x + w, y + h))
    b = frame_at(mp4, sc["t1"] - 0.2).crop((x, y, x + w, y + h))
    assert color_dist(a, b) < 3 and color_dist(a, frame_at(clip, 2.95)) < 12 and color_dist(a, frame_at(clip, 1.1)) > 40


@needs_ffmpeg
def test_resume_from_clips(made, tmp_path):
    out = made["clip"]["res"].out_dir
    story = Path(made["clip"]["run"]["storyboard"]["path"])
    res = make(_opts(tmp_path, storyboard=story, render_mode="interactive", from_stage="clips", out_dir=out),
               KitConfig(), _hooks(transport=SentenceEngine()), log=QUIET)
    run = _run_json(res.out_dir)
    assert run["status"] == "done" and run["resumed"][-1]["from"] == "clips"
    assert run["stages"]["clips"]["status"] == "ok" and run["stages"]["verify"]["ok"] is True


@needs_ffmpeg
def test_slides_overlays_the_deck_image_rect(tmp_path):
    """slides（偽の書き出し: 黒い 320×180 の映像）: deck が記録した画像の位置に、シーンの区間だけ動画が出る。"""
    story, clip = clip_story(tmp_path)
    calls: list = []
    res = _make(story, tmp_path, render_mode="slides", exporter_calls=calls)
    run = _run_json(res.out_dir)
    assert calls and run["status"] == "done" and run["stages"]["clips"]["status"] == "ok"
    rect = run["stages"]["deck"]["image_rects"]["s03"]
    assert set(rect) == {"left", "top", "width", "height"}
    sc = run["stages"]["clips"]["scenes"][0]
    x, y, w, h = sc["rect"]
    assert (x, y) == (round(rect["left"] * 320), round(rect["top"] * 180))
    mp4 = res.out_dir / "u_value.mp4"
    inside = frame_at(mp4, (sc["t0"] + sc["t1"]) / 2)
    black = Image.new("RGB", (w, h))
    assert mean_diff(inside.crop((x, y, x + w, y + h)), black) > 20          # 枠の中は動画
    assert mean_diff(inside.crop((0, 0, inside.width, max(y - 1, 1))), Image.new("RGB", (inside.width, max(y - 1, 1)))) < 3
    before = frame_at(mp4, max(sc["t0"] - 1.0, 0))                             # 前のシーンは黒いまま
    assert mean_diff(before.crop((x, y, x + w, y + h)), black) < 3
    assert pcm_md5(mp4) == pcm_md5(res.out_dir / "u_value.mp4")


def pcm_md5(mp4: Path) -> str:
    return subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(mp4), "-map", "0:a:0", "-f", "md5", "-"],
                          capture_output=True, text=True, check=True).stdout.strip()


def test_make_without_ffprobe_stops_with_exit_1(tmp_path, monkeypatch):
    """ffprobe が無ければ、前提が足りない（終了コード 1）として、合成の前に止める（ffmpeg の無い CI でも動く）。"""
    from explainer_reel_kit.reel.make import MakeStop

    story = _copy_sample(tmp_path)
    text = story.read_text(encoding="utf-8").replace(S03_OLD, S03_NEW.replace("slot_sec: 14\n", ""), 1)
    story.write_text(text, encoding="utf-8")
    write_definition(story, {"s03": {"path": "../media-src/exterior.mp4"}})
    monkeypatch.setattr(cl.shutil, "which", lambda name: None)
    with pytest.raises(MakeStop, match="ffprobe が要ります"):
        make(_opts(tmp_path, storyboard=story, render_mode="interactive", ffprobe="no-ffprobe-here"), KitConfig(),
             _hooks(transport=SentenceEngine()), log=QUIET)
    assert not (tmp_path / "out").exists()


# ------------------------------------------------------------------ slides: PowerPoint のコマの切り上げ（RF1）

PPT_RATE = "1000/33"     # PowerPoint の「ビデオの作成」のフレームレート（1 コマ 33 ms）


def ppt_frames(pptx: Path) -> list[tuple[str, int]]:
    """PowerPoint と同じ数え方: スライド 1 枚ごとの表示時間（切替効果＋自動切替）を 33 ms のコマに切り上げる。"""
    import math
    import zipfile

    from lxml import etree

    from explainer_reel_kit.reel.mux import NS, _slide_names, _transition_info

    out = []
    with zipfile.ZipFile(pptx) as zf:
        for name in _slide_names(zf):
            root = etree.fromstring(zf.read(name))
            adv, trans, _ = _transition_info(root)
            sid = root.find("p:cSld", NS).get("name", "").removeprefix("er:").split("#")[0]
            out.append((sid, math.ceil((adv + trans) / 33)))
    return out


def ppt_like_exporter(calls: list):
    """偽の PowerPoint: 1 枚ごとに切り上げたコマ数で、枚ごとに違う灰色の無音 MP4（160×90、1000/33 fps）を作る。"""
    def run(pptx, out, force):
        calls.append(ppt_frames(pptx))
        proc = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo",
                                 "-pix_fmt", "rgb24", "-s", "160x90", "-r", PPT_RATE, "-i", "-",
                                 "-c:v", "libx264", "-crf", "8", "-pix_fmt", "yuv420p", "-r", PPT_RATE, str(out)],
                                stdin=subprocess.PIPE)
        for i, (_, n) in enumerate(calls[-1]):
            level = 30 + 25 * i
            proc.stdin.write(bytes([level, level, level]) * (160 * 90) * n)
        proc.stdin.close()
        assert proc.wait() == 0
        return {"status": "done"}
    return run


def nth_frame(video: Path, n: int) -> Image.Image:
    raw = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(video), "-vf",
                          f"select=eq(n\\,{n})", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    w, h = (int(x) for x in subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0",
         str(video)], capture_output=True, text=True, check=True).stdout.strip().split(","))
    assert len(raw) >= w * h * 3, f"コマ {n} がありません"
    return Image.frombytes("RGB", (w, h), raw[:w * h * 3])


def saturation(im: Image.Image) -> float:
    r, g, b = mean_rgb(im)
    return max(r, g, b) - min(r, g, b)


@needs_ffmpeg
@pytest.mark.parametrize("case", ["short", "long"])
def test_slides_clip_follows_powerpoint_frame_rounding(tmp_path, case):
    """1000/33 fps・1 枚ごとに切り上げた書き出しで、動画のシーンの最初と最後のコマ、前後のシーンのコマを確かめる。"""
    story, clip = clip_story(tmp_path, clip_seconds=60 if case == "long" else 10)
    write_definition(story, {"s03": ({"path": str(clip), "start": 1, "end": 3} if case == "short"
                                     else {"path": str(clip), "start": 0, "end": 60})})
    calls: list = []
    hooks = _hooks(transport=SentenceEngine(), exporter=ppt_like_exporter(calls))
    res = make(_opts(tmp_path, storyboard=story, render_mode="slides"), KitConfig(), hooks, log=QUIET)
    run = _run_json(res.out_dir)
    assert run["status"] == "done" and run["stages"]["clips"]["status"] == "ok"
    slides = calls[-1]
    idx = [sid for sid, _ in slides].index("s03")
    first = sum(n for _, n in slides[:idx])          # s03 の最初のコマ（切替効果なし）
    end = first + slides[idx][1]                     # 次のシーンの最初のコマ
    sc = run["stages"]["clips"]["scenes"][0]
    assert (sc["f0"], sc["f1"]) == (first, end)
    x, y, w, h = sc["rect"]
    mp4 = res.out_dir / "u_value.mp4"
    box = (x, y, x + w, y + h)
    before, at_first = nth_frame(mp4, first - 1).crop(box), nth_frame(mp4, first).crop(box)
    at_last, after = nth_frame(mp4, end - 1).crop(box), nth_frame(mp4, end).crop(box)
    assert saturation(before) < 10 and abs(mean_rgb(before)[0] - (30 + 25 * (idx - 1))) < 8    # 前のシーン（灰色）
    assert saturation(at_first) > 60 and saturation(at_last) > 60                              # 最初と最後のコマも動画
    assert saturation(after) < 10 and abs(mean_rgb(after)[0] - (30 + 25 * (idx + 1))) < 8      # 次のシーン（灰色）
    if case == "short":   # 止めたコマは最後のコマ（区間の終わり 3 秒の色）
        assert sc["hold_sec"] > 0 and color_dist(at_last, frame_at(clip, 2.95)) < 15
    else:
        assert sc["cut_sec"] > 0 and any("秒切りました" in w_ for w_ in run["warnings"])
    # 全部のコマが動画（s03 の区間に、下の灰色のコマが 1 つも無い）
    sat = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(mp4), "-vf",
                          f"select=between(n\\,{first}\\,{end - 1}),crop={w}:{h}:{x}:{y},signalstats,"
                          "metadata=print:key=lavfi.signalstats.SATAVG:file=-", "-f", "null", "-"],
                         capture_output=True, text=True, check=True).stdout
    values = [float(line.split("=")[1]) for line in sat.splitlines() if "SATAVG" in line]
    assert len(values) == end - first and min(values) > 20


@needs_ffmpeg
def test_slides_frames_sum_rounded_slides(tmp_path):
    """slides_frames は 1 枚ごとに切り上げたコマ数を足す（ms を足してから割るのとは違う）。"""
    story, _ = clip_story(tmp_path)
    calls: list = []
    hooks = _hooks(transport=SentenceEngine(), exporter=ppt_like_exporter(calls))
    res = make(_opts(tmp_path, storyboard=story, render_mode="slides"), KitConfig(), hooks, log=QUIET)
    slides = calls[-1]
    from explainer_reel_kit.storyboard import load_storyboard
    from explainer_reel_kit.reel.make import slide_ids

    ids = slide_ids(load_storyboard(story))
    got = cl.slides_frames(res.out_dir / "u_value.pptx", ids, sum(n for _, n in slides) * 0.033, 1000 / 33)
    t = 0
    for sid, n in slides:
        assert got[sid] == (t, t + n), sid
        t += n

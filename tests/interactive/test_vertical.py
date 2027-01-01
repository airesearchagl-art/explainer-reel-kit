"""縦長（aspect: "9:16"、1080×1920）: 台本の決まり、配置、字幕、描いて検証するまで。横長が変わらないこと。"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from interactive_helpers import timeline_doc, write_doc

from explainer_reel_kit import storyboard as sb
from explainer_reel_kit.interactive import engine
from explainer_reel_kit.interactive.canvas import LANDSCAPE, VERTICAL, canvas, canvas_for, canvas_of_size
from explainer_reel_kit.interactive.engine import Frame, LayoutError, ScaledFrame, new_frame, tw, wrap_heading
from explainer_reel_kit.interactive.pipeline import precheck_scenes
from explainer_reel_kit.interactive.render import Project, Renderer, render
from explainer_reel_kit.interactive.spec import SpecError
from explainer_reel_kit.interactive.subtitles import wrap_subtitle
from explainer_reel_kit.interactive.timeline import validate_timeline
from explainer_reel_kit.interactive.verify import Verifier

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "samples" / "window-condensation" / "window-condensation-sns.storyboard.md"
TEMPLATE = ROOT / "src" / "explainer_reel_kit" / "data" / "templates" / "sns.storyboard.md"
needs_ffmpeg = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg が無い")


@pytest.fixture(autouse=True)
def _back_to_landscape():
    yield
    engine.set_canvas(None)


def _doc(**kw) -> dict:
    return timeline_doc(width=1080, height=1920, **kw)


def _project(tmp_path: Path, doc: dict, parts: dict | None = None) -> Project:
    write_doc(tmp_path / "data" / "render-timeline.json", doc)
    if parts:
        (tmp_path / "scenes").mkdir(exist_ok=True)
        (tmp_path / "scenes" / "scenes.yaml").write_text(
            yaml.safe_dump({"version": 1, "scenes": {k: {"parts": v} for k, v in parts.items()}}, allow_unicode=True),
            encoding="utf-8")
    return Project.from_dir(tmp_path)


def _texts(ops) -> list[tuple]:
    """(文字, 大きさ px, x px, y px)。"""
    return [(k[1], k[3], x, y) for k, x, y, _ in ops if k[0] == "text"]


# ------------------------------------------------------------------ 台本

def _errors(doc) -> list[str]:
    return sb.validate_storyboard(doc, base_dir=SAMPLE.parent).errors


def test_sample_and_template_pass_check():
    for path in (SAMPLE, TEMPLATE):
        rep = sb.validate_file(path)
        assert rep.errors == [] and rep.warnings == [], path.name
        doc = sb.load_storyboard(path)
        assert sb.is_vertical(doc) and doc["reel"]["schema_version"] == "kit-1.3.0"


def test_vertical_needs_interactive_and_kit_1_3_0(clone):
    doc = sb.load_storyboard(SAMPLE)
    d = clone(doc)
    del d["reel"]["render_mode"]
    assert len(_errors(d)) == 1 and _errors(d)[0].startswith("[aspect] reel: 縦長")
    d = clone(doc)
    d["reel"]["schema_version"] = "kit-1.2.0"
    assert len(_errors(d)) == 1 and "kit-1.3.0 以降の台本だけ" in _errors(d)[0]
    d = clone(doc)
    d["reel"]["aspect"] = "1:1"
    assert any(e.startswith("[schema] reel/aspect") for e in _errors(d))


def test_make_refuses_vertical_slides(capsys):
    from explainer_reel_kit.cli import main as erkit

    assert erkit(["make", str(SAMPLE), "--dry-run", "--render-mode", "slides"]) == 2
    assert "--render-mode slides では作れません" in capsys.readouterr().err


# ------------------------------------------------------------------ 画面の形

def test_canvases():
    assert LANDSCAPE.px == (1920, 1080) and VERTICAL.px == (1080, 1920) and VERTICAL.tall and not LANDSCAPE.tall
    assert canvas_for(None) is LANDSCAPE and canvas_for("9:16") is VERTICAL and canvas_of_size(1080, 1920) is VERTICAL
    for bad in ("1:1", "9：16"):
        with pytest.raises(ValueError, match="画面の形"):
            canvas_for(bad)
    with pytest.raises(ValueError, match="画面の大きさ"):
        canvas_of_size(1920, 1920)
    for c in (LANDSCAPE, VERTICAL):   # 画像の枠 ＋ 来歴ラベル（8 ＋ 24 ＋ 8）が、ちょうど字幕の帯まで
        assert c.image_box[1] + c.image_box[3] + 40 == c.sub_top
        assert c.sub_y2[1] + c.sub_size <= c.sub_bottom
    assert VERTICAL.sub_bottom <= VERTICAL.h * 0.82   # 下の約 2 割は空ける


def test_timeline_accepts_only_the_two_sizes():
    assert validate_timeline(timeline_doc()) == [] and validate_timeline(_doc()) == []
    for w, h in ((1920, 1920), (1080, 1080), (1280, 720)):
        assert validate_timeline(timeline_doc(width=w, height=h)), (w, h)


def test_scene_code_names_follow_the_canvas():
    engine.set_canvas("9:16")
    assert (engine.W, engine.H, engine.SUB_TOP) == (720, 1280, 924) and isinstance(new_frame(), ScaledFrame)
    engine.set_canvas(None)
    assert (engine.W, engine.H, engine.SUB_TOP) == (1920, 1080, 940) and type(new_frame()) is Frame


def test_scaled_frame_draws_at_pixels():
    f = ScaledFrame(1.5)
    f.text("文字", 40, 100, size=36, maxw=80)
    f.rr(10, 20, 100, 40, r=8, outline="#ffffff", ow=2)
    f.circ(100, 100, 20, fill="#ffffff")
    assert f.ops[0][0][3] == 54 and f.ops[0][1] == 60 - engine.TP
    assert f.ops[1][0][1:4] == (150, 60, 12) and f.ops[1][0][6] == 3 and f.ops[1][1:3] == (15 - engine.M, 30 - engine.M)
    assert f.ops[2][0][1] == 30
    with pytest.raises(LayoutError, match="枠に入りません"):
        f.text("長い文字", 0, 0, size=36, maxw=80)
    engine.FN["dot"] = lambda n: engine.Image.new("RGBA", (n, n), (255, 0, 0, 255))
    try:
        f.fn("dot", 10, 10, 20)
        key, x, y, _ = f.ops[-1]
        assert (x, y) == (15, 15) and engine.sprite(key)[0].size == (30, 30)
    finally:
        del engine.FN["dot"]


# ------------------------------------------------------------------ 配置

def test_heading_is_large_and_breaks_after_a_comma(tmp_path):
    assert wrap_heading("空気の中に、見えない水がある", 66, 640) == ["空気の中に、", "見えない水がある"]
    assert wrap_heading("短い", 66, 640) == ["短い"]
    doc = _doc()
    doc["scenes"][0].update(heading="空気の中に、見えない水がある", placeholder={"ref": "a.png", "reason": "撮影予定"}, label="撮影前（仮）")
    doc["scenes"][1].update(heading="短い見出し", placeholder={"ref": "b.png", "reason": "撮影予定"}, label="撮影前（仮）")
    heads = _texts(Renderer(_project(tmp_path, doc)).layers(40)[0])[:2]
    assert [t[0] for t in heads] == ["空気の中に、", "見えない水がある"] and all(t[1] == 99 for t in heads)


def test_too_long_heading_stops():
    engine.set_canvas("9:16")
    from explainer_reel_kit.interactive.scenes import draw_heading
    with pytest.raises(LayoutError, match="2 行に入りません"):
        draw_heading(new_frame(), "とても長い見出しの文字" * 6, 1.0)


def test_default_scenes_stay_inside_the_canvas(tmp_path):
    from PIL import Image

    Image.new("RGB", (1600, 900), "white").save(tmp_path / "a.png")
    img = str(tmp_path / "a.png")
    doc = _doc(total=180, scenes=[(c, i * 30, i * 30 + 30) for i, c in enumerate("abcdef")], sentences=[], cues=[],
               meta={"credit": "AivisSpeech：声の名前"})
    s = doc["scenes"]
    s[0].update(title="冬の窓の結露のしくみと減らし方", body=["問いの文です。", "・箇条書き"])
    s[1].update(heading="画像を見る", image=img, label="実キャプチャ")
    s[2].update(heading="撮影の前", placeholder={"ref": "x.png", "reason": "撮影予定"}, label="撮影前（仮）")
    s[3].update(heading="カードを見る", card={"title": "表示名", "text": "説明の文", "meta": "Windows"})
    s[4].update(title="まとめ", body=["まとめの文です。"], image=img, label="説明用再構成図")
    s[5].update(title="まとめ", body=["短い文"])
    r = Renderer(_project(tmp_path, doc))
    seen = []
    for i in range(6):
        ops = r.layers(i * 30 + 29)[0]
        seen += [t[0] for t in _texts(ops)]
        for text, size, x, y in _texts(ops):
            assert 0 < x and x + tw(text, "B", size) <= 1080 + 2 and y > 100, text
            assert y + size < VERTICAL.to_px(VERTICAL.sub_top) or text.startswith("ナレーション音声"), text
        assert r.frame_image(i * 30 + 29).size == (1080, 1920)
    assert {"実キャプチャ", "撮影前（仮）", "説明用再構成図", "ナレーション音声: AivisSpeech：声の名前"} <= set(seen)


SENT = [{"id": "a-1", "scene": "a", "spoken": "一つ目の文です。", "start_sec": 0.1, "end_sec": 0.4}]


def _compiled(tmp_path, parts):
    return Renderer(_project(tmp_path, _doc(scenes=[("a", 0, 90)], sentences=SENT, cues=[]), {"a": parts})).scenes.compiled["a"].parts


def test_parts_are_stacked(tmp_path):
    cards = {"type": "cards", "numbered": True, "items": [{"title": "一"}, {"title": "二"}, {"title": "三"}]}
    head, c = _compiled(tmp_path, [{"type": "header", "title": "見出し", "progress": {"total": 3, "current": 1}}, cards])
    assert (head.x, head.w) == (40, 640) and head.size == VERTICAL.head_sizes[0]
    assert c.cols == 1 and len({b[0] for b in c.boxes}) == 1 and c.y == VERTICAL.content_top
    _, c = _compiled(tmp_path, [{"type": "header", "title": "見出し"}, dict(cards, columns=3)])
    assert c.cols == 3
    for part in ({"type": "number", "items": [{"value": "12"}, {"value": "34"}]},
                 {"type": "flow", "items": [{"text": "調べる"}, {"text": "直す"}]},
                 {"type": "compare", "left": {"title": "前"}, "right": {"title": "後"}}):
        p, = _compiled(tmp_path, [part])
        a, b = p.boxes
        assert a[0] == b[0] and a[2] == b[2] == 640 and a[1] + a[3] < b[1], part["type"]
        assert b[1] + b[3] <= p.y + p.h + 0.5 <= VERTICAL.sub_top + 1, part["type"]


def test_parts_that_do_not_fit_stop(tmp_path):
    with pytest.raises(SpecError, match="y 924 より下"):
        _compiled(tmp_path, [{"type": "cards", "box": [40, 700, 640, 300], "items": [{"title": "一"}]}])
    with pytest.raises(LayoutError, match="列の幅の合計"):
        _compiled(tmp_path, [{"type": "table", "columns": ["a", "b"], "widths": [400, 400], "rows": [["一", "二"]]}])


def _note_ops(tmp_path, anns, wide=False, size=(640, 480)):
    """注記つきの画像を描いた表示リスト（出そろった時）と、px への倍率。"""
    from PIL import Image

    (tmp_path / "scenes" / "assets").mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, "white").save(tmp_path / "scenes" / "assets" / "p.png")
    part = {"type": "image", "images": [{"src": "p.png"}], "annotations": anns}
    doc = timeline_doc(sentences=[], cues=[]) if wide else _doc(sentences=[], cues=[])
    r = Renderer(_project(tmp_path, doc, {"a": [part]}))
    return r.layers(44)[0]


def _leader_and_chip(ops):
    """引き出し線の (始まり, 終わり) と、札の枠 (x0, y0, x1, y1)。どちらも px。"""
    (rel, x0, y0), = [(k[1], x, y) for k, x, y, _ in ops if k[0] == "path"]
    chip, = [(x + engine.M, y + engine.M, x + engine.M + k[1], y + engine.M + k[2])
             for k, x, y, _ in ops if k[0] == "rr" and k[4] == "#ffffffe0"]
    return [(x0 + a, y0 + b) for a, b in (rel[0], rel[-1])], chip


@pytest.mark.parametrize("dx,dy", [(None, None), (-120, -60), (120, 60), (-120, 80), (0, -90), (160, 0), (300, 10)])
@pytest.mark.parametrize("x", [2, 200, 420, 560, 638])
def test_note_leader_always_meets_its_label(tmp_path, x, dx, dy):
    """図のどこを指しても、札は枠の中、線は画面の中で札に届き、札は指した点を隠さない。"""
    an = {"shape": "label", "xy": [x, 240], "text": "右下の長めの注記の文です"}
    an.update({k: v for k, v in (("dx", dx), ("dy", dy)) if v is not None})
    (start, end), (x0, y0, x1, y1) = _leader_and_chip(_note_ops(tmp_path, [an]))
    assert 60 - 2 <= x0 and x1 <= 1020 + 2
    assert 0 <= end[0] <= 1080
    gap = max(x0 - end[0], end[0] - x1, y0 - end[1], end[1] - y1, 0)
    assert gap <= 14, (end, (x0, y0, x1, y1))                       # 横長と同じく、札の横では 8 目盛りだけ離れる
    assert not (x0 < start[0] < x1 and y0 < start[1] < y1)


def test_note_that_fits_is_not_moved_and_landscape_is_unchanged(tmp_path):
    an = {"shape": "label", "xy": [100, 240], "text": "近くの注記"}
    (s, e), (x0, _, _, _) = _leader_and_chip(_note_ops(tmp_path / "t", [an]))
    assert (e[0] - s[0], e[1] - s[1]) == (180, -90) and abs(x0 - e[0] - 12) <= 1
    an = {"shape": "label", "xy": [638, 240], "text": "右下の長めの注記の文です"}   # 横長は、端でも元の向きのまま
    (s, e), (x0, _, _, _) = _leader_and_chip(_note_ops(tmp_path / "w", [an], wide=True))
    assert (e[0] - s[0], e[1] - s[1]) == (120, -60) and abs(x0 - e[0] - 8) <= 1


def test_box_text_stays_inside_and_too_long_notes_stop(tmp_path):
    ops = _note_ops(tmp_path, [{"shape": "box", "rect": [560, 100, 70, 60], "text": "枠の下に出す長めの文"}])
    t, size, x, _ = next(t for t in _texts(ops) if t[0].startswith("枠の下"))
    assert x + engine.TP + tw(t, "B", size) <= 1020 + 2
    with pytest.raises(LayoutError, match="注記が枠の幅に入りません"):
        _note_ops(tmp_path, [{"shape": "label", "xy": [10, 10], "text": "とても長い注記の文" * 4}])


def test_provenance_label_is_on_the_left(tmp_path):
    """右の端は投稿のアプリのボタンが重なるので、必ず見せる来歴ラベルは左に寄せる。"""
    t = next(t for t in _texts(_note_ops(tmp_path, [])) if t[0] == "説明用再構成図")
    assert abs(t[2] + engine.TP - 60) <= 1
    engine.set_canvas("9:16")
    from explainer_reel_kit.interactive.scenes import draw_label
    f = new_frame()
    draw_label(f, "実キャプチャ")
    assert abs(_texts(f.ops)[0][2] + engine.TP - 60) <= 1


def test_subtitles_use_the_narrow_band(tmp_path):
    text = "部屋の空気には、目に見えない水が混じっています"
    assert wrap_subtitle(text) == [text]
    r = Renderer(_project(tmp_path, _doc(cues=[{"text": text, "start_frame": 0, "end_frame": 30}])))
    lines = _texts(r.layers(5)[1])
    assert [t[0] for t in lines] == ["部屋の空気には、", "目に見えない水が混じっています"]
    for t, size, x, y in lines:
        assert size == 54 and abs(x + engine.TP + tw(t, "R", size) / 2 - 540) <= 1
        assert VERTICAL.to_px(924) < y and y + size < VERTICAL.to_px(1044)


def test_two_renderers_keep_their_own_canvas(tmp_path):
    wide = Renderer(_project(tmp_path / "w", timeline_doc()))
    tall = Renderer(_project(tmp_path / "t", _doc()))
    before = Renderer(_project(tmp_path / "w", timeline_doc())).frame_image(20).tobytes()
    assert tall.frame_image(20).size == (1080, 1920)
    im = wide.frame_image(20)
    assert im.size == (1920, 1080) and im.tobytes() == before


# ------------------------------------------------------------------ 見本・描いて検証する

def test_sample_scenes_pass_precheck_and_canvas_is_restored():
    info = precheck_scenes(SAMPLE, sb.load_storyboard(SAMPLE), log=lambda s: None)
    assert info["status"] == "ok" and info["scenes"] == ["s03"]
    assert canvas() is LANDSCAPE


@needs_ffmpeg
def test_render_and_verify_vertical(tmp_path):
    proj = _project(tmp_path / "p", _doc())
    out = tmp_path / "out" / "x.mp4"
    rec = render(proj, out, jobs=1, log=lambda s: None)
    assert rec["size"] == [1080, 1920]
    v = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(out)]))["streams"][0]
    assert (v["width"], v["height"]) == (1080, 1920)
    res = Verifier(Renderer(proj), out, tmp_path / "out" / "checks", log=lambda s: None).run()
    assert res["ok"], json.dumps({k: res[k].get("ok") for k in res if isinstance(res[k], dict)})
    assert res["subtitles"]["mismatched_frames"] == 0

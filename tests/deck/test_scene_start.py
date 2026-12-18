"""シーンの始めの白い間（KA-09）。

画像はアニメーションせず、スライドが出た時から見せる（見出しより後に出ない）。画面テキスト・枠・矢印が出る時刻は、
画像がフェードしていたとき（直す前）と同じ（ナレーションの段落の時刻からずらさない）。
仮の枠（灰色の図形）は今までどおりフェードインする。
"""
import pytest
from pptx import Presentation

from deck_helpers import SAMPLES

from explainer_reel_kit.deck import build_deck
from explainer_reel_kit.deck import recipes as r
from explainer_reel_kit.deck.builder import load_storyboard
from explainer_reel_kit.deck.recipes import SceneShapes, box_targets, scene_steps

HEAD, IMG, TEXT, BOX1, BOX2, ARROW = 2, 3, 4, 5, 6, 7

# 直す前の本体の時刻（見出し → 画像のフェード → 画面テキスト）
OLD_IMAGE_END = r.LEAD_IN + r.FADE + r.GAP + r.IMAGE_FADE
OLD_BASE_END = OLD_IMAGE_END + r.GAP + r.FADE


def starts(steps):
    """各効果の開始時刻（スライド開始から ms）: [(spid, kind, start)]。"""
    out, t = [], 0
    for st in steps:
        for e in st.effects:
            out.append((e.spid, e.kind, t + e.delay))
        t += st.length
    return out


def shapes(text=True, boxes=()):
    return SceneShapes(heading=HEAD, image=IMG, text=TEXT if text else None, boxes=list(boxes),
                       box=boxes[0] if boxes else None, text_paragraphs=1)


@pytest.mark.parametrize("recipe", ["fade_sequence", "highlight_box", "arrow_move", "text_build"])
def test_image_is_not_animated(recipe):
    sh = shapes(boxes=(BOX1,))
    sh.arrow = ARROW
    steps, _ = scene_steps(recipe, sh, {}, 100, 100, adv_ms=10000)
    assert IMG not in [spid for spid, _, _ in starts(steps)]   # 画像に効果が無い＝最初から見えている


def test_heading_time_unchanged_and_text_time_unchanged():
    steps, _ = scene_steps("fade_sequence", shapes(), {}, 100, 100)
    got = {spid: t for spid, _, t in starts(steps)}
    assert got[HEAD] == r.LEAD_IN
    assert got[TEXT] == OLD_IMAGE_END + r.GAP      # 画面テキストは前と同じ時刻
    assert sum(s.length for s in steps) == OLD_BASE_END


@pytest.mark.parametrize("text", [True, False])
@pytest.mark.parametrize("cue_ms", [None, [1200, 5200], [4000, 9000]])
def test_box_times_unchanged(text, cue_ms):
    """枠の時刻は、画像がフェードしていたとき（本体の終わり＝直す前）を基準にした box_targets と同じ。"""
    old_end = OLD_BASE_END if text else OLD_IMAGE_END
    want = box_targets(2, old_end, 12000, cue_ms)
    steps, _ = scene_steps("highlight_box", shapes(text=text, boxes=(BOX1, BOX2)), {}, 100, 100,
                           adv_ms=12000, cue_ms=cue_ms)
    fades = [t for spid, kind, t in starts(steps) if kind == "fade_in" and spid in (BOX1, BOX2)]
    assert fades[0] == want[0]
    # 2 つ目は前の枠を消してから（BOX_EXIT の後）出る。消し始めが目標の時刻
    exits = [t for spid, kind, t in starts(steps) if kind == "fade_out"]
    assert exits == [want[1]] and fades[1] == want[1] + r.BOX_EXIT


def test_arrow_time_unchanged():
    sh = shapes()
    sh.arrow = ARROW
    steps, _ = scene_steps("arrow_move", sh, {}, 100, 100)
    got = [t for spid, kind, t in starts(steps) if spid == ARROW and kind == "fade_in"]
    assert got == [OLD_BASE_END + r.GAP]


def test_arrow_time_unchanged_without_text():
    sh = shapes(text=False)
    sh.arrow = ARROW
    steps, _ = scene_steps("arrow_move", sh, {}, 100, 100)
    got = [t for spid, kind, t in starts(steps) if spid == ARROW and kind == "fade_in"]
    assert got == [OLD_IMAGE_END + r.GAP]


def test_text_build_first_paragraph_time_unchanged():
    sh = shapes()
    sh.text_paragraphs = 2
    steps, _ = scene_steps("text_build", sh, {}, 100, 100)
    got = [t for spid, kind, t in starts(steps) if spid == TEXT]
    assert got[0] == OLD_IMAGE_END + r.GAP and got[1] == got[0] + r.FADE + r.GAP


def test_no_heading_image_still_static():
    sh = SceneShapes(image=IMG, text=TEXT)
    steps, _ = scene_steps("fade_sequence", sh, {}, 100, 100)
    assert [(spid, t) for spid, _, t in starts(steps)] == [(TEXT, r.LEAD_IN + r.IMAGE_FADE + r.GAP)]


def test_shape_image_still_fades_with_same_times():
    """図形（撮影前の仮の枠・文字だけのカード）は今までどおりフェードインし、時刻も同じ。"""
    sh = shapes(boxes=(BOX1,))
    sh.image_is_shape = True
    steps, _ = scene_steps("highlight_box", sh, {}, 100, 100, adv_ms=10000)
    got = {spid: t for spid, kind, t in starts(steps) if kind == "fade_in"}
    assert got[IMG] == r.LEAD_IN + r.FADE + r.GAP and got[TEXT] == OLD_IMAGE_END + r.GAP
    assert got[BOX1] == box_targets(1, OLD_BASE_END, 10000, None)[0]


def _animated_ids(slide) -> set[str]:
    xml = slide._element.xml.replace("'", '"')
    return {s.split('"')[1] for s in xml.split("spTgt spid=")[1:]}


@pytest.mark.parametrize("key", ["mixed"])
def test_built_slides_show_pictures_from_start(tmp_path, key):
    """作った .pptx: 画像（PICTURE）には効果が無く、見出しはフェードする。仮の枠（図形）はフェードする。"""
    res = build_deck(SAMPLES[key], tmp_path / f"{key}.pptx")
    doc = load_storyboard(SAMPLES[key], None)
    prs = Presentation(str(res.output))
    seen_picture = 0
    for slide in list(prs.slides)[1:1 + len(doc["scenes"])]:
        animated = _animated_ids(slide)
        heads = [s for s in slide.shapes if s.name == "Heading"]
        for pic in (s for s in slide.shapes if s.shape_type == 13):   # PICTURE
            assert str(pic.shape_id) not in animated
            seen_picture += 1
        if heads and animated:
            assert str(heads[0].shape_id) in animated
    assert seen_picture >= 1

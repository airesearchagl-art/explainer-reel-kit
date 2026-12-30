"""注釈位置（marks）で、部品の中の一部（``{selector, box}``）を指す: 書き方の検証・枠の計算・架空の図面での撮影。

図面はテストの中で canvas に描く架空のもの。指す所は 1 色で塗り、撮れた画像の色で、枠が重なっているかを確かめる。
"""
from __future__ import annotations

import json

import pytest
import yaml

from conftest import write_storyboard
from explainer_reel_kit import marks as mk
from explainer_reel_kit.capture.web import capture as wc
from explainer_reel_kit.capture.web import overlay, region


def _part(x, y, w, h, selector="#plan"):
    return {"selector": selector, "box": {"x": x, "y": y, "w": w, "h": h}}


def _mm(x, y, w, h):
    """図面での位置（mm、A3 横）から割合にする。説明（capture-web.md）の書き方と同じ。"""
    return _part(round(x / 420, 4), round(y / 297, 4), round(w / 420, 4), round(h / 297, 4))


def _doc(**scenes):
    return {"schema": wc.ACTIONS_SCHEMA, "reel_id": "t",
            "defaults": {"settle_ms": 0, "timeout_ms": 5000, "device_scale_factor": 1.5}, "scenes": scenes}


def _errors(spec):
    return wc.validate_actions(_doc(s01={"marks": {"m": spec}}))


# ---------------------------------------------------------------- 書き方の検証（ブラウザ不要）

@pytest.mark.parametrize("spec", [
    _part(0, 0, 1, 1), _part(0.3452, 0.2424, 0.0476, 0.0168), _part(0.6667, 0, 0.3334, 1),      # 丸めで端がわずかに超える
    [_part(0, 0, 0.5, 0.5), "#legend"], ["#a", "#b"], "#a",
])
def test_valid(spec):
    assert _errors(spec) == []


@pytest.mark.parametrize("spec,msg", [
    ({"box": {"x": 0, "y": 0, "w": 1, "h": 1}}, "selector"), (_part(0, 0, 1, 1, " "), "selector"),
    ({"selector": "#a"}, "4 項目"), ({"selector": "#a", "box": [0, 0, 1, 1]}, "4 項目"),
    ({"selector": "#a", "box": {"x": 0, "y": 0, "w": 1}}, "4 項目"),
    ({"selector": "#a", "box": {"x": 0, "y": 0, "width": 1, "height": 1}}, "4 項目"),
    ({**_part(0, 0, 1, 1), "pad": 3}, "使えない項目です: pad"),
    (_part("0.1", 0, 0.1, 0.1), "box.x は数値"), (_part(0, True, 0.1, float("nan")), "box.y・h は数値"),
    (_part("145/420", 0, 0.1, 0.1), "145/420 なら 0.3452"), (_part(0, 0, "10%", 0.1), "10% なら 0.1"),
    (_part(145, 72, 20, 5), "割合（0〜1）"), (_part(34.5, 0, 0.1, 0.1), "割合（0〜1）"),
    (_part(-0.1, 0, 0.1, 0.1), "0 以上"), (_part(0.1, 0.1, 0, 0.1), "0 より大きい"),
    (_part(0.5, 0.1, 0.7, 0.1), "右からはみ出します（x ＋ w ＝ 1.2"), (_part(0.1, 0.5, 0.1, 0.6), "下からはみ出します（y ＋ h ＝ 1.1"),
    ([], "セレクタの並び"), (3, "セレクタの並び"), (["#a", ""], "セレクタの並び"),
])
def test_invalid(spec, msg):
    errs = _errors(spec)
    assert len(errs) == 1 and errs[0].startswith("scenes.s01.marks.m") and msg in errs[0], errs


def test_error_in_a_list_tells_which():
    errs = _errors(["#a", _part(2, 0, 0.1, 0.1)])
    assert errs and errs[0].startswith("scenes.s01.marks.m[2]: ")


def test_yaml_keys_are_strings():
    """操作定義の y が、YAML の真偽値に読み替えられない。"""
    assert yaml.safe_load("{x: 0.1, y: 0.2, w: 0.3, h: 0.4}") == {"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.4}


# ---------------------------------------------------------------- 枠の計算（ブラウザ不要）

BOX = {"x": 0.25, "y": 0.5, "w": 0.5, "h": 0.25}      # 400×200 の部品なら (100, 100) から 200×50


@pytest.mark.parametrize("visible,want", [
    ((0, 0, 400, 200), (110, 120, 200, 50)),            # 全部見えている
    ((100, 100, 200, 50), (110, 120, 200, 50)),         # 指した所だけ見えている
    ((108, 0, 292, 200), (117, 120, 193, 50)),          # 左がわずかに隠れる → 見えている範囲に切り詰める
])
def test_locate(visible, want):
    css, seen = region.locate((10, 20, 400, 200), BOX, visible)
    assert css == pytest.approx(want) and seen >= mk.MIN_INSIDE


@pytest.mark.parametrize("visible,seen", [
    ((0, 0, 400, 124), 0.5), ((0, 0, 199, 200), 0.5), ((0, 0, 400, 50), 0), ((0, 0, 0, 0), 0), ((350, 0, 50, 200), 0),
])
def test_locate_hidden(visible, seen):
    css, got = region.locate((10, 20, 400, 200), BOX, visible)
    assert css is None and got == pytest.approx(seen, abs=0.01)


# ---------------------------------------------------------------- 架空の図面を撮る

PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>
body{margin:0;font:16px sans-serif;background:#eef1f4} #bar{height:40px;padding:8px 16px;box-sizing:border-box}
#view{width:900px;height:400px;margin-left:30px;overflow:auto;background:#fff;border:2px solid #789}
#plan{display:block} #legend{margin:10px 30px;width:200px;height:40px;background:#cde} #tail{height:900px}
</style></head><body>
<div id="bar">架空の図面ビューア <button id="big" onclick="draw(5)">拡大</button> <button id="fit" onclick="draw(2)">全体</button>
<button id="framed" onclick="draw(2); plan.style.cssText = 'border:12px solid #456;padding:9px 17px 5px 21px'">縁つき</button>
<button id="shrunk" onclick="draw(5); plan.style.cssText = 'width:700px'">縮めて表示</button></div>
<div id="view"><canvas id="plan"></canvas></div><div id="legend">凡例</div><div id="tail"></div>
<script>
// A3 横（420×297mm）の架空の平面図。k は 1mm の画面での大きさ（px）
function draw(k) {
  const c = document.getElementById('plan'); c.width = 420 * k; c.height = 297 * k;
  const g = c.getContext('2d'); g.scale(k, k); g.fillStyle = '#fff'; g.fillRect(0, 0, 420, 297);
  g.strokeStyle = '#333'; g.lineWidth = 1; g.strokeRect(10, 10, 400, 277);
  g.lineWidth = 2; g.strokeRect(60, 40, 300, 180); g.lineWidth = 1.2;
  g.beginPath(); g.moveTo(210, 40); g.lineTo(210, 220); g.moveTo(60, 140); g.lineTo(210, 140); g.stroke();
  g.fillStyle = '#333'; g.font = '9px sans-serif'; g.fillText('A 室', 145, 64); g.fillText('B 室', 120, 175); g.fillText('C 室', 280, 130);
  g.fillStyle = '#ff00ff'; g.fillRect(145, 72, 20, 5); g.fillRect(300, 200, 40, 10);       // 指す所
  g.fillStyle = '#000'; g.font = '2.4px sans-serif'; g.fillText('CH=2,600', 147, 75.2); g.font = '3.4px sans-serif'; g.fillText('間仕切りを移動', 305, 206);
}
draw(2);
</script></body></html>"""

HEIGHT, NOTE = _mm(145, 72, 20, 5), _mm(300, 200, 40, 10)
TO_TOP = {"op": "scroll_to", "selector": "#plan", "block": "start"}
BIG = {"op": "click", "selector": "#big"}


@pytest.fixture
def shoot(tmp_path, browser_opts):
    site = tmp_path / "site"
    site.mkdir()
    (site / "plan.html").write_text(PAGE, encoding="utf-8")

    def run(**scenes):
        sb = write_storyboard(tmp_path / "t.storyboard.json", [
            {"id": sid, "image": {"source": "web", "ref": f"captures/t/{sid}.png", "label": "実キャプチャ"},
             "capture": {"url": "http://127.0.0.1:8000/plan.html", "steps": ["テスト"], "viewport": {"width": 1000, "height": 560}}}
            for sid in scenes], confidentiality=None)
        (tmp_path / "t.actions.yaml").write_text(yaml.safe_dump(_doc(**scenes), allow_unicode=True), encoding="utf-8")
        out = tmp_path / "out"
        res = wc.run_capture(sb, out, serve=site, log=lambda *_: None, **browser_opts)
        docs = {}
        for r in res["scenes"]:
            docs[r["id"]] = json.loads((out / f"captures/t/{r['id']}.marks.json").read_text(encoding="utf-8"))["marks"]
        return {r["id"]: r for r in res["scenes"]}, docs, out

    return run


def _fits(png, px):
    """枠の内側の縁は塗った色で、外側の縁は違う色か（枠が塗った所にぴったり重なっている）。"""
    from PIL import Image

    im = Image.open(png).convert("RGB")

    def painted(x, y):
        r, g, b = im.getpixel((round(x), round(y)))
        return r > 200 and g < 60 and b > 200

    x0, y0, x1, y1 = px["x"], px["y"], px["x"] + px["w"], px["y"] + px["h"]
    cx, cy = x0 + px["w"] / 2, y0 + px["h"] / 2
    inside = [(x0 + 3, cy), (x1 - 4, cy), (cx, y0 + 3), (cx, y1 - 4)]
    outside = [(x0 - 4, cy), (x1 + 3, cy), (cx, y0 - 4), (cx, y1 + 3)]
    return [painted(*p) for p in inside] == [True] * 4 and [painted(*p) for p in outside] == [False] * 4


def test_region_lands_on_the_drawing(shoot, tmp_path):
    """同じ書き方のまま、倍率・スクロール・撮り方が変わっても、図面の同じ所に重なる。"""
    by, docs, out = shoot(
        s01={"reset": True, "actions": [], "marks": {"height": HEIGHT, "legend": "#legend"}},
        s02={"actions": [BIG, TO_TOP], "marks": {"height": HEIGHT}},                                   # 拡大し、欄の上端に合わせる
        s03={"actions": [{"op": "click", "selector": "#fit"}, {"op": "scroll_to", "selector": "#plan", "block": "end"}],
             "marks": {"note": NOTE}},                                                                  # 欄の中で下へ
        s04={"actions": [TO_TOP], "shot": {"type": "element", "selector": "#view"}, "marks": {"height": HEIGHT}},
        s05={"actions": [{"op": "scroll", "y": 300}], "shot": {"type": "full_page"}, "marks": {"height": HEIGHT}},  # 画面の外でも写る
    )
    assert {k: r["status"] for k, r in by.items()} == dict.fromkeys(by, "ok"), by
    for sid, name in (("s01", "height"), ("s02", "height"), ("s03", "note"), ("s04", "height"), ("s05", "height")):
        assert _fits(out / f"captures/t/{sid}.png", docs[sid][name]["px"]), (sid, docs[sid])
    assert docs["s02"]["height"]["px"]["w"] == pytest.approx(20 * 5 * 1.5, abs=2)
    assert docs["s01"]["height"]["how"].startswith("selector: #plan の中 (x 0.3452")
    assert docs["s01"]["legend"]["how"] == "selector: #legend"
    assert overlay.build_overlay(out / wc.RESULT_NAME, tmp_path / "check.png") == list(by)


def test_bordered_and_shrunk_canvas(shoot):
    """枠線と余白のある部品は、それを含む外側に対する割合で書く。CSS で縮めた canvas は、描いた大きさではなく見た目の大きさに対する割合。"""
    left, top, w, h = 12 + 21, 12 + 9, 840 + 24 + 38, 594 + 24 + 14       # 縁つきの部品の、図面までの距離と外側の大きさ（px）
    framed = _part((left + 290) / w, (top + 144) / h, 40 / w, 10 / h)
    by, docs, out = shoot(
        s01={"reset": True, "actions": [{"op": "click", "selector": "#framed"}], "marks": {"height": framed, "plan": _part(0, 0, 0.9, 0.5)}},
        s02={"reset": True, "actions": [{"op": "click", "selector": "#shrunk"}], "marks": {"height": HEIGHT}},
    )
    assert {k: r["status"] for k, r in by.items()} == dict.fromkeys(by, "ok"), by
    for sid in by:
        assert _fits(out / f"captures/t/{sid}.png", docs[sid]["height"]["px"]), (sid, docs[sid])
    assert docs["s02"]["height"]["px"]["w"] == pytest.approx(20 * 700 / 420 * 1.5, abs=2)


def test_offset_keeps_the_part_below_a_fixed_header(shoot):
    """説明（capture-web.md）のとおり、負の offset で、上端に合わせた部品をヘッダーの高さの分だけ下げられる。"""
    by, docs, _ = shoot(s01={"reset": True, "actions": [{**TO_TOP, "selector": "#legend", "offset": -64}], "marks": {"legend": "#legend"}})
    assert by["s01"]["status"] == "ok", by
    assert docs["s01"]["legend"]["px"]["y"] == pytest.approx(64 * 1.5, abs=2)


def test_whole_box_and_lists_match_plain_selectors(shoot):
    by, docs, _ = shoot(s01={"reset": True, "actions": [{"op": "scroll", "y": 0}], "marks": {
        "plain": "#legend", "whole": _part(0, 0, 1, 1, "#legend"),
        "plain_two": ["#bar", "#legend"], "two": ["#bar", _part(0, 0, 1, 1, "#legend")],
        "span": [HEIGHT, "#legend"], "height": HEIGHT}})
    m = docs["s01"]
    assert by["s01"]["status"] == "ok", by
    assert m["whole"]["box"] == m["plain"]["box"] and m["two"]["box"] == m["plain_two"]["box"]
    assert m["span"]["px"]["y"] == m["height"]["px"]["y"]
    assert m["span"]["px"]["y"] + m["span"]["px"]["h"] == pytest.approx(m["plain"]["px"]["y"] + m["plain"]["px"]["h"], abs=1)


def test_hidden_or_tiny_region_fails_the_scene(shoot):
    by, docs, _ = shoot(
        s01={"reset": True, "actions": [BIG, TO_TOP], "marks": {"note": NOTE, "height": HEIGHT, "plan": "#plan"}},   # 欄の下に隠れている
        s02={"reset": True, "actions": [{"op": "scroll", "y": 600}], "marks": {"height": HEIGHT}},      # 画面の外
        s03={"reset": True, "actions": [], "marks": {"dot": _part(0.5, 0.5, 0.001, 0.001), "none": _part(0, 0, 1, 1, "#nothing")}},
    )
    e1 = by["s01"]["error"]
    assert by["s01"]["status"] == "failed" and "mark note: 部品の中のスクロールなどで隠れています（見えているのは 0%" in e1
    assert "scroll_to" in e1 and "#plan の中 (x 0.7143" in e1 and "mark height" not in e1
    assert set(docs["s01"]) == {"height"}      # 見えている所は記録する
    assert "mark plan: 画像からはみ出しています" in e1      # セレクタだけの書き方は、今までどおり画像の範囲で確かめる
    assert "mark height: 画像からはみ出しています（画像内 0%）" in by["s02"]["error"]
    assert "mark dot: 小さすぎます" in by["s03"]["error"] and "mark none: 見つかりません: #nothing" in by["s03"]["error"]

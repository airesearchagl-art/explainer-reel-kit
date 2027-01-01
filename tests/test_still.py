"""問いの絵（erkit still）: 要点シートの検査、区分、答えを出さない決まり、3 つの形、はみ出し、外の URL。"""
from __future__ import annotations

import json
import re

import pytest
import yaml
from PIL import Image

from conftest import ROOT, write_storyboard
from explainer_reel_kit import still
from explainer_reel_kit.cli import main

SAMPLE = ROOT / "samples" / "window-condensation" / "window-condensation.points.yaml"
CSS = (ROOT / "samples" / "_shared" / "still.css").read_text(encoding="utf-8")

BODY = """<div class="question"><div data-point="still.1"></div><div class="accent" data-point="still.2"></div></div>
<div class="brand"><div class="name" data-point="name"></div><div class="tagline" data-point="tagline"></div></div>
<div class="label" data-point="label"></div>"""


def _points(**over):
    doc = {
        "format": still.FORMAT, "id": "t", "confidentiality": "general", "name": "ためし", "tagline": "ためしの一言",
        "question": {"video": "どうなる？", "still": ["これを", "動かすと？"]}, "answer": "こうなる",
        "stills": {"question": {"src": "stills/q.html"}},
    }
    doc.update(over)
    return {k: v for k, v in doc.items() if v is not None}


def _setup(tmp_path, body=BODY, head="", **over):
    (tmp_path / "stills").mkdir(exist_ok=True)
    (tmp_path / "stills" / "still.css").write_text(CSS, encoding="utf-8")
    (tmp_path / "stills" / "q.html").write_text(
        f"<!doctype html><html lang='ja'><head><meta charset='utf-8'><link rel='stylesheet' href='still.css'>{head}"
        f"</head><body>{body}</body></html>", encoding="utf-8")
    p = tmp_path / "t.points.yaml"
    p.write_text(yaml.safe_dump(_points(**over), allow_unicode=True), encoding="utf-8")
    return p


def _quiet(*_):
    pass


@pytest.fixture
def no_browser(monkeypatch):
    """描き始める前に止まることを確かめる（ブラウザを起動したら失敗）。"""
    def boom():
        raise AssertionError("ブラウザを起動した")
    monkeypatch.setattr(still.br, "sync_playwright", boom)


# ---------------------------------------------------------------- 来歴の表示が読めるか

def _contrast(a, b) -> float:
    """文字と背景の明暗の比（WCAG の式）。色は 0〜255 の RGB。"""
    def lum(c):
        v = [x / 255 / 12.92 if x / 255 <= 0.03928 else ((x / 255 + 0.055) / 1.055) ** 2.4 for x in c[:3]]
        return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_label_band_is_readable_on_any_picture():
    """白い絵の上でも、来歴の文字と帯の明暗の比が 7 以上（薄くする opacity は使わない）。"""
    css = re.search(r"\n\.label \{(.*?)\}", CSS, re.S).group(1)
    r, g, b, a = (float(v) for v in re.search(r"background: rgba\((.*?)\)", css).group(1).split(","))
    band = [c * a + 255 * (1 - a) for c in (r, g, b)]
    assert "color: #ffffff" in css and "opacity" not in css
    assert _contrast((255, 255, 255), band) >= 7


def test_label_is_readable_in_the_real_pictures(tmp_path, browser_opts):
    """見本を実際に描き、3 つの形とも、来歴の表示の場所で文字と帯の明暗の比が 7 以上。"""
    still.run_still(SAMPLE, tmp_path, scale=1, log=_quiet, **browser_opts)
    pictures = {im.size: im.convert("RGB") for im in (Image.open(p) for p in sorted(tmp_path.glob("*.png")))}
    # 帯の内側（右下から 26・16px、縦長は左から 60・下から 268px。帯の高さは約 49px、9 字で約 284px）
    boxes = {(1920, 1080): (1640, 1022, 1888, 1060), (1080, 1350): (800, 1292, 1048, 1330),
             (1080, 1920): (66, 1610, 314, 1648)}
    assert set(pictures) == set(boxes)
    for size, box in boxes.items():
        px = sorted(pictures[size].crop(box).getdata(), key=sum)
        band, text = px[len(px) // 2], px[-20]   # 字の画より帯の面が広いので、真ん中の明るさが帯
        assert _contrast(text, band) >= 7, (size, text, band)


# ---------------------------------------------------------------- 要点シート

def test_sample_points_are_valid_and_match_the_storyboard():
    from explainer_reel_kit import storyboard as sb

    points = still.load_points(SAMPLE)
    still.check_public(points, SAMPLE.parent)
    doc = sb.load_storyboard(SAMPLE.parent / "window-condensation.storyboard.md")
    assert points["id"] == doc["reel"]["id"]
    assert still.source_path(SAMPLE.parent, points["stills"]["question"]["src"]).is_file()


@pytest.mark.parametrize("over,where", [
    ({"format": "explainer-reel-kit/points@9"}, "format"),
    ({"answer": None}, "answer"),
    ({"question": {"still": []}}, "question.still"),
    ({"question": {"still": ["1 行に\n2 行"]}}, "question.still.0"),
    ({"name": " "}, "name"),
    ({"stills": {"question": {"src": "a.html", "shapes": ["square"]}}}, "stills.question.shapes.0"),
    ({"stills": {"Bad Id": {"src": "a.html"}}}, "stills"),
    ({"nane": "書き間違い"}, "nane"),
])
def test_bad_points_say_where(tmp_path, no_browser, over, where):
    p = _setup(tmp_path, **over)
    with pytest.raises(still.StillError, match="書き方が違います") as e:
        still.run_still(p, log=_quiet)
    assert where in str(e.value)


def test_unreadable_points(tmp_path, capsys):
    assert main(["still", str(tmp_path / "none.points.yaml")]) == 2
    assert "要点シートを読めません" in capsys.readouterr().err
    p = tmp_path / "x.points.yaml"
    p.write_text("a: [", encoding="utf-8")
    assert main(["still", str(p)]) == 2


# ---------------------------------------------------------------- 区分

def test_confidential_points_are_refused(tmp_path, no_browser):
    with pytest.raises(still.StillError, match="general の題材だけ"):
        still.run_still(_setup(tmp_path, confidentiality="confidential"), log=_quiet)
    with pytest.raises(still.StillError, match="confidentiality"):    # 未記入も止める
        still.run_still(_setup(tmp_path, confidentiality=None), log=_quiet)
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize("level", [None, "confidential"])
def test_confidential_storyboard_of_the_same_subject_is_refused(tmp_path, no_browser, level):
    p = _setup(tmp_path)
    write_storyboard(tmp_path / "manual.storyboard.json", [{"id": "s01"}], reel_id="t", confidentiality=level)
    with pytest.raises(still.StillError, match="manual.storyboard.json の区分が general ではない"):
        still.run_still(p, log=_quiet)
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize("points_id,reel_id,stops", [("t", "t-sns", True), ("t-sns", "t", True), ("t", "t2", False),
                                                      ("t", "other-t", False)])
def test_confidential_storyboard_with_a_suffix_is_refused(tmp_path, points_id, reel_id, stops):
    """本編 t と SNS 版 t-sns は同じ題材。どちらかが社外秘なら、問いの絵を書き出さない。"""
    write_storyboard(tmp_path / "a.storyboard.json", [{"id": "s01"}], reel_id=reel_id, confidentiality="confidential")
    if stops:
        with pytest.raises(still.StillError, match="a.storyboard.json の区分が general ではない"):
            still.check_public(_points(id=points_id), tmp_path)
    else:
        still.check_public(_points(id=points_id), tmp_path)


def test_other_storyboards_do_not_matter_but_unreadable_ones_stop(tmp_path):
    points = _points()
    write_storyboard(tmp_path / "a.storyboard.json", [{"id": "s01"}], reel_id="t")
    write_storyboard(tmp_path / "b.storyboard.json", [{"id": "s01"}], reel_id="other", confidentiality=None)
    still.check_public(points, tmp_path)
    (tmp_path / "c.storyboard.json").write_text("{", encoding="utf-8")
    with pytest.raises(still.StillError, match="c.storyboard.json"):
        still.check_public(points, tmp_path)


# ---------------------------------------------------------------- 始める前に止まる不備

def test_source_must_be_inside_the_folder(tmp_path, no_browser):
    inside = tmp_path / "in"
    inside.mkdir()
    (tmp_path / "out.html").write_text("x", encoding="utf-8")
    with pytest.raises(still.StillError, match="フォルダの下"):
        still.run_still(_setup(inside, stills={"question": {"src": "../out.html"}}), log=_quiet)
    with pytest.raises(still.StillError, match="HTML がありません"):
        still.run_still(_setup(inside, stills={"question": {"src": "stills/none.html"}}), log=_quiet)


def test_only_and_shape_must_exist(tmp_path, no_browser):
    p = _setup(tmp_path, stills={"question": {"src": "stills/q.html", "shapes": ["wide"]}})
    with pytest.raises(still.StillError, match="--only の nothing"):
        still.run_still(p, only=["nothing"], log=_quiet)
    with pytest.raises(still.StillError, match="書き出す絵がありません"):
        still.run_still(p, shapes=["vertical"], log=_quiet)


# ---------------------------------------------------------------- 文の過不足・はみ出し（計算だけ）

def test_name_errors():
    points = _points()
    texts = still.still_texts(points, points["stills"]["question"])
    assert texts == {"name": "ためし", "label": still.DEFAULT_LABEL, "tagline": "ためしの一言",
                     "still.1": "これを", "still.2": "動かすと？"}
    names = ["name", "label", "still.1", "still.2"]
    assert still.name_errors(names, texts) == []                       # 一言は省いてよい
    assert "答えは問いの絵に出せません" in still.name_errors([*names, "answer"], texts)[0]
    assert "要点シートに無い名前" in still.name_errors([*names, "still.3"], texts)[0]
    missing = still.name_errors(["name", "still.1"], texts)
    assert len(missing) == 2 and any("still.2" in m for m in missing) and any("label" in m for m in missing)


def test_layout_errors():
    texts = {"name": "な", "label": "ら", "still.1": "と"}
    def m(name, box, shown=True):
        return {"name": name, "shown": shown, "box": box}
    fine = [m("name", [10, 10, 50, 50]), m("label", [0, 0, 100, 100]), m("still.1", [-0.5, 0, 100.9, 50])]
    assert still.layout_errors(fine, texts, 100, 100) == []
    out = still.layout_errors([m("name", None, False), m("label", [0, 0, 9, 9]), m("still.1", [-20, 5, 130, 50])], texts, 100, 100)
    assert "（name）が見えていません" in out[0] and "左 20px・右 30px" in out[1]


def test_overview_from_pictures(tmp_path):
    items = []
    for shape, (w, h, _) in still.SHAPES.items():
        path = tmp_path / f"{shape}.png"
        Image.new("RGB", (w // 4, h // 4), "#123a70").save(path)
        items.append({"id": "question", "shape": shape, "status": "ok", "path": str(path)})
    out = tmp_path / "sheet" / "all.png"
    assert still.build_overview({"stills": items}, out) == ["wide.png", "portrait.png", "vertical.png"]
    assert out.is_file()
    with pytest.raises(ValueError, match="書き出した絵がありません"):
        still.build_overview({"stills": [{"id": "q", "shape": "wide", "status": "failed"}]}, out)


# ---------------------------------------------------------------- 描く（ブラウザ）

def test_three_shapes_from_one_html(tmp_path, browser_opts):
    res = still.run_still(_setup(tmp_path), scale=1, log=_quiet, **browser_opts)
    assert (res["ok"], res["failed"]) == (3, 0), res["stills"]
    out = tmp_path / "output"
    for shape, (w, h, _) in still.SHAPES.items():
        with Image.open(out / f"t_question_{shape}.png") as im:
            assert im.size == (w, h) and im.format == "PNG"
    saved = json.loads((out / still.RESULT_NAME).read_text(encoding="utf-8"))
    assert saved["network"] == "blocked" and [r["shape"] for r in saved["stills"]] == list(still.SHAPES)


def test_scale_jpeg_and_overview_with_cli(tmp_path, browser_opts, capsys):
    p = _setup(tmp_path)
    ch = ["--channel", browser_opts["channel"]] if browser_opts["channel"] else []
    sheet = tmp_path / "check" / "all.png"
    assert main(["still", str(p), "--out", str(tmp_path / "o"), "--shape", "wide", "vertical", "--format", "jpeg",
                 "--overview", str(sheet), *ch]) == 0
    assert "問いの絵 2 枚 / 失敗 0 枚" in capsys.readouterr().out and sheet.is_file()
    with Image.open(tmp_path / "o" / "t_question_wide.jpg") as im:
        assert im.size == (3840, 2160) and im.format == "JPEG"
    assert not (tmp_path / "o" / "t_question_portrait.jpg").exists()


def test_bundled_font_loads_offline(tmp_path, browser_opts):
    _setup(tmp_path)
    src = (tmp_path / "stills" / "q.html")
    with still.br.sync_playwright() as pw:
        browser = still.br.launch(pw, **browser_opts)
        with still.br.offline_page(browser, 1920, 1080) as (page, blocked):
            page.goto(src.as_uri())
            page.add_style_tag(content=still.font_css())
            n = page.evaluate("f => document.fonts.load(`700 40px '${f}'`, '問い').then(r => r.length)", still.FONT_FAMILY)
            assert n == 1 and not blocked
        browser.close()


def test_overflow_and_hidden_text_fail_and_are_named_ng(tmp_path, browser_opts):
    p = _setup(tmp_path, question={"still": ["これを", "とても長い問いの文なので一行には入りきらない？"]})
    (tmp_path / "output").mkdir()
    (tmp_path / "output" / "t_question_wide.png").write_bytes(b"old")      # 前回の絵は残さない
    res = still.run_still(p, scale=1, log=_quiet, **browser_opts)
    assert res["failed"] == 3 and "はみ出しています（右" in res["stills"][0]["error"]
    assert not (tmp_path / "output" / "t_question_wide.png").exists()
    assert (tmp_path / "output" / "t_question_wide_NG.png").is_file()
    p = _setup(tmp_path, head="<style>.label{display:none}</style>")
    res = still.run_still(p, scale=1, shapes=["wide"], log=_quiet, **browser_opts)
    assert "（label）が見えていません" in res["stills"][0]["error"]
    p = _setup(tmp_path)                                                   # 直せば NG の絵も消える
    assert still.run_still(p, scale=1, log=_quiet, **browser_opts)["failed"] == 0
    assert not list((tmp_path / "output").glob("*_NG.png"))


def test_answer_in_html_fails(tmp_path, browser_opts):
    p = _setup(tmp_path, body=BODY + "<div data-point='answer'></div>")
    ch = ["--channel", browser_opts["channel"]] if browser_opts["channel"] else []
    assert main(["still", str(p), "--scale", "1", "--shape", "wide", *ch]) == 1
    saved = json.loads((tmp_path / "output" / still.RESULT_NAME).read_text(encoding="utf-8"))
    assert "答えは問いの絵に出せません" in saved["stills"][0]["error"]


def test_external_urls_are_blocked(tmp_path, browser_opts):
    p = _setup(tmp_path, body=BODY + "<img src='https://example.com/a.png'>")
    res = still.run_still(p, scale=1, shapes=["wide"], log=_quiet, **browser_opts)
    rec = res["stills"][0]
    assert rec["status"] == "failed" and "外の URL を読もうとした" in rec["error"] and rec["blocked"]
    assert not list((tmp_path / "output").glob("*.png"))


def test_sample_draws_in_all_shapes(tmp_path, browser_opts):
    res = still.run_still(SAMPLE, tmp_path, log=_quiet, **browser_opts)
    assert (res["ok"], res["failed"]) == (3, 0), res["stills"]
    with Image.open(tmp_path / "window-condensation_question_vertical.png") as im:
        assert im.size == (2160, 3840)


# ---------------------------------------------------------------- 絵の確認の記録（reality.py）

def test_strict_stops_before_drawing_without_a_record(tmp_path, no_browser, capsys):
    p = _setup(tmp_path)
    assert main(["still", str(p), "--strict"]) == 1
    err = capsys.readouterr().err
    assert "描いていません（--strict）" in err and "q.reality.yaml" in err
    assert not (tmp_path / "output").exists()


def test_missing_record_is_only_a_notice(tmp_path, browser_opts, capsys):
    p = _setup(tmp_path)
    ch = ["--channel", browser_opts["channel"]] if browser_opts["channel"] else []
    assert main(["still", str(p), "--scale", "1", "--shape", "wide", *ch]) == 0
    assert "注意: [絵の確認] question: 記録がありません" in capsys.readouterr().err
    saved = json.loads((tmp_path / "output" / still.RESULT_NAME).read_text(encoding="utf-8"))
    assert saved["reality"]["question"]["status"] == "missing" and len(saved["reality"]["question"]["html_sha256"]) == 64


def test_strict_draws_when_the_record_is_complete(tmp_path, browser_opts):
    from test_reality import _example
    from explainer_reel_kit import reality

    p = _setup(tmp_path)
    src, doc = tmp_path / "stills" / "q.html", _example()
    doc["after"]["html_sha256"] = reality.html_sha256(src)
    reality.record_path(src).write_text(yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8")
    res = still.run_still(p, scale=1, shapes=["wide"], strict=True, log=_quiet, **browser_opts)
    assert res["ok"] == 1 and res["reality"]["question"]["status"] == "recorded"

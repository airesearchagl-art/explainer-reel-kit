"""説明図の部品 7 種（samples/_parts）: スライドの赤枠（既定の余白）が、隣の部品・文字に重ならないこと。

スライドの赤枠は、部品（data-mark の要素）の縁から 余白（画像幅 × pad、既定 0.01）＋ 線 4.5pt の外側半分 だけ外に出る。
図は 2420px 幅で、画像枠 12.333in に縮むので、4.5pt ≒ 12.3px（図の px）。

調べること（mark ごと）:
- 隣の部品: 枠の外側の矩形が、mark の外の「箱」（背景か枠線のある要素）に重なる
- 隣の文字: 枠の外側の矩形が、mark の外の文字に重なる
- 自分の文字: mark の中の文字（帯の外に出したラベルなど）が、枠の線の上にかかる

隣と接するように作った部品（比較表の行・断面図の層）、問いにつながる線、帯を横切る目安の線は、
重なりを許し、その書き方（pad・arrow_move）が docs/design/diagram.md にあることを確かめる。
"""
from __future__ import annotations

import fnmatch
import re
from pathlib import Path

import pytest

from conftest import ROOT
from explainer_reel_kit.deck.marks import DEFAULT_PAD

PARTS = ROOT / "samples" / "_parts"
CSS = ROOT / "samples" / "_shared" / "diagram.css"
DOC = ROOT / "docs" / "design" / "diagram.md"
W, H = 2420, 1000
LINE = 4.5 * W / (12.333 * 72)            # 赤枠の線 4.5pt を図の px に

# mark ごとに許す重なり（部品の作りで、隣と接している・横切っている）。値は重なってよい「箱」のセレクタ
ALLOWED = {
    ("compare", "row_*"): {"parts": ("th", "td"), "doc": "pad: 0"},
    ("section", "layer_*"): {"parts": ("div.layer",), "doc": "pad: 0"},
    ("branch", "question"): {"parts": ("div.stem",), "doc": None},          # 問いから下へつながる線
    ("range", "target"): {"skip": True, "doc": "arrow_move"},               # 目安の線は帯を横切る
}

PROBE = """([out, inner]) => {
  const vis = el => { const cs = getComputedStyle(el); return cs.display !== 'none' && cs.visibility !== 'hidden'; };
  const boxy = el => { const cs = getComputedStyle(el);
    const bg = cs.backgroundColor !== 'rgba(0, 0, 0, 0)' && cs.backgroundColor !== 'transparent';
    const bd = ['Top','Right','Bottom','Left'].some(s => parseFloat(cs['border'+s+'Width']) > 0 && cs['border'+s+'Style'] !== 'none');
    return bg || bd; };
  const R = r => ({l: r.left, t: r.top, r: r.right, b: r.bottom});
  const grow = (r, d) => ({l: r.l - d, t: r.t - d, r: r.r + d, b: r.b + d});
  const area = (a, b) => Math.max(0, Math.min(a.r, b.r) - Math.max(a.l, b.l)) * Math.max(0, Math.min(a.b, b.b) - Math.max(a.t, b.t));
  const inside = (a, b) => a.l >= b.l && a.t >= b.t && a.r <= b.r && a.b <= b.b;
  const sel = el => el.tagName.toLowerCase() + [...el.classList].map(c => '.' + c).join('');
  const texts = root => { const out = []; const tw = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let n; (n = tw.nextNode()); ) { if (!n.textContent.trim()) continue;
      const rg = document.createRange(); rg.selectNodeContents(n);
      for (const rr of rg.getClientRects()) out.push({node: n, r: R(rr), text: n.textContent.trim().slice(0, 16)}); }
    return out; };
  const all = texts(document.body);
  const res = [];
  for (const m of document.querySelectorAll('[data-mark]')) {
    const mr = R(m.getBoundingClientRect()), o = grow(mr, out), i = grow(mr, inner);
    const parts = [], words = [], own = [];
    for (const e of document.querySelectorAll('body *')) {
      if (e === m || m.contains(e) || e.contains(m) || !vis(e) || !boxy(e)) continue;
      if (area(o, R(e.getBoundingClientRect())) > 4) parts.push(sel(e));
    }
    for (const t of all) {
      if (m.contains(t.node)) { if (area(o, t.r) > 4 && !inside(t.r, i)) own.push(t.text); }
      else if (area(o, t.r) > 4) words.push(t.text);
    }
    res.push({mark: m.dataset.mark, parts: [...new Set(parts)], words: [...new Set(words)], own: [...new Set(own)]});
  }
  const offscreen = all.filter(t => t.r.r > innerWidth + 1 || t.r.b > innerHeight + 1 || t.r.l < -1 || t.r.t < -1).map(t => t.text);
  return {marks: res, offscreen};
}"""


def _allowed(part: str, mark: str) -> dict | None:
    for (p, pat), rule in ALLOWED.items():
        if p == part and fnmatch.fnmatch(mark, pat):
            return rule
    return None


@pytest.fixture(scope="module")
def probed(browser_opts):
    from explainer_reel_kit import browser as br

    def run(pad: float) -> dict:
        out = pad * W + LINE / 2
        inner = pad * W - LINE / 2
        res = {}
        with br.sync_playwright() as pw:
            b = br.launch(pw, browser_opts["channel"])
            try:
                for html in sorted(PARTS.glob("*.html")):
                    pg = b.new_page(viewport={"width": W, "height": H})
                    pg.goto(html.resolve().as_uri())
                    pg.evaluate("() => document.fonts.ready.then(() => true)")
                    res[html.stem] = pg.evaluate(PROBE, [out, inner])
                    pg.close()
            finally:
                b.close()
        return res

    return {DEFAULT_PAD: run(DEFAULT_PAD), 0: run(0)}


def test_seven_parts_have_marks(probed):
    got = probed[DEFAULT_PAD]
    assert sorted(got) == ["analogy", "branch", "cards", "compare", "flow", "range", "section"]
    assert all(v["marks"] for v in got.values())


def test_default_pad_box_does_not_reach_neighbours(probed):
    problems = []
    for part, v in probed[DEFAULT_PAD].items():
        for m in v["marks"]:
            rule = _allowed(part, m["mark"])
            if rule and rule.get("skip"):
                continue
            ok_parts = rule["parts"] if rule else ()
            parts = [p for p in m["parts"] if not any(p == a or p.startswith(a + ".") for a in ok_parts)]
            for kind, found in (("隣の部品", parts), ("隣の文字", m["words"]), ("自分の文字", m["own"])):
                if found:
                    problems.append(f"{part}/{m['mark']}: {kind} {found}")
    assert not problems, "\n".join(problems)


def test_touching_parts_only_reach_the_border_with_pad_0(probed):
    """隣と接する部品は pad: 0 なら、隣へは線の外側半分（約 6px）しか出ず、文字にかからない。"""
    for part, v in probed[0].items():
        for m in v["marks"]:
            rule = _allowed(part, m["mark"])
            if rule and rule.get("doc") == "pad: 0":
                assert not m["words"] and not m["own"], (part, m)


def test_no_text_off_screen(probed):
    for part, v in probed[DEFAULT_PAD].items():
        assert v["offscreen"] == [], (part, v["offscreen"])


def test_css_gap_clears_the_default_box():
    css = CSS.read_text(encoding="utf-8")
    m = re.search(r"--mark-gap:\s*(\d+)px", css)
    assert m, "--mark-gap がありません"
    assert int(m.group(1)) > DEFAULT_PAD * W + LINE / 2      # 赤枠の外側（約 30px）より広い
    for rule in (".flow {", ".cards {", ".analogy {", ".row {", ".branch .paths {"):
        block = css[css.index(rule):css.index("}", css.index(rule))]
        assert "var(--mark-gap)" in block, rule


def test_diagram_md_explains_pad_for_touching_parts():
    doc = DOC.read_text(encoding="utf-8")
    assert "--mark-gap" in doc
    for rule in ALLOWED.values():
        if rule.get("doc"):
            assert rule["doc"] in doc, rule["doc"]



@pytest.mark.parametrize("html,expected", [
    ("samples/_parts/cards.html", "118px"),                                  # 番号あり
    ("samples/window-condensation/diagrams/s03_conditions.html", "118px"),
    ("samples/window-condensation/diagrams/s04_moisture.html", "70px"),    # 番号なし
])
def test_card_top_padding_only_grows_with_badge(browser_opts, html, expected):
    """番号（.badge）のあるカードだけ上の余白を 118px に広げ、番号の無いカードは 70px のまま。"""
    from explainer_reel_kit import browser as br

    with br.sync_playwright() as pw:
        b = br.launch(pw, browser_opts["channel"])
        try:
            pg = b.new_page(viewport={"width": W, "height": H})
            pg.goto((ROOT / html).resolve().as_uri())
            pg.evaluate("() => document.fonts.ready.then(() => true)")
            got = pg.evaluate("""() => [...document.querySelectorAll('.cards .card')].map(c =>
                [getComputedStyle(c).paddingTop, Math.round(c.getBoundingClientRect().height)])""")
        finally:
            b.close()
    assert got and all(g[0] == expected for g in got), got

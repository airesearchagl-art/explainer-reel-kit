"""説明図の文字の折り返し: 最後の行が 1〜2 文字だけになるのを減らす（共通の CSS の word-break: auto-phrase と text-wrap: pretty）。

- 文字 1 つずつの位置から行を数え、最後の行が 2 文字以下（句読点は数えない）の所を「ぶら下がり」と呼ぶ
- 共通の CSS をそのまま描いたときと、この 2 つを打ち消したとき（word-break: normal; text-wrap: wrap）を比べる
- ブラウザは Playwright の Chromium と、入っていれば Edge（--channel msedge。Windows の CI に入っている）
- フォントで行の幅が変わる（Linux の CI は日本語のフォントが無い）ので、数そのものではなく、減ることを確かめる
"""
from __future__ import annotations

import os
import unicodedata
import warnings
from pathlib import Path

import pytest

from conftest import ROOT

CSS = ROOT / "samples" / "_shared" / "diagram.css"
SENTENCES = ROOT / "tests" / "fixtures" / "line_wrap" / "sentences.txt"
OFF = "body { word-break: normal !important; text-wrap: wrap !important; }"
DIAGRAMS = sorted((ROOT / "samples" / "_parts").glob("*.html")) + sorted((ROOT / "samples").glob("*/diagrams/*.html")) \
    + sorted((ROOT / "examples" / "diagrams").glob("*.html"))

# 文字の入った要素ごとの行（文字 1 つずつの位置で数える）と、mark の位置と、図の大きさ
LINES_JS = r"""(sel) => {
  const blocks = sel ? [...document.querySelectorAll(sel)] : (() => {
    const s = new Set(); const tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = tw.nextNode()); ) { if (!n.textContent.trim()) continue; let e = n.parentElement;
      while (e && getComputedStyle(e).display.startsWith('inline')) e = e.parentElement; if (e) s.add(e); }
    return [...s]; })();
  const res = [];
  for (const b of blocks) {
    const cs = getComputedStyle(b);
    if (cs.display === 'none' || cs.whiteSpace === 'pre' || cs.whiteSpace === 'nowrap') continue;
    const lines = []; const w = document.createTreeWalker(b, NodeFilter.SHOW_TEXT);
    for (let n; (n = w.nextNode()); ) {
      let p = n.parentElement, own = true;
      while (p && p !== b) { if (!getComputedStyle(p).display.startsWith('inline')) { own = false; break; } p = p.parentElement; }
      if (!own) continue;
      const t = n.textContent;
      for (let i = 0; i < t.length; i++) { if (!t[i].trim()) continue;
        const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 1); const rc = r.getClientRects()[0];
        if (!rc || !rc.width) continue;
        let L = lines.find(l => Math.abs(l.top - rc.top) < rc.height * 0.5); if (!L) { L = {top: rc.top, text: ''}; lines.push(L); }
        L.text += t[i]; } }
    lines.sort((a, c) => a.top - c.top);
    if (lines.length) res.push({lines: lines.map(l => l.text), over: b.scrollWidth > b.clientWidth + 1 && cs.overflowX !== 'visible'});
  }
  const marks = {}; for (const m of document.querySelectorAll('[data-mark]')) { const r = m.getBoundingClientRect();
    marks[m.dataset.mark] = [r.x, r.y, r.width, r.height].map(Math.round); }
  const d = document.documentElement;
  return {blocks: res, marks, scroll: [d.scrollWidth, d.scrollHeight]};
}"""


def _chars(s: str) -> int:
    return sum(1 for ch in s if not unicodedata.category(ch).startswith("P"))


def _orphans(blocks) -> int:
    return sum(1 for b in blocks if len(b["lines"]) >= 2 and _chars(b["lines"][-1]) <= 2)


def _browsers(browser_opts):
    from explainer_reel_kit import browser as br

    out = [("chromium", browser_opts["channel"])]
    try:
        with br.sync_playwright() as pw:
            br.launch(pw, "msedge").close()
        out.append(("msedge", "msedge"))
    except br.BrowserError:
        pass
    return out


def _render(channel, pages, css_extra: str | None):
    from explainer_reel_kit import browser as br

    got = {}
    with br.sync_playwright() as pw:
        b = br.launch(pw, channel)
        try:
            for name, (url, sel, size) in pages.items():
                pg = b.new_page(viewport=size, locale="ja-JP")
                pg.goto(url)
                if css_extra:
                    pg.add_style_tag(content=css_extra)
                pg.evaluate("() => document.fonts.ready.then(() => true)")
                got[name] = pg.evaluate(LINES_JS, sel)
                pg.close()
        finally:
            b.close()
    return got


def _report(msg: str) -> None:
    """CI のログで数を読めるように、CI のときだけ警告として出す。"""
    if os.environ.get("GITHUB_ACTIONS"):
        warnings.warn(msg, stacklevel=2)


def test_css_has_wrap_rules():
    css = CSS.read_text(encoding="utf-8")
    body = css[css.index("\nbody {"):css.index("}", css.index("\nbody {"))]
    assert "word-break: auto-phrase" in body and "text-wrap: pretty" in body
    assert ".nobr { white-space: nowrap; }" in css
    for html in DIAGRAMS:   # word-break: auto-phrase は lang="ja" のときに働く
        assert '<html lang="ja">' in html.read_text(encoding="utf-8"), html.name


@pytest.fixture(scope="module")
def browsers(browser_opts):
    return _browsers(browser_opts)


def test_diagrams_wrap_without_new_problems(browsers):
    """部品の見本とサンプルの説明図: ぶら下がりが増えず、図の大きさ・mark の位置・はみ出しが変わらない。"""
    pages = {str(h.relative_to(ROOT)): (h.resolve().as_uri(), None, {"width": 2420, "height": 1000}) for h in DIAGRAMS}
    for name, ch in browsers:
        on, off = _render(ch, pages, None), _render(ch, pages, OFF)
        n_on = sum(_orphans(v["blocks"]) for v in on.values())
        n_off = sum(_orphans(v["blocks"]) for v in off.values())
        _report(f"{name}: 説明図 {len(pages)} 枚のぶら下がり {n_off} → {n_on}")
        assert n_on <= n_off, (name, n_off, n_on)
        for k in pages:
            assert on[k]["scroll"] == [2420, 1000], (name, k, on[k]["scroll"])
            assert not any(b["over"] for b in on[k]["blocks"]), (name, k)
            moved = {m: (off[k]["marks"][m], on[k]["marks"][m]) for m in on[k]["marks"] if on[k]["marks"][m] != off[k]["marks"][m]}
            assert not moved, (name, k, moved)


def test_dense_sentences_have_fewer_orphans(browsers):
    """注記・年表のような長めの文を、部品の文字の大きさと幅で多数並べると、ぶら下がりの割合が 1/3 以下になる。"""
    texts = [t for t in SENTENCES.read_text(encoding="utf-8").splitlines() if t and not t.startswith("#")]
    cells = "".join(f'<div class="cell {cls}" style="width:{w}px">{t}</div>'
                    for t in texts for cls in ("part-note", "s", "t sm") for w in range(360, 1201, 24))
    html = (f'<!doctype html><html lang="ja"><head><meta charset="utf-8"><link rel="stylesheet" href="{CSS.resolve().as_uri()}">'
            '<style>html,body{width:auto;height:auto;overflow:visible}</style></head><body>' + cells + "</body></html>")
    page = ROOT / "tests" / "fixtures" / "line_wrap" / ".dense.html"
    page.write_text(html, encoding="utf-8")
    try:
        pages = {"dense": (page.resolve().as_uri(), ".cell", {"width": 1400, "height": 1000})}
        for name, ch in browsers:
            on, off = _render(ch, pages, None)["dense"], _render(ch, pages, OFF)["dense"]
            multi = sum(1 for b in off["blocks"] if len(b["lines"]) >= 2)
            r_on = _orphans(on["blocks"]) / max(1, sum(1 for b in on["blocks"] if len(b["lines"]) >= 2))
            r_off = _orphans(off["blocks"]) / max(1, multi)
            _report(f"{name}: 長めの文 {len(off['blocks'])} か所（2 行以上 {multi}）のぶら下がり {r_off:.1%} → {r_on:.1%}")
            assert not any(b["over"] for b in on["blocks"]), name
            assert r_off > 0.05 and r_on <= r_off / 3, (name, r_off, r_on)
    finally:
        page.unlink(missing_ok=True)


def test_u_value_low_e_is_not_split(browsers):
    """U 値のサンプル s01: 「Low-E 膜」は .nobr で包み、「Low-E」と「膜」の間で行が分かれない。"""
    html = ROOT / "samples" / "u-value" / "diagrams" / "s01_heat_paths.html"
    assert '<span class="nobr">Low-E 膜</span>' in html.read_text(encoding="utf-8")
    pages = {"s01": (html.resolve().as_uri(), ".s.sm", {"width": 2420, "height": 1000})}
    for name, ch in browsers:
        blocks = _render(ch, pages, None)["s01"]["blocks"]
        lines = next(b["lines"] for b in blocks if "Low-E" in "".join(b["lines"]))
        assert any("Low-E膜" in line for line in lines), (name, lines)

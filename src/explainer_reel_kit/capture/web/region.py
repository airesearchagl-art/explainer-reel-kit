"""注釈位置（marks）で、部品の中の一部を指す: ``{selector: …, box: {x, y, w, h}}``。

canvas に描いた図面のように、中の一部がセレクタで指せない部品のためのもの。

- ``box`` は、部品の枠に対する 0〜1 の割合（左上が原点）。marks.json の ``box`` と同じ項目名
- 部品の中のスクロールなどで隠れている所は、撮れた画像に写っていない。見えているのが面積の 95% 未満なら失敗にする

書き方は ``docs/design/capture-web.md`` の「部品の中の一部を指す（box）」。
"""
from __future__ import annotations

import math
from typing import Any

from ... import marks as mk

KEYS = ("x", "y", "w", "h")
EDGE = 1e-4      # 割り算の丸めで、端がわずかに 1 を超えるのは許す
SNAP = 1.0       # 見えている範囲の丸めの幅（CSS px）

Box = tuple[float, float, float, float]      # 左上 x, y, 幅, 高さ


def check_region(spec: dict[str, Any]) -> list[str]:
    """``{selector, box}`` の書き方の検証。誤りの理由を返す。"""
    errors = []
    sel = spec.get("selector")
    if not isinstance(sel, str) or not sel.strip():
        errors.append("selector（セレクタの文字列）を書いてください")
    extra = [str(k) for k in spec if k not in ("selector", "box")]
    if extra:
        errors.append(f"使えない項目です: {', '.join(sorted(extra))}（selector と box だけ）")
    box = spec.get("box")
    if not isinstance(box, dict) or set(box) != set(KEYS):
        return errors + ["box は x・y・w・h の 4 項目で書いてください"]
    bad = [k for k in KEYS if isinstance(box[k], bool) or not isinstance(box[k], (int, float)) or not math.isfinite(box[k])]
    if bad:
        hint = "（計算した小数で書きます。145/420 なら 0.3452、10% なら 0.1）" if any(isinstance(box[k], str) for k in bad) else ""
        return errors + [f"box.{'・'.join(bad)} は数値にしてください{hint}"]
    x, y, w, h = (box[k] for k in KEYS)
    if max(x, y, w, h) > 1 + EDGE:
        errors.append("box は部品に対する割合（0〜1）で書いてください（px や % の値ではありません）")
    elif x < 0 or y < 0 or w <= 0 or h <= 0:
        errors.append("box の x・y は 0 以上、w・h は 0 より大きい数にしてください")
    else:
        errors += [f"box が部品の{side}からはみ出します（{a} ＋ {b} ＝ {s:.4g}。{b} は{size}で、端の位置ではありません）"
                   for side, a, b, s, size in (("右", "x", "w", x + w, "幅"), ("下", "y", "h", y + h, "高さ")) if s > 1 + EDGE]
    return errors


def describe(selector: str, box: dict[str, float]) -> str:
    return f"{selector} の中 ({', '.join(f'{k} {box[k]:.4g}' for k in KEYS)})"


def locate(element: Box, box: dict[str, float], visible: Box) -> tuple[Box | None, float]:
    """部品の枠と割合から、画面での枠を求める。戻り値は（枠, 見えている割合）。隠れている所が多ければ枠は None。

    visible は、部品のうち見えている範囲（部品の左上からの CSS px）。わずかに隠れるときは、見えている範囲に切り詰める。"""
    ex, ey, ew, eh = element
    x0, y0 = box["x"] * ew, box["y"] * eh
    x1, y1 = min(ew, x0 + box["w"] * ew), min(eh, y0 + box["h"] * eh)
    vx, vy, vw, vh = visible
    cx0, cy0 = max(x0, vx - SNAP), max(y0, vy - SNAP)
    cx1, cy1 = min(x1, vx + vw + SNAP), min(y1, vy + vh + SNAP)
    area = (x1 - x0) * (y1 - y0)
    if vw <= 0 or vh <= 0 or area <= 0:
        return None, 0.0
    seen = max(0.0, cx1 - cx0) * max(0.0, cy1 - cy0) / area
    if seen < mk.MIN_INSIDE:
        return None, seen
    return (ex + cx0, ey + cy0, cx1 - cx0, cy1 - cy0), seen


# ブラウザに、スクロールする欄などに隠れていない範囲を聞く。画面の外は隠れているうちに入れない
# （full_page の撮影では写るため。画像に入っているかは marks.to_image が確かめる）
_VISIBLE_JS = """el => new Promise(done => {
  const timer = setTimeout(() => done(null), 3000);
  new IntersectionObserver((entries, observer) => {
    observer.disconnect();
    clearTimeout(timer);
    const all = entries[0].boundingClientRect, seen = entries[0].intersectionRect;
    done([seen.x - all.x, seen.y - all.y, seen.width, seen.height]);
  }, {rootMargin: '1000000px'}).observe(el);
})"""


def measure_region(locator, bounding: dict[str, float], box: dict[str, float], timeout: int) -> tuple[dict[str, float] | None, str]:
    """部品の中の枠を測る。戻り値は（bounding_box と同じ形の枠, 失敗の理由）。"""
    visible = locator.evaluate(_VISIBLE_JS, timeout=timeout)
    if visible is None:
        return None, "見えている範囲を調べられません"
    css, seen = locate((bounding["x"], bounding["y"], bounding["width"], bounding["height"]), box, tuple(visible))
    if css is None:
        return None, f"部品の中のスクロールなどで隠れています（見えているのは {seen:.0%}。scroll_to などで見える位置に動かしてください）"
    return dict(zip(("x", "y", "width", "height"), css)), ""

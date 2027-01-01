# -*- coding: utf-8 -*-
"""画面の形（横長 16:9・縦長 9:16）と、置き場の決まり。

場面・部品・字幕は、画面の大きさや字幕の帯の位置を、ここの :func:`canvas` から取る。

- **横長（16:9）**: 1920×1080。置き場の数はこれまでと同じ（1 目盛り ＝ 1 px）
- **縦長（9:16）**: 書き出しは 1080×1920。置き場は **720×1280 の目盛り**で書き、1.5 倍にして描く。スマートフォンで
  見るので、横長と同じ「32」の文字が 48px になり、部品の文字がそのまま読める

縦長の置き場の考え方: 投稿のアプリは、動画の上の端と下の 2 割ほど、右の端の下寄りにボタンや説明を重ねる。見出しを上、
絵をまん中、字幕をその下に置き、下の端には何も置かない。必ず見せる来歴ラベルは左に寄せる。見出し・絵・字幕は幅を広く使うので、
右の端は 40 目盛り（60px）しか空けていない（重なる範囲は投稿先やアプリの版で変わるので、投稿の前に人が実際の画面で確かめる）。

いまの画面は :func:`set_canvas` で決める（描き手 Renderer が中間データの width・height から決め、描くたびに戻す）。
"""
from __future__ import annotations

from dataclasses import dataclass

LANDSCAPE_ASPECT, VERTICAL_ASPECT = "16:9", "9:16"
DEFAULT_ASPECT = LANDSCAPE_ASPECT


@dataclass(frozen=True)
class Canvas:
    """画面の形。長さはすべて置き場の目盛り（scale 倍して描く）。"""

    aspect: str
    w: int                                   # 画面の幅・高さ（目盛り）
    h: int
    scale: float                             # 目盛り → 書き出しの px
    sub_top: int                             # 字幕の帯の上端（場面はこれより上に描く）
    sub_bottom: int                          # 字幕の帯の下端
    sub_size: int                            # 字幕の文字の大きさ
    sub_maxw: int                            # 字幕 1 行の最大幅
    sub_y1: int                              # 1 行のときの文字の上端
    sub_y2: tuple[int, int]                  # 2 行のとき
    head_box: tuple[int, int, int, int]      # 見出し
    head_sizes: tuple[int, ...]              # 見出しの大きさ（入る中でいちばん大きいもの）
    head_lines: int                          # 見出しの行の数の上限（1 なら、まず 1 行に縮める）
    image_box: tuple[int, int, int, int]     # 画像の枠
    label_right: int                         # 来歴ラベルの右端（縦長は左寄せで、左端は画像の枠の左）
    content_x: int                           # 部品を上から積むときの置き場
    content_w: int
    content_top: int
    content_bottom: int

    @property
    def tall(self) -> bool:
        """縦に長い画面か（部品を横に並べず、縦に積む）。"""
        return self.h > self.w

    @property
    def px(self) -> tuple[int, int]:
        """書き出しの大きさ（px）。"""
        return self.to_px(self.w), self.to_px(self.h)

    def to_px(self, v: float) -> int:
        return int(round(v * self.scale))


# 横長: 見出し x 72・縦の中心 104、画像の枠 (72, 180, 1776, 720)、来歴ラベルの上端 908、字幕の帯 940 から下
LANDSCAPE = Canvas(
    aspect=LANDSCAPE_ASPECT, w=1920, h=1080, scale=1,
    sub_top=940, sub_bottom=1080, sub_size=42, sub_maxw=1720, sub_y1=988, sub_y2=(960, 1018),
    head_box=(72, 60, 1776, 88), head_sizes=(56, 52, 48, 44, 40, 36), head_lines=1,
    image_box=(72, 180, 1776, 720), label_right=1848,
    content_x=96, content_w=1728, content_top=196, content_bottom=900)

# 縦長: 見出し（上から 9%）→ 絵 → 来歴ラベル → 字幕の帯（72〜82%）→ 下は空ける
VERTICAL = Canvas(
    aspect=VERTICAL_ASPECT, w=720, h=1280, scale=1.5,
    sub_top=924, sub_bottom=1044, sub_size=36, sub_maxw=560, sub_y1=964, sub_y2=(940, 988),
    head_box=(40, 116, 640, 164), head_sizes=(66, 60, 54, 48, 42, 36), head_lines=2,
    image_box=(40, 304, 640, 580), label_right=680,
    content_x=40, content_w=640, content_top=304, content_bottom=884)

CANVASES = {c.aspect: c for c in (LANDSCAPE, VERTICAL)}
_current = LANDSCAPE


def canvas() -> Canvas:
    """いまの画面の形。"""
    return _current


def set_canvas(c: "Canvas | str | None") -> Canvas:
    """画面の形を決める（Canvas か "16:9" / "9:16"。None なら横長に戻す）。戻り値は決めた形。"""
    global _current
    _current = canvas_for(c) if c is None or isinstance(c, str) else c
    return _current


def canvas_for(aspect: str | None) -> Canvas:
    """台本の reel.aspect → 画面の形（省略は横長）。"""
    try:
        return CANVASES[aspect or DEFAULT_ASPECT]
    except KeyError:
        raise ValueError(f"画面の形は {' / '.join(CANVASES)} のどれかです: {aspect}") from None


def canvas_of_size(width: int, height: int) -> Canvas:
    """中間データの width・height（px）→ 画面の形。"""
    for c in CANVASES.values():
        if c.px == (width, height):
            return c
    sizes = " / ".join("%d×%d" % c.px for c in CANVASES.values())
    raise ValueError(f"画面の大きさは {sizes} のどれかです: {width}×{height}")


__all__ = ["CANVASES", "Canvas", "DEFAULT_ASPECT", "LANDSCAPE", "VERTICAL", "canvas", "canvas_for", "canvas_of_size",
           "set_canvas"]

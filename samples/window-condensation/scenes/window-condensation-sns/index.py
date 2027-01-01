# -*- coding: utf-8 -*-
"""窓の結露（SNS 版・縦長）の場面コード。

座標は 720×1280 の目盛り（縦長の画面。書き出しでは 1.5 倍の 1080×1920 になる）。
絵はすべて図形で描いた模式図で、写真や実物の寸法ではない。秒は書かず、T（文の時刻）で動かす。
"""
import math

from explainer_reel_kit.interactive.engine import AMBER, BLUE, TEAL, TEXT, TEXT2, canvas, lin, ramp
from explainer_reel_kit.interactive.scenes import draw_heading, draw_label

OUT_AIR, ROOM_AIR = "#0f2b4d", "#4a3526"     # 外（冷たい）・部屋（暖かい）
GLASS, FRAME, WATER = "#9fd3e8", "#e8edf2", "#7cc7f2"
LABEL = "説明用再構成図"


def _rand(i, k):
    """0〜1 の決まった散らばり（毎回同じ絵になる）。"""
    v = math.sin(i * 127.1 + k * 311.7) * 43758.5453
    return v - math.floor(v)


def _drop(f, x, y, d, a=1.0):
    """水滴: 本体と、左上の光。"""
    f.circ(x, y, d, fill=WATER, a=a)
    if d >= 10:
        f.circ(x - d * 0.18, y - d * 0.2, d * 0.28, fill="#ffffff", a=a * 0.85)


def _window(f, t, start, box, grow=1.0):
    """正面から見た窓。水滴が下のほうから付き、大きな粒は流れる。"""
    x, y, w, h = box
    f.rr(x, y, w, h, r=18, fill=FRAME)
    pw, gap = (w - 60) / 2, 20
    for k in range(2):
        f.rr(x + 20 + k * (pw + gap), y + 20, pw, h - 40, r=6, fill="#1d466f")
        f.rr(x + 20 + k * (pw + gap), y + 20, pw, (h - 40) * 0.45, r=6, fill="#16375a")
    for i in range(110):
        px = x + 34 + _rand(i, 1) * (w - 68)
        if abs(px - (x + w / 2)) < 22:       # まん中の枠には付けない
            continue
        depth = _rand(i, 2) ** 0.6           # 下のほうに多い
        py = y + 40 + depth * (h - 86)
        p = ramp(t, start + _rand(i, 3) * 1.6 * (1.2 - depth), 0.7) * grow
        d = (8 + 22 * _rand(i, 4) ** 2) * p
        if i % 14 == 0:                      # 流れる粒
            run = lin(t, start + 1.2 + _rand(i, 5) * 1.5, 2.2) * (y + h - 40 - py)
            f.rr(px - 2, py, 4, max(1, run), r=2, fill=WATER, a=0.45 * p)
            py += run
        if d >= 2:
            _drop(f, px, py, d, 0.92)


def _section(f, t, T, touch):
    """横から見た窓: 左が外、右が部屋。見えない水（点）が部屋をただよい、touch から窓に寄って水滴になる。"""
    x, y, w, h = canvas().image_box
    gx = x + w * 0.36                        # ガラスの位置
    f.rr(x, y, gx - x + 10, h, r=18, fill=OUT_AIR)
    f.rr(gx + 6, y, x + w - gx - 6, h, r=18, fill=ROOM_AIR)
    f.rr(gx - 4, y, 20, h, r=0, fill=GLASS)
    f.text("外", x + 30, y + 26, size=44, w="B", color=BLUE)
    f.text("冷たい", x + 30, y + 84, size=30, color=TEXT2)
    f.text("部屋", x + w - 30, y + 26, size=44, w="B", color=AMBER, anchor="r")
    f.text("暖かい", x + w - 30, y + 84, size=30, color=TEXT2, anchor="r")
    left, right = gx + 44, x + w - 34
    for i in range(46):
        a = ramp(t, T["dots"] + _rand(i, 6) * 0.9, 0.5)
        hx = left + _rand(i, 7) * (right - left) + 9 * math.sin(t * 1.1 + i)
        hy = y + 150 + _rand(i, 8) * (h - 200) + 9 * math.cos(t * 0.9 + i * 2)
        if touch is None or i % 3 == 0:
            f.circ(hx, hy, 13, outline="#ffd9a0", ow=3, a=a)
            continue
        go = lin(t, touch + _rand(i, 9) * 2.6, 1.3)
        k = go * go * (3 - 2 * go)
        f.circ(hx + (gx + 24 - hx) * k, hy, 13, outline="#ffd9a0", ow=3, a=a * (1 - ramp(go, 0.85, 0.15)))
        d = 34 * ramp(t, touch + _rand(i, 9) * 2.6 + 1.2, 0.5) * (0.6 + 0.4 * _rand(i, 10))
        if d >= 2:
            _drop(f, gx + 16 + d * 0.42, hy, d)


def intro(f, t, T):
    x, y, w, h = canvas().image_box
    sc = T.by_id["intro"]
    f.text("この水滴、", x, 120, size=84, w="B")
    f.text("どこから来た？", x, 226, size=84, w="B", color=AMBER, a=ramp(t, sc["start"] + 0.25, 0.3))
    _window(f, t, sc["start"] - 0.8, (x, 350, w, y + h - 350))
    draw_label(f, LABEL)


def s01(f, t, T):
    sc = T.by_id["s01"]
    draw_heading(f, "空気の中に、見えない水がある", ramp(t, sc["start"], 0.3))
    _section(f, t, {"dots": T.S("s01-2")}, None)
    x, y, w, h = canvas().image_box
    a = ramp(t, sc["start"] + 0.3, 0.3) * (1 - ramp(t, T.S("s01-2"), 0.3))
    if a > 0:                                # 「外から入った」を打ち消す
        f.arrow(x + 340, y + 300, 0, length=280, height=84, color=BLUE, a=a)
        f.path([(x + 150, y + 255), (x + 240, y + 345)], color="#ff6b57", width=12, a=a)
        f.path([(x + 240, y + 255), (x + 150, y + 345)], color="#ff6b57", width=12, a=a)
    draw_label(f, LABEL)


def s02(f, t, T):
    sc = T.by_id["s02"]
    draw_heading(f, "冷たい窓で、水にもどる", ramp(t, sc["start"], 0.3))
    _section(f, t, {"dots": sc["start"] - 2}, T.at("s02-1", "冷たい"))
    draw_label(f, LABEL)


def outro(f, t, T):
    x, y, w, h = canvas().image_box
    sc = T.by_id["outro"]
    a = ramp(t, sc["start"], 0.3)
    f.text("答えは、", x, 120, size=54, w="B", color=TEXT2, a=a)
    f.text("部屋の空気の中。", x, 196, size=78, w="B", color=AMBER, a=a)
    _window(f, t, sc["start"] - 6, (x, 320, w, 330))
    b = ramp(t, T.S("outro-2"), 0.35)
    f.rr(x, 690, w, 150, r=18, fill="#10233a", outline=TEAL, ow=3, a=b)
    f.text("しくみと選び方は、本編で", x + w / 2, 716, size=42, w="B", color=TEXT, a=b, anchor="c")
    f.text("朝の窓は、換気の合図", x + w / 2, 780, size=32, color=TEXT2, a=b, anchor="c")
    draw_label(f, LABEL)


SCENES = {"intro": intro, "s01": s01, "s02": s02, "outro": outro}

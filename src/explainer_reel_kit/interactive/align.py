# -*- coding: utf-8 -*-
"""文の切れ目を、声の無音の中から選ぶ（読点の間と取り違えない）。

音声合成エンジンの「間」の長さは、文の終わりと読点とで決まっていない。読点の間 0.16 秒・文の切れ目 0.12 秒のように、
逆になることもある。だから無音の長さだけでは選ばず、**読点と文末で区切った断片の並び**を、**無音で区切られた声の並び**に
全体としていちばんよく合うように当てる（動的計画法）。手がかりは次の 4 つ。

1. 断片の長さ（拍の目安 :func:`.moras.mora_weight`）と、声の長さが合うか（話す速さが、ほかの断片とそろうか）
2. 読点の所には、ふつう短い間がある（無いこともある）
3. 文末には、まず間がある（無いことは、めったに無い）
4. 読点でも文末でもない所の無音は、短い（促音や「か・た・ぱ」行の前の、口を閉じる間）

:func:`align` が切れ目を選び、:func:`check_sentences` が、できた動画の声と文の時刻が合っているかを確かめる。

英字の語（「SketchUp」「BIM」など）は、語として読んだか 1 字ずつ読んだかで長さが 2 倍以上違う。両方を試し、声に合うほうを使う。

選んだ結果には「確かさ」（:attr:`Alignment.margin`。次によい別の切り方との点の差）を付ける。小さければ、どちらとも取れる。
"""
from __future__ import annotations

import math
import re
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from statistics import median
from typing import Any, Mapping, Sequence

from .moras import latin_words, mora_weight, spelled_by_default

__all__ = ["Alignment", "MIN_SILENCE_SEC", "align", "check_sentences", "length_spread", "phrases_of", "speech_seconds"]

MIN_SILENCE_SEC = 0.04     # これより短い無音は数えない（声の一部とみなす）
NEAR_SEC = 0.1             # 切れ目の違いがこれ以下なら、同じ切り方とみなす

RATE_SPREAD = 0.10         # 話す速さの、断片ごとのばらつき（割合）
MORA_SPREAD = 0.8          # 拍の目安のはずれ（√拍 あたり。漢字の読みの長さが分からない分）
NO_COMMA_GAP = 1.0         # 読点に間が無い
NO_SENTENCE_GAP = 6.0      # 文末に間が無い
EXTRA_FREE_SEC = 0.06      # 語の中の無音として、ふつうにある長さ
EXTRA_PER_SEC = 20.0       # それを超えた分の、1 秒あたりの点
EXTRA_MAX = 6.0
FAR = 5.0                  # 声の長さが目安の 5 倍・1/5 を超える当て方は調べない
BEAM = 30.0                # いちばんよい途中の点よりこれ以上悪い当て方は調べない（長い段落でも速く済ませる）
SHORT_END_SEC = 0.2        # 文の切れ目の間が、これより短い
LONG_COMMA_SEC = 0.25      # 読点の間が、これより長い
SHORT_END = 1.0            # そのときの点（比の対数 1 あたり）
LONG_COMMA = 1.0
RESPELL = 1.0              # 英字の語の読み方を、ふつうと違うほうへ変えるのに要る点の差

# 確かめ（check_sentences）
SHIFT_SEC = 0.2            # 文の始まりが、声から測った切れ目とこれより離れていれば、ずれ
CLOSE_MARGIN = 0.5         # 切れ目の確かさがこれより小さければ、どちらとも取れる
ODD_LENGTH = 0.35          # 話す速さが、動画の真ん中の値とこれより違い（対数。1.42 倍か 0.70 倍）、
ODD_SPREAD = 2.5           # ふつうのばらつきのこの倍も外れていれば、長さが合わない
MIN_COMPARE = 3            # 速さを比べるのに要る文の数

_PIECE = re.compile(r"[^、，,]*[、，,]?")


def phrases_of(sentence: str) -> list[str]:
    """読点で区切った断片（読点は前の断片に付ける。数字の中の「,」では区切らない）。"""
    parts: list[str] = []
    for m in _PIECE.finditer(re.sub(r"(?<=\d),(?=\d)", "", sentence)):
        p = m.group(0)
        if not p:
            continue
        if parts and not any(c.isalnum() for c in p):   # 記号だけの断片は前に付ける
            parts[-1] += p
        else:
            parts.append(p)
    return parts or [sentence]


def length_spread(weight: float) -> float:
    """声の長さ ÷ 目安の、ふつうのばらつき（対数の標準偏差）。短い文ほど大きい。"""
    return math.sqrt(RATE_SPREAD ** 2 + MORA_SPREAD ** 2 / weight)


def inner_runs(a: float, b: float, runs: Sequence[tuple[float, float]]) -> tuple[float, float, list[tuple[float, float]]]:
    """区間 [a, b] の声の始まり・終わりと、その間の無音。区間の頭と終わりの無音は除く（声が無ければ始まり ≧ 終わり）。"""
    clipped = sorted((max(s, a), min(e, b)) for s, e in runs if e > a and s < b)
    start = next((e for s, e in clipped if s <= a + 1e-6), a)
    end = next((s for s, e in clipped if e >= b - 1e-6), b)
    return start, end, [(s, e) for s, e in clipped if s > start and e < end and e - s >= MIN_SILENCE_SEC - 1e-6]


def speech_seconds(a: float, b: float, runs: Sequence[tuple[float, float]]) -> float:
    """区間 [a, b] の、声の秒（無音を除く）。"""
    start, end, gaps = inner_runs(a, b, runs)
    return max(end - start - sum(e - s for s, e in gaps), 0.0)


@dataclass(frozen=True)
class Alignment:
    """文の切れ目（文の数 − 1 個）。

    gaps: 切れ目の無音（始まり, 終わり）。無音が見つからなければ None（その切れ目は times の目安だけ）。
    times: 切れ目の目安の秒（無音の真ん中。見つからなければ、拍の目安で按分した所）。
    margin: 切れ目ごとの確かさ（その切れ目を別の所に置いた、いちばんよい切り方との点の差）。
    """

    gaps: list[tuple[float, float] | None]
    times: list[float]
    margin: list[float]
    cost: float = 0.0             # 合わなさの点（小さいほどよい）


def align(a: float, b: float, sentences: Sequence[str], runs: Sequence[tuple[float, float]]) -> Alignment:
    """区間 [a, b] の声を、文の並びに当てる。runs は無音の区間（a・b と同じ秒）。"""
    words = latin_words("".join(sentences))
    readings = {w: spelled_by_default(w) for w in words}
    best = _align(a, b, sentences, runs, readings)
    if not words or len(sentences) < 2 or all(g is None for g in best.gaps):
        return best
    # 英字の語の読み方: 全部をそろえた 2 通りと、そこから 1 語ずつ変えたもの
    tried = [best]
    for spelled in (True, False):
        flat = dict.fromkeys(words, spelled)
        if flat != readings:
            tried.append(_align(a, b, sentences, runs, flat))
            if tried[-1].cost < best.cost - RESPELL:
                best, readings = tried[-1], flat
    for w in words if len(words) > 1 else []:
        other = {**readings, w: not readings[w]}
        tried.append(_align(a, b, sentences, runs, other))
        if tried[-1].cost < best.cost - RESPELL:
            best, readings = tried[-1], other
    # 読み方しだいで切れ目が動くなら、その分だけ確かさを下げる
    margin = [min([m] + [t.cost - best.cost for t in tried if abs(t.times[k] - best.times[k]) > NEAR_SEC])
              for k, m in enumerate(best.margin)]
    return Alignment(best.gaps, best.times, [round(x, 3) for x in margin], best.cost)


def _align(a: float, b: float, sentences: Sequence[str], runs: Sequence[tuple[float, float]],
           readings: dict[str, bool]) -> Alignment:
    ends: list[int] = []          # 文末の断片の番号（最後の文は除く）
    weights: list[float] = []
    for s in sentences:
        weights += [mora_weight(p, readings) for p in phrases_of(s)]
        ends.append(len(weights) - 1)
    ends.pop()
    start, end, gaps = inner_runs(a, b, runs)
    acc = [0.0]
    for w in weights:
        acc.append(acc[-1] + w)
    m, k = len(weights), len(gaps)
    if not ends:
        return Alignment([], [], [])
    if end <= start or not k:
        lo, hi = (start, end) if end > start else (a, b)
        return Alignment([None] * len(ends), [lo + (hi - lo) * acc[i + 1] / acc[-1] for i in ends], [0.0] * len(ends))
    is_end = set(ends)
    voiced = [0.0]                # voiced[j] = 無音 j-1 の前までの声の秒（voiced[0] は 0、最後は全体）
    for j in range(k + 1):
        x = gaps[j - 1][1] if j else start
        voiced.append(voiced[-1] + (gaps[j][0] if j < k else end) - x)
    rate = max(voiced[-1], 0.01) / acc[-1]                              # 1 拍あたりの秒
    spread: dict[tuple[int, int], float] = {}                           # length_spread の控え（同じ組を何度も使う）
    # 使わなかった区切り・無音の点（累積）と、区切りを無音に当てたときの点
    skip_mark = [0.0]
    for i in range(m - 1):
        skip_mark.append(skip_mark[-1] + (NO_SENTENCE_GAP if i in is_end else NO_COMMA_GAP))
    skip_gap = [0.0]
    end_gap, comma_gap = [], []
    for s, e in gaps:
        skip_gap.append(skip_gap[-1] + min(EXTRA_MAX, max(0.0, e - s - EXTRA_FREE_SEC) * EXTRA_PER_SEC))
        end_gap.append(SHORT_END * max(0.0, math.log(SHORT_END_SEC / (e - s))))
        comma_gap.append(LONG_COMMA * max(0.0, math.log((e - s) / LONG_COMMA_SEC)))

    # 点 (i, j) = 断片 i の前の区切りを、無音 j-1 に当てた所。(0, 0) が始まり、(m, k+1) が終わり。
    # 辺 (i0, j0) → (i1, j1) の点 = 断片 i0..i1-1 を、その間の声に当てる点（小さいほどよい）
    inf, goal = float("inf"), (m, k + 1)

    def search(limit: float) -> tuple[list[dict[int, float]], list[dict[int, list[tuple[float, int, int]]]]]:
        fwd: list[dict[int, float]] = [{} for _ in range(m + 1)]
        into: list[dict[int, list[tuple[float, int, int]]]] = [{} for _ in range(m + 1)]   # 辺（点, i0, j0）
        fwd[0][0] = 0.0
        for i0 in range(m):
            top = min(fwd[i0].values(), default=inf) + limit
            for j0, c0 in fwd[i0].items():
                if c0 > top:
                    continue
                for i1 in range(i0 + 1, m + 1):
                    marks = skip_mark[i1 - 1] - skip_mark[i0]
                    if marks > limit:
                        break
                    w = acc[i1] - acc[i0]
                    sd = spread.setdefault((i0, i1), length_spread(w))
                    if i1 == m:
                        js = (k + 1,)
                    else:
                        js = range(max(j0 + 1, bisect_left(voiced, voiced[j0] + w * rate / FAR)),
                                   min(k + 1, bisect_right(voiced, voiced[j0] + w * rate * FAR)))
                    for j1 in js:
                        r = math.log(max(voiced[j1] - voiced[j0], 0.01) / (w * rate)) / sd
                        c = r * r / 2 + marks + skip_gap[j1 - 1] - skip_gap[j0]
                        if i1 < m:
                            c += end_gap[j1 - 1] if i1 - 1 in is_end else comma_gap[j1 - 1]
                        into[i1].setdefault(j1, []).append((c, i0, j0))
                        if c0 + c < fwd[i1].get(j1, inf):
                            fwd[i1][j1] = c0 + c
        return fwd, into

    fwd, into = search(BEAM)
    if goal[1] not in fwd[m]:     # 無音がとても少ない（多くの区切りに間が無い）: 絞らずに調べる
        fwd, into = search(inf)
    total = fwd[m][k + 1]
    bwd: list[dict[int, float]] = [{} for _ in range(m + 1)]
    bwd[m][k + 1] = 0.0
    for i1 in range(m, 0, -1):
        for j1, rest in bwd[i1].items():
            for c, i0, j0 in into[i1].get(j1, ()):
                if c + rest < bwd[i0].get(j0, inf):
                    bwd[i0][j0] = c + rest
    path = [goal]
    while path[-1] != (0, 0):
        i1, j1 = path[-1]
        path.append(min((fwd[i0][j0] + c, i0, j0) for c, i0, j0 in into[i1][j1])[1:])
    path.reverse()
    chosen = {i: j - 1 for i, j in path[1:-1]}

    out_gaps: list[tuple[float, float] | None] = []
    times: list[float] = []
    margin: list[float] = []
    for e in ends:
        i = e + 1
        g = gaps[chosen[i]] if i in chosen else None
        if g is not None:
            t = (g[0] + g[1]) / 2
        else:                                                          # 文末に間が無い: 前後の区切りの間を按分する
            (i0, j0), (i1, j1) = next((p, q) for p, q in zip(path, path[1:]) if p[0] < i < q[0])
            x = gaps[j0 - 1][1] if j0 else start
            y = gaps[j1 - 1][0] if j1 <= k else end
            t = x + (y - x) * (acc[i] - acc[i0]) / (acc[i1] - acc[i0])
        out_gaps.append(g)
        times.append(t)
        # この切れ目を、離れた別の無音に置く切り方
        other = [fwd[i][j] + c for j, c in bwd[i].items() if abs((gaps[j - 1][0] + gaps[j - 1][1]) / 2 - t) > NEAR_SEC]
        margin.append(min(other, default=inf) - total)
    return Alignment(out_gaps, times, margin, total)


def check_sentences(groups: Sequence[Sequence[Mapping[str, Any]]], runs: Sequence[tuple[float, float]],
                    lead: float = 0.1) -> list[dict[str, Any]]:
    """文の時刻が声と合っているかを、声の無音と原稿から確かめる。戻り値は、確かめてほしい文の並び（空なら合格）。

    groups: 段落ごとの文（中間データの sentences の id・spoken・start_sec・end_sec）。runs: できた動画の声の無音（秒）。
    - ``shift``: 声から測り直した切れ目と、文の始まりが離れている（shift_sec が正なら、絵と字幕が声より早い）
    - ``no_gap``: 文の切れ目に、声の無音が見つからない（時刻は目安）
    - ``unclear``: 別の切り方とほとんど差が無い（読点の間と取り違えているかもしれない）
    - ``length``: 文の長さに比べて、声が長すぎる・短すぎる（ratio は、動画の真ん中の値に対する 1 拍の長さ）。
      文が 2 つ以上ある段落だけを見る
    """
    found: list[dict[str, Any]] = []
    for group in groups:
        if len(group) < 2:
            continue
        al = align(group[0]["start_sec"], group[-1]["end_sec"], [e["spoken"] for e in group], runs)
        for e, gap, t, margin in zip(group[1:], al.gaps, al.times, al.margin):
            want = max(gap[0], gap[1] - lead) if gap is not None else t
            shift = want - e["start_sec"]
            row = {"id": e["id"], "start_sec": e["start_sec"], "measured_sec": round(want, 3)}
            if abs(shift) > SHIFT_SEC:
                found.append({**row, "kind": "shift", "shift_sec": round(shift, 2)})
            elif gap is None:
                found.append({**row, "kind": "no_gap"})
            elif margin < CLOSE_MARGIN:
                found.append({**row, "kind": "unclear"})
    # 1 拍の長さ。英字の語は、いちばん短い読み方と長い読み方の両方で見て、どちらでも外れる文だけを挙げる
    rates = []
    for group in groups:
        for e in group:
            words = latin_words(e["spoken"])
            sec = speech_seconds(e["start_sec"], e["end_sec"], runs)
            low, high = (mora_weight(e["spoken"], dict.fromkeys(words, x)) for x in (False, True))
            rates.append((e, sec / high, sec / low, mora_weight(e["spoken"]), bool(words), len(group) > 1))
    plain = [r[1] for r in rates if not r[4]]
    if len(plain) < MIN_COMPARE:  # 英字の語の無い文が足りない: 全部の文の、2 通りの真ん中
        plain = [(r[1] + r[2]) / 2 for r in rates]
    if len(rates) >= MIN_COMPARE and median(plain) > 0:
        mid = median(plain)
        for e, least, most, weight, _, several in rates:
            if not several:       # 段落に 1 文だけなら、時刻は切れ目の選び方によらず正確に決まっている
                continue
            ratio = least / mid if least > mid else most / mid if most < mid else 1.0
            off = abs(math.log(max(ratio, 1e-3)))
            if off > ODD_LENGTH and off > ODD_SPREAD * length_spread(weight):
                found.append({"id": e["id"], "start_sec": e["start_sec"], "kind": "length", "ratio": round(ratio, 2)})
    return sorted(found, key=lambda x: x["start_sec"])

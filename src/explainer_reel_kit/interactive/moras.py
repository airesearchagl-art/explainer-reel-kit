# -*- coding: utf-8 -*-
"""文章 → 読む長さの目安（拍の数）。文の切れ目を声に当てるとき（:mod:`.align`）に使う。

読みそのものは調べない。かなはほぼ正確、漢字は平均、数は位の読み方で数える。

英字の語は、読み方が 2 通りある。「SketchUp」は、合成エンジンや辞書によって「スケッチアップ」（7 拍）にも、
1 字ずつの「エスケーイー…」（17 拍）にもなる。「CAD」「BIM」のような大文字の語も同じ。どちらで読んだかは文章からは
分からないので、ここでは両方の目安を出せるようにし、声に合うほうを :mod:`.align` が選ぶ。
"""
from __future__ import annotations

import re
import unicodedata

__all__ = ["latin_words", "mora_weight", "spelled_by_default"]

KANJI_MORAS = 1.7          # 漢字 1 字
SPELLED_MORAS = 2.1        # 英字 1 字を、字の名前で読む（A＝エー、F＝エフ、W＝ダブリュー）
WORD_MORAS = 0.8           # 英字の語を、語として読む（SketchUp＝スケッチアップ）。1 字あたり

_KANJI = re.compile(r"[一-鿿々〆ヶ]")
_KANA = re.compile(r"[ぁ-ゖァ-ヺー]")
_SMALL = frozenset("ぁぃぅぇぉゃゅょゎァィゥェォャュョヮ")   # 前の字と合わせて 1 拍
_LATIN = re.compile(r"[A-Za-z]+")
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
#: 数のすぐ後の単位（ミリメートル、キログラム、パーセントなど）
_UNITS = {"mm": 6, "cm": 7, "km": 6, "m": 4, "kg": 5, "g": 3, "kW": 5, "W": 3, "V": 3, "%": 5, "℃": 1, "㎡": 8, "㎥": 8}
_UNIT = re.compile(r"(?<=\d)(mm|cm|km|kg|kW|m|g|W|V|%|℃|㎡|㎥)(?![A-Za-z])")
_DIGIT = {"2": 1, "5": 1}  # に・ご。ほかの数字は 2 拍


def _normal(text: str) -> str:
    """全角の英数字・記号を半角にそろえる（㎡・㎥・℃ はそのまま）。"""
    return "".join(c if c in "㎡㎥℃" else unicodedata.normalize("NFKC", c) for c in text)


def _number_moras(number: str) -> float:
    """数を位で読んだ拍の数（1,200＝せんにひゃく、1.6＝いってんろく）。"""
    whole, _, tail = number.replace(",", "").partition(".")
    whole = whole.lstrip("0")
    total = 0.0 if whole else 2.0                              # れい
    for k, c in enumerate(whole):
        place = len(whole) - 1 - k
        if c != "0":
            total += 0 if c == "1" and place % 4 else _DIGIT.get(c, 2)   # 十・百・千の前の「一」は読まない
            total += 2 if place % 4 else 0                     # 十・百・千
        if place and place % 4 == 0:
            total += 2                                         # 万・億
    return total + (2 + 2 * len(tail) if tail else 0)


def latin_words(text: str) -> list[str]:
    """読み方が 2 通りある英字の語（3 字以上。単位は除く）。出てくる順、重なりなし。"""
    plain = _UNIT.sub("", _normal(text))
    return list(dict.fromkeys(w for w in _LATIN.findall(plain) if len(w) > 2))


def spelled_by_default(word: str) -> bool:
    """声から決められないときの読み方。大文字だけの語は 1 字ずつ、小文字を含む語は語として読むとみなす。"""
    return word.isupper()


def mora_weight(text: str, readings: dict[str, bool] | None = None) -> float:
    """読む長さの目安。readings: {英字の語: 1 字ずつ読むか}（無い語は :func:`spelled_by_default`）。"""
    total = 0.0

    def unit(m: re.Match) -> str:
        nonlocal total
        total += _UNITS[m.group(1)]
        return ""

    def latin(m: re.Match) -> str:
        nonlocal total
        w = m.group(0)
        spelled = len(w) < 3 and w.isupper() or (readings or {}).get(w, spelled_by_default(w))
        total += len(w) * (SPELLED_MORAS if spelled else WORD_MORAS)
        return ""

    def number(m: re.Match) -> str:
        nonlocal total
        total += _number_moras(m.group(0))
        return ""

    rest = _NUMBER.sub(number, _LATIN.sub(latin, _UNIT.sub(unit, _normal(text))))
    for c in rest:
        if c in _SMALL:
            continue
        if _KANA.match(c):
            total += 1.0
        elif _KANJI.match(c):
            total += KANJI_MORAS
        elif c.isalnum():
            total += 2.0
    return max(total, 0.5)

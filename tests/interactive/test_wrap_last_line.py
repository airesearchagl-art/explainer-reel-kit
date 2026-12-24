"""コード描画の文字の行落ち（KA-13）: 最後の行が 2 文字以下（句読点は数えない）なら、前の行の切れ目を前にずらす。"""
from __future__ import annotations

import pytest

from explainer_reel_kit.interactive import engine
from explainer_reel_kit.interactive.engine import balance_last_line, tw, visible_len, wrap_text
from explainer_reel_kit.interactive.subtitles import SUB_MAXW, SUB_SIZE, SUB_WEIGHT, wrap_subtitle_info

TEXT = "ダミーの文を長く書いて、折り返しを確かめるための文章です。"


def _raw(text, weight, size, maxw, monkeypatch):
    """直す前の折り方（balance_last_line を通さない）。"""
    monkeypatch.setattr(engine, "balance_last_line", lambda lines, *a: lines)
    try:
        return engine.wrap_text(text, weight, size, maxw)
    finally:
        monkeypatch.undo()


@pytest.mark.parametrize("cut", [1, 2, 3])
def test_short_last_line_gets_longer_without_more_lines(cut, monkeypatch):
    """幅を、最後の 1〜3 文字だけが次の行に落ちるように決める。"""
    maxw = tw(TEXT[:-cut], "R", 40) + 0.1
    before = _raw(TEXT, "R", 40, maxw, monkeypatch)
    assert visible_len(before[-1]) <= 2 and len(before) == 2   # 直す前は行落ち（「す。」など）
    after = wrap_text(TEXT, "R", 40, maxw)
    assert len(after) == len(before)                             # 行の数は変えない
    assert visible_len(after[-1]) >= 3 and "".join(after) == TEXT
    assert all(tw(line, "R", 40) <= maxw for line in after)


def test_lines_with_long_last_line_do_not_change(monkeypatch):
    for maxw in (300, 420, 600, 900):
        before = _raw(TEXT, "R", 40, maxw, monkeypatch)
        if len(before) >= 2 and visible_len(before[-1]) <= 2:
            continue
        assert wrap_text(TEXT, "R", 40, maxw) == before


def test_balance_keeps_lines_when_it_would_need_another_line():
    lines = ["ダミー", "す。"]
    # 「ー」は行頭に置けない・前の行が短くなりすぎる: そのまま
    assert balance_last_line(lines, "R", 40, 10_000) == lines
    wide = ["ダミーの文章で", "す。"]
    assert balance_last_line(wide, "R", 40, tw("す。", "R", 40) + 1) == wide   # 最後の行が幅に入らないなら、今のまま


def test_punctuation_is_not_counted():
    assert visible_len("す。") == 1 and visible_len("です。」") == 2 and visible_len("章です") == 3


def test_ascii_words_are_not_split():
    text = "ダミーの説明を書いて MP4 ができます。"
    maxw = tw(text[:-2], "R", 40) + 0.1
    out = wrap_text(text, "R", 40, maxw)
    assert visible_len(out[-1]) >= 3
    assert "".join(out) == text and any("MP4" in line for line in out)   # MP4 を 2 行に割らない
    assert all(not (a[-1:].isalnum() and a[-1:].isascii() and b[:1].isalnum() and b[:1].isascii())
               for a, b in zip(out, out[1:]))


def test_subtitle_avoids_a_short_second_line():
    """字幕: 2 行目が 2 文字以下になる位置では、読点の直後でもなるべく折らない。"""
    text = "ダミーの字幕を長く書いて二行になるようにする文章、です"
    while tw(text, SUB_WEIGHT, SUB_SIZE) <= SUB_MAXW * 0.8:
        text = "ダミー" + text
    lines, _ = wrap_subtitle_info(text)
    assert len(lines) == 2 and visible_len(lines[1]) >= 3

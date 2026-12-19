"""尺の見込み（KA-10）。erkit check と erkit make --dry-run に出す。見込みだけで、合否には入れない。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from explainer_reel_kit import storyboard as sb
from explainer_reel_kit.cli import main
from explainer_reel_kit.storyboard.duration import (
    MORPH_SEC, POST_PAUSE_SEC, PRE_PAUSE_SEC, SEC_PER_CHAR, count_chars, estimate, format_duration,
)

ROOT = Path(__file__).resolve().parents[1]
U_VALUE = ROOT / "samples" / "u-value" / "u-value.storyboard.md"
U_VALUE_ACTUAL_SEC = 121.0     # 利用者の試用からの実績（既定の声）
LONG_ACTUAL_SEC = 200.6        # 約 1,200 字の台本の実績（既定の声）


def _doc(texts: list[str], recipe: str = "highlight_box") -> dict:
    return {"intro": {"narration": texts[0]},
            "scenes": [{"id": f"s{i:02d}", "recipe": recipe, "narration": t} for i, t in enumerate(texts[1:-1], 1)],
            "outro": {"narration": texts[-1]}}


def test_u_value_estimate_is_within_15_percent_of_the_actual():
    guess = estimate(sb.load_storyboard(U_VALUE))
    assert guess is not None and len(guess.slides) == 7
    assert abs(guess.total_sec - U_VALUE_ACTUAL_SEC) / U_VALUE_ACTUAL_SEC <= 0.15
    assert guess.text() == "2 分 00 秒"


@pytest.mark.parametrize("slides", [6, 8, 10, 12])
def test_long_storyboard_estimate_is_within_15_percent(slides):
    """約 1,200 字（何枚に分けても）で、実績 200.6 秒の ±15% に入る。"""
    per = 1200 // slides
    guess = estimate(_doc(["あ" * per] * slides))
    assert abs(guess.total_sec - LONG_ACTUAL_SEC) / LONG_ACTUAL_SEC <= 0.15


def test_estimate_is_built_like_the_slide_times():
    doc = _doc(["あいう。", "", "えお"])
    doc["scenes"][0]["duration_sec"] = 7
    guess = estimate(doc)
    assert [s.chars for s in guess.slides] == [4, 0, 2]
    assert guess.slides[0].sec == pytest.approx(4 * SEC_PER_CHAR + PRE_PAUSE_SEC + POST_PAUSE_SEC)
    assert guess.slides[1].sec == 7          # ナレーションの無いスライドは duration_sec
    morph = estimate(_doc(["あ", "い", "う"], recipe="morph_transition"))
    assert morph.slides[1].sec == pytest.approx(SEC_PER_CHAR + PRE_PAUSE_SEC + POST_PAUSE_SEC + MORPH_SEC)


def test_count_and_format():
    assert count_chars("熱 貫流率\n。 ") == 5
    assert format_duration(121.85) == "2 分 00 秒"
    assert format_duration(198) == "3 分 20 秒"
    assert format_duration(42) == "40 秒"


def test_estimate_none_for_unreadable_doc():
    assert estimate({"intro": {}}) is None


def test_check_prints_estimate_and_keeps_exit_code(capsys):
    assert main(["check", str(U_VALUE)]) == 0
    out = capsys.readouterr().out
    assert "尺の見込み: 約 2 分 00 秒（合成の前の目安" in out and "合否には入れない" in out


def test_check_estimate_is_not_a_failure_even_when_long(tmp_path, capsys):
    doc = sb.load_storyboard(U_VALUE)
    for scene in doc["scenes"]:
        scene["narration"] = "長い説明です。" * 300
    p = tmp_path / "long.storyboard.json"
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    code = main(["check", str(p)])
    out = capsys.readouterr().out
    assert "尺の見込み: 約" in out
    assert code == (1 if "エラー: " in out else 0)    # 見込みは合否に入れない（台本のほかの検査だけで決まる）

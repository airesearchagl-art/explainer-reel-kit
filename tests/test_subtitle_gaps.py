"""字幕の別表記の付け忘れの警告（KA-12）。止めない・不合格にしない。"""
from __future__ import annotations

import glob
from pathlib import Path

import pytest

from explainer_reel_kit import storyboard as sb
from explainer_reel_kit.cli import main

ROOT = Path(__file__).resolve().parents[1]


def _md(scenes: list[list[tuple[str, str | None]]]) -> str:
    """scenes: シーンごとの段落の並び（(原稿, 字幕の別表記 or None)）。intro・outro は 1 段落ずつ（別表記つき）。"""
    def body(paras):
        out = []
        for text, sub in paras:
            out.append(text + (f"\n<!-- subtitle: {sub} -->" if sub is not None else ""))
        return "\n\n".join(out)   # 段落は空行で分ける

    parts = ["""---
id: t
title: T
schema_version: kit-1.2.0
audience: A
kind: work_manual
confidentiality: general
aspect: "16:9"
output_name: t
---
## intro
```yaml
summary: s
```
""" + body([("ハジメです。", "はじめです。")])]
    for i, paras in enumerate(scenes, 1):
        parts.append(f"""## s{i:02d}: 確かめる
```yaml
image: {{source: manual, ref: a.png, label: 実キャプチャ}}
recipe: fade_sequence
capture: {{instructions: 撮る}}
```
""" + body(paras))
    parts.append("""## outro
```yaml
summary: s
```
""" + body([("オワリです。", "おわりです。")]))
    return "\n\n".join(parts) + "\n"


def _write(tmp_path, scenes) -> Path:
    p = tmp_path / "t.storyboard.md"
    p.write_text(_md(scenes), encoding="utf-8")
    (tmp_path / "a.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    return p


def _gaps(path: Path) -> list[str]:
    return [w for w in sb.validate_storyboard(sb.load_storyboard(path), base_dir=path.parent).warnings
            if "字幕の別表記がありません" in w]


FULL = ("ダミーゴです。", "ダミー語です。")


def test_one_missing_paragraph_is_warned_and_check_still_passes(tmp_path, capsys):
    """多くの段落に付き、1 段落だけ無い（シーン s02 の 1 段落目）: その場所を警告にする。終了コードは 0。"""
    path = _write(tmp_path, [[FULL, FULL], [("ツケワスレです。", None), FULL, FULL], [FULL, FULL]])
    warns = _gaps(path)
    assert warns == ["[subtitles] scenes/1 (s02): 段落 1 に字幕の別表記がありません"
                     "（台本の段落 9 のうち 8 に付いています。付け忘れでなければ、このままでよい）"]
    assert main(["check", str(path)]) == 0
    assert "段落 1 に字幕の別表記がありません" in capsys.readouterr().out
    assert main(["check", str(path), "--strict"]) == 1   # 警告なので --strict のときだけ不合格


def test_partial_use_is_not_warned(tmp_path):
    """読みのためにかなで書いた段落だけに付ける使い方（一部の段落だけ）では出さない。"""
    plain = ("ふつうの文です。", None)
    path = _write(tmp_path, [[FULL, plain], [plain, plain, FULL], [plain, plain]])
    assert _gaps(path) == []


@pytest.mark.parametrize("n_with, n_total, warned", [(3, 4, False), (4, 5, True), (6, 8, True), (5, 8, False)])
def test_threshold(tmp_path, n_with, n_total, warned):
    """目安: 段落の 4 分の 3 以上、かつ 4 段落以上に付いているとき（intro・outro の 2 段落も数える）。"""
    paras = [FULL] * (n_with - 2) + [("ナシです。", None)] * (n_total - n_with)
    path = _write(tmp_path, [paras])
    assert bool(_gaps(path)) is warned
    assert sb.SUBTITLE_GAP_RATIO == 0.75 and sb.SUBTITLE_GAP_MIN == 4


def test_all_paragraphs_with_subtitles_or_none_are_not_warned(tmp_path):
    assert _gaps(_write(tmp_path, [[FULL, FULL], [FULL]])) == []


@pytest.mark.parametrize("path", sorted(glob.glob(str(ROOT / "samples" / "**" / "*.storyboard.md"), recursive=True)
                                         + glob.glob(str(ROOT / "examples" / "*.storyboard.md"))))
def test_kit_samples_have_no_subtitle_gap_warning(path):
    doc = sb.load_storyboard(path)
    assert sb.subtitle_gap_warnings(doc) == []

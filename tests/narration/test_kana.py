from __future__ import annotations

import json

from pathlib import Path

import pytest

from explainer_reel_kit.narration.cli import main
from explainer_reel_kit.narration.errors import EngineError, EngineErrorKind, InputError
from explainer_reel_kit.narration.kana import (
    SourceText,
    build_report,
    collect_terms,
    collect_unknown_terms,
    load_storyboard_texts,
    reading_of,
)
from explainer_reel_kit.narration.textproc import PronunciationDictionary
from conftest import EXAMPLE, FIXTURES

TERMS = FIXTURES / "narration_terms.storyboard.json"  # 建築用語を含むナレーション（区分 general）


def moras_query(*phrases: str, pause_after: int | None = None) -> dict:
    return {
        "accent_phrases": [
            {
                "moras": [{"text": ch, "vowel": "a"} for ch in phrase],
                "accent": 1,
                "pause_mora": {"text": "、"} if i == pause_after else None,
            }
            for i, phrase in enumerate(phrases)
        ],
        "kana": "ignored when moras exist",
    }


# -- readings ------------------------------------------------------------------------


def test_reading_from_moras_with_pause():
    assert reading_of(moras_query("タテグノ", "ワク", pause_after=0)) == "タテグノ、/ワク"


def test_reading_falls_back_to_kana():
    assert reading_of({"accent_phrases": [{"opaque": True}], "kana": "タ'テグ"}) == "タ'テグ"
    assert reading_of({"kana": "ケ'ング"}) == "ケ'ング"


def test_reading_missing_is_malformed():
    with pytest.raises(EngineError) as info:
        reading_of({"accent_phrases": []})
    assert info.value.kind is EngineErrorKind.MALFORMED_RESPONSE


# -- sources --------------------------------------------------------------------------


def test_load_storyboards():
    texts, speaker = load_storyboard_texts(TERMS)
    assert [t.item_id for t in texts] == ["intro", "s01", "s02", "s03", "s04", "s05", "s06", "outro"]
    assert speaker is None  # the storyboard does not fix a voice
    assert all(t.source == "narration_terms" for t in texts)
    assert "\n" in texts[1].text  # paragraphs survive


def test_storyboard_md_is_read_directly():
    texts, _ = load_storyboard_texts(EXAMPLE)
    assert texts[0].source == "hello-kit" and [t.item_id for t in texts][-1] == "outro"


def test_unreadable_storyboard(tmp_path):
    bad = tmp_path / "bad.storyboard.md"
    bad.write_text("no front matter", encoding="utf-8")
    with pytest.raises(InputError, match="台本を読めません"):
        load_storyboard_texts(bad)


@pytest.mark.parametrize(
    "doc",
    [
        {"intro": {"narration": "a"}},
        {"intro": {"narration": "a"}, "scenes": [{"narration": "b"}], "outro": {"narration": "c"}},
        {"intro": {}, "scenes": [], "outro": {"narration": "c"}},
    ],
)
def test_storyboard_shape_errors(tmp_path, doc):
    path = tmp_path / "x.storyboard.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(InputError):
        load_storyboard_texts(path)


def test_storyboard_integer_speaker(tmp_path):
    doc = {
        "reel": {"voice": {"speaker": 7}},
        "intro": {"narration": "a"},
        "scenes": [{"id": "s01", "narration": "b"}],
        "outro": {"narration": "c"},
    }
    path = tmp_path / "x.storyboard.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert load_storyboard_texts(path)[1] == 7


# -- terms & report --------------------------------------------------------------------


DICT = PronunciationDictionary({"建具": "タテグ", "竪框": "タテガマチ"}, ["意匠境界", "片引き"])
TEXTS = [
    SourceText("a.json", "s01", "建具の枠と意匠境界。\n建具全体。"),
    SourceText("a.json", "s02", "意匠境界です。"),
]


def test_collect_terms_counts_and_locations():
    rows = collect_terms(TEXTS, DICT)
    assert [(r.term, r.occurrences, r.items) for r in rows] == [
        ("建具", 2, ["a.json:s01"]),
        ("意匠境界", 2, ["a.json:s01", "a.json:s02"]),
    ]
    assert [r.term for r in collect_terms(TEXTS, DICT, include_absent=True)] == ["建具", "竪框", "意匠境界", "片引き"]


def test_report_shows_raw_and_dictionary_readings(client, engine):
    report = build_report(TEXTS, DICT, client, speaker=888753760)
    # the fake engine echoes the text back as the reading
    assert "| 建具 | 辞書 | タテグ | 建具 | タテグ | 2 | a.json:s01 |" in report
    assert "| 意匠境界 | 確認のみ | — | 意匠境界 | — | 2 | a.json:s01, a.json:s02 |" in report
    assert "竪框" not in report
    assert "speaker: 888753760 Test Speaker / ノーマル" in report
    sent = engine.synthesized_texts()
    # 辞書の語のあと、辞書に無い漢字の語（全体）も読みを聞く
    assert sent == ["建具", "タテグ", "意匠境界", "全体"]  # nothing synthesized, only /audio_query
    assert "| 全体 | 全体 | 1 | a.json:s01 |" in report
    assert "/synthesis" not in engine.paths()


def test_report_sentences_follow_synthesis_units(client, engine):
    report = build_report(TEXTS, DICT, client, speaker=888753760, sentences=True)
    assert "### a.json:s01" in report
    assert "- 段落1: タテグの枠と意匠境界。" in report
    assert "- 段落2: タテグ全体。" in report


def test_report_defaults_to_first_voice(client):
    assert "（指定なしのためエンジンの先頭の話者）" in build_report(TEXTS, DICT, client, speaker=None)


def test_report_unknown_speaker(client):
    with pytest.raises(InputError, match="12345"):
        build_report(TEXTS, DICT, client, speaker=12345)


def test_report_audio_query_failure_is_reported(client, engine, make_response):
    engine.overrides["/audio_query"] = make_response(500, "boom")
    with pytest.raises(EngineError) as info:
        build_report(TEXTS, DICT, client, speaker=888753760)
    assert info.value.kind is EngineErrorKind.AUDIO_QUERY_FAILED


def test_report_uses_moras_from_engine(client, engine):
    from explainer_reel_kit.narration.tts.aivisspeech import HttpResponse

    engine.overrides["/audio_query"] = lambda call: HttpResponse(
        200, json.dumps(moras_query("ケング"), ensure_ascii=False).encode("utf-8")
    )
    report = build_report([SourceText("a.json", "s01", "建具。")], DICT, client, speaker=888753760)
    assert "| 建具 | 辞書 | タテグ | ケング | ケング |" in report


# -- CLI ----------------------------------------------------------------------------------


def test_cli_kana_with_two_storyboards(engine, tmp_path, capsys):
    out = tmp_path / "report" / "kana.md"
    code = main(
        ["kana", str(TERMS), str(EXAMPLE), "--speaker", "7", "--out", str(out), "--dictionary", "architecture",
         "--engine-url", "http://engine.test:10101"],
        transport=engine,
    )
    assert code == 0
    printed = capsys.readouterr().out
    assert out.read_text(encoding="utf-8") == printed
    for term in ["建具", "等ピッチ", "躯体", "意匠境界", "アンダーカット"]:
        assert f"| {term} |" in printed
    assert "speaker: 7 Test Speaker / Alt" in printed
    assert "/synthesis" not in engine.paths()


def test_cli_kana_sentences_and_input(engine, tmp_path, make_input, capsys):
    path = tmp_path / "narration-input.json"
    path.write_text(json.dumps(make_input(), ensure_ascii=False), encoding="utf-8")
    assert main(["kana", str(path), "--sentences", "--dictionary", "architecture"], transport=engine) == 0
    printed = capsys.readouterr().out
    assert "speaker: 888753760" in printed  # taken from the input
    assert "### narration-input:scene-01" in printed
    assert "- 段落1: クタイのテンバを確認します。" in printed


def test_cli_kana_errors(engine, tmp_path, capsys):
    assert main(["kana"], transport=engine) == 2
    assert main(["kana", str(TERMS), "--speaker", "12345"], transport=engine) == 2
    assert main(["kana", str(tmp_path / "none.json")], transport=engine) == 2
    engine.connection_down = True
    assert main(["kana", str(TERMS)], transport=engine) == 1
    assert "ENGINE_CONNECTION_FAILED" in capsys.readouterr().err


def test_cli_kana_confidential_storyboard_stays_on_this_pc(engine, tmp_path, capsys):
    doc = json.loads(TERMS.read_text(encoding="utf-8"))
    del doc["reel"]["confidentiality"]  # 未記入は confidential
    sb = tmp_path / "secret.storyboard.json"
    sb.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    assert main(["kana", str(sb), "--engine-url", "http://engine.test:10101"], transport=engine) == 2
    assert "社外秘" in capsys.readouterr().err
    assert "/audio_query" not in engine.paths()
    assert main(["kana", str(sb), "--engine-url", "http://127.0.0.1:10101", "--speaker", "7"], transport=engine) == 0


def test_check_term_containing_a_dictionary_word_shows_both(client):
    d = PronunciationDictionary({"PowerPoint": "パワーポイント"}, ["PowerPoint 2024"])
    report = build_report([SourceText("a", "intro", "PowerPoint 2024 の Windows 版")], d, client, speaker=888753760)
    assert "| PowerPoint 2024 | 確認のみ | — | PowerPoint 2024 | パワーポイント 2024 | 1 | a:intro |" in report


# -- 辞書に無い漢字の語（KA-10） ------------------------------------------------------------


SHADOW = [
    SourceText("r", "s01", "冬至日の日影を確かめます。日影の時間は、日影図で見ます。"),
    SourceText("r", "s02", "延べ面積と日影規制。"),
]


def test_unknown_terms_list_shadow_when_not_in_dictionary():
    """「日影」が辞書に無いと、一覧に出る（日影図・日影規制も、それぞれの語として出る）。"""
    empty = PronunciationDictionary({}, [])
    rows = collect_unknown_terms(SHADOW, empty)
    assert [(r.term, r.occurrences, r.items) for r in rows] == [
        ("冬至日", 1, ["r:s01"]), ("日影", 2, ["r:s01"]), ("時間", 1, ["r:s01"]), ("日影図", 1, ["r:s01"]),
        ("面積", 1, ["r:s02"]), ("日影規制", 1, ["r:s02"]),   # 延べ面積 は送り仮名で切れ、1 字の 延 は出ない
    ]


def test_unknown_terms_skip_dictionary_words_and_words_containing_them():
    d = PronunciationDictionary({"日影": "ニチエイ"}, ["延べ面積", "冬至日"])
    rows = collect_unknown_terms(SHADOW, d)
    # 日影（entries）・冬至日（check_terms）と、延べ面積 の一部の 面積 は出ない。
    # 日影図・日影規制 も出ず、辞書の語を除いた残り（2 字以上の 規制）だけが語として出る
    assert [r.term for r in rows] == ["時間", "規制"]
    assert all(r.term != "日影" for r in rows)


def test_unknown_terms_ignore_single_kanji_and_kana():
    rows = collect_unknown_terms([SourceText("r", "s01", "図を見る。ふわふわ図。")], PronunciationDictionary({}, []))
    assert rows == []   # ひらがなの付く 1 字の漢字は出ない（カタカナが続くときだけ: KA-12）


def test_report_lists_shadow_with_engine_reading(client, engine):
    report = build_report(SHADOW[:1], PronunciationDictionary({}, []), client, speaker=888753760)
    assert "## 辞書に無い漢字の語（読みを確かめる候補）" in report
    assert "| 日影 | 日影 | 2 | r:s01 |" in report     # the fake engine echoes the text back as the reading
    assert "日影" in engine.synthesized_texts()
    assert "/synthesis" not in engine.paths()


def test_report_says_none_when_every_word_is_known(client):
    texts = [SourceText("r", "s01", "建具の枠。")]
    report = build_report(texts, DICT, client, speaker=888753760)
    assert "辞書の entries にも check_terms にも無いもの 0 語" in report and "（ありません）" in report


# -- 1 字の漢字とカタカナが続く語（KA-12）。語はダミー ------------------------------------------------------------


def test_single_kanji_with_katakana_is_a_candidate():
    """1 字の漢字とカタカナが続く所（漢字が前・後・両側にカタカナ）も候補に出す。2 字以上の語は今までどおり。"""
    texts = [SourceText("r", "s01", "玉フワで確かめ、フワ玉と比べます。ピコ板ラボの面積も見ます。図を見る。")]
    rows = collect_unknown_terms(texts, PronunciationDictionary({}, []))
    assert [r.term for r in rows] == ["玉フワ", "フワ玉", "ピコ板ラボ", "面積"]   # 1 字の「図」「見」は出ない


def test_single_kanji_with_katakana_skips_dictionary_words():
    d = PronunciationDictionary({"玉フワ": "タマフワ"}, ["フワ玉"])
    texts = [SourceText("r", "s01", "玉フワとフワ玉とピコ板。")]
    assert [r.term for r in collect_unknown_terms(texts, d)] == ["ピコ板"]


def test_existing_candidates_do_not_change():
    """KA-10 で出ていた語（漢字が 2 字以上続く所）は同じ順・同じ数のまま。"""
    rows = collect_unknown_terms(SHADOW, PronunciationDictionary({}, []))
    assert [(r.term, r.occurrences) for r in rows] == [
        ("冬至日", 1), ("日影", 2), ("時間", 1), ("日影図", 1), ("面積", 1), ("日影規制", 1)]


@pytest.mark.parametrize("text, words", [
    ("玉フワ面", ["玉フワ面"]),                  # カタカナの続きを途中で切らない（両側の 1 字の漢字とつなぐ）
    ("玉フワ面積", ["玉フワ", "面積"]),          # 漢字が 2 字以上続く所は別の語
    ("面積フワ玉", ["面積", "フワ玉"]),
    ("ピコヶ丘", ["ヶ丘"]),                      # 「ヶ」は漢字の側（カタカナに数えない）。重ねて出さない
    ("ピコヵ所", []),                             # 「ヵ」はどちらにも数えない
])
def test_kanji_katakana_words_are_not_cut_in_the_middle(text, words):
    rows = collect_unknown_terms([SourceText("r", "s01", text)], PronunciationDictionary({}, []))
    assert [r.term for r in rows] == words


def test_kit_storyboards_gain_the_same_six_words():
    """サンプルと例の台本 4 本で、1 字の漢字とカタカナの語として増えるのは同じ 6 語（KA-12 の最初の版と同じ数）。"""
    from explainer_reel_kit.config import KitConfig
    from explainer_reel_kit.narration.dictionaries import load_dictionaries

    root = Path(__file__).resolve().parents[2]
    d, _ = load_dictionaries(KitConfig().dictionaries, root)
    got = {}
    for rel, total in (("examples/hello-kit.storyboard.md", 29), ("samples/_parts/parts.storyboard.md", 11),
                       ("samples/u-value/u-value.storyboard.md", 45),
                       ("samples/window-condensation/window-condensation.storyboard.md", 28)):
        texts, _ = load_storyboard_texts(root / rel)
        rows = collect_unknown_terms(texts, d)
        assert len(rows) == total, rel
        got[rel] = [r.term for r in rows if any("\u30a1" <= c <= "\u30fc" for c in r.term)]
    assert sum(len(v) for v in got.values()) == 6
    assert got["samples/_parts/parts.storyboard.md"] == []

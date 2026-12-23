"""導入と手順書の直し（試用の指摘から）。

- erkit が起動しない PC: troubleshooting に代わりの呼び方（python -m explainer_reel_kit・.\\erkit.ps1）、
  00-setup からもたどれる
- 00-setup の「先に人がすること」: AivisSpeech の入手先、セキュリティの警告で配布元を確かめる（無条件に許可しない）、
  既定の声の入れ方（ボタン・モデル管理の画面から URL）、erkit doctor の「既定の声」。声の URL は配布元で確かめたものだけ
- 環境を分けるときの決まり・正本を先に決めることが、手順書と prompts の両方にある
- README から社外秘の題材の進め方へ。06-review の読みと番号札、03-outline の尺の文
- 文書の中の erkit・python -m explainer_reel_kit のコマンドの照合は test_guide が行う
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from doc_commands import check_command, extract_commands

ROOT = Path(__file__).resolve().parent.parent
GUIDE = ROOT / "docs" / "guide"
PROMPTS = ROOT / "prompts"

#: 配布元のページで確かめた URL（これ以外の AivisHub・Aivis Project の URL を手順書に書かない）
CHECKED_URLS = {
    "https://aivis-project.com/",
    "https://hub.aivis-project.com",                 # AivisHub（公式サイトのリンク先）
    "https://hub.aivis-project.com/aivm-models/",    # モデルのページのアドレスの始まり（公式の使い方の説明の形）
}


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _section(text: str, heading: str) -> str:
    """見出し（## または ###）から、同じか上の段の次の見出しまで。"""
    level = len(heading) - len(heading.lstrip("#"))
    i = text.index(heading)
    rest = text[i + len(heading):]
    m = re.search(rf"^#{{1,{level}}} ", rest, re.M)
    return heading + (rest[:m.start()] if m else rest)


def _anchors(path: Path) -> set[str]:
    """見出しから GitHub の書き方のアンカー（日本語はそのまま、記号を除き、空白は -）。"""
    out = set()
    for h in re.findall(r"^#{1,6} (.+)$", _read(path), re.M):
        a = h.strip().lower()
        a = re.sub(r"[`*_~()（）「」『』:：、。,.!?？/\\\[\]{}]", "", a)
        out.add(a.replace(" ", "-"))
    return out


# ---- erkit が起動しない PC

def test_troubleshooting_has_access_denied_section():
    text = _read(GUIDE / "troubleshooting.md")
    part = _section(text, "### `erkit` が「Access is denied」で動かない")
    assert "python -m explainer_reel_kit doctor" in part
    assert ".\\erkit.ps1 doctor" in part
    assert "終了コード" in part
    assert "無条件に許可" in part  # 保護を切らない
    # 原因を決めつけない
    assert "原因は PC によって違います" in part


def test_setup_points_to_the_alternative():
    text = _read(GUIDE / "00-setup.md")
    assert "python -m explainer_reel_kit doctor" in text
    assert ".\\erkit.ps1 doctor" in text
    assert "troubleshooting.md" in text


# ---- AivisSpeech と既定の声

def test_setup_has_human_section_for_voice():
    text = _read(GUIDE / "00-setup.md")
    # この見出しは doctor の案内から指す（見出しの文を変えない）
    assert "\n## 先に人がすること\n" in text
    part = _section(text, "## 先に人がすること")
    assert "https://aivis-project.com/" in part
    assert "Aivis-Project/AivisSpeech" in part
    assert "セキュリティの警告" in part and "配布元" in part
    assert "URL からインストール" in part and "音声合成モデルの管理" in part
    assert "既定の声" in part and "`OK`" in part
    assert "808373280" in part
    # 既定の声のモデルを、題名・ライセンス・制作者で見分ける（モデルの ID は書かない）
    assert "ほのか(~現実20代女子AIボイチェン~リアボVC公式モデル)" in part
    assert "ACML 1.0" in part and "ぽいロード(リアボVC公式)" in part
    assert ".\\erkit.ps1 doctor" in part


def test_setup_does_not_tell_to_bypass_warnings():
    """警告を無条件に許可する手順や、保護を切る手順を書かない。"""
    part = _section(_read(GUIDE / "00-setup.md"), "## 先に人がすること")
    assert "無条件に許可したり、PC の保護を切ったりしないでください" in part
    for word in ("詳細情報", "実行」を押", "実行」をクリック", "SmartScreen を無効", "保護を無効", "Unblock-File"):
        assert word not in part, word


def test_voice_urls_are_only_checked_ones():
    for path in [GUIDE / "00-setup.md", GUIDE / "troubleshooting.md", ROOT / "README.md"]:
        for url in re.findall(r"https?://[^\s)）`<>]*aivis-project\.com[^\s)）`<>]*", _read(path)):
            assert url in CHECKED_URLS, f"{path.name}: 確かめていない URL {url}"


def test_credit_request_is_mentioned():
    text = _read(GUIDE / "00-setup.md")
    assert "作者が表記を頼んでいます" in _section(text, "## 声のライセンスを確かめる")


def test_troubleshooting_voice_row_points_to_setup():
    text = _read(GUIDE / "troubleshooting.md")
    row = next(ln for ln in text.splitlines() if ln.startswith("| 既定の声が無い"))
    assert "00-setup.md#先に人がすること" in row


# ---- 環境を分けるとき・正本

SPLIT = "## 台本づくりと実行を別の環境に分けるとき"


def test_split_environment_rule_in_guide():
    part = _section(_read(GUIDE / "README.md"), SPLIT)
    assert "なるべく同じ PC で通します" in part
    assert "ZIP 1 つと sha256" in part
    assert "直した台本は 1 か所に戻す" in part
    assert "Get-FileHash" in part and "SHA256" in part


def test_split_environment_rule_in_prompts():
    text = _read(PROMPTS / "README.md")
    assert "なるべく同じ PC で通します" in text
    assert "ZIP 1 つと sha256" in text
    assert "正本の場所に戻します" in text


@pytest.mark.parametrize("path", [GUIDE / "01-intake.md", GUIDE / "batch.md", PROMPTS / "01-intake.md",
                                  PROMPTS / "05-batch.md", PROMPTS / "README.md"],
                         ids=lambda p: f"{p.parent.name}/{p.name}")
def test_decide_the_master_first(path):
    text = _read(path)
    assert "正本" in text
    assert re.search(r"(どれが最新の正本か|最新の正本)", text), path


def test_intake_master_is_in_the_material_row():
    text = _read(GUIDE / "01-intake.md")
    row = next(ln for ln in text.splitlines() if ln.startswith("| 6 |"))
    assert "正本" in row


def test_batch_template_has_master_field():
    text = _read(GUIDE / "batch.md")
    block = text[text.index("## 説明動画の答え"):]
    block = block[:block.index("```")]
    items = [ln[2:].split(":", 1)[0].strip() for ln in block.splitlines() if ln.startswith("- ")]
    assert items[0] == "区分"  # 区分がいちばん上のまま
    assert "正本" in items


# ---- README・06-review・03-outline

def test_readme_points_to_confidential_path():
    text = _read(ROOT / "README.md")
    assert "社外秘の題材でも" in text
    assert "docs/guide/confidentiality.md#社外秘の材料で進めるには" in text


def test_review_reading_and_number_tags():
    text = _read(GUIDE / "06-review.md")
    assert "日影" in text and "にちえい" in text and "ひかげ" in text
    assert "番号札" in text and "動画には出ません" in text


def test_outline_duration_sentence_matches_check():
    text = _read(GUIDE / "03-outline.md")
    assert "2〜3 分**（外れると" not in text
    assert "シーン数の警告" in text


# ---- リンクの見出し（#…）が実在する

@pytest.mark.parametrize("target", [
    ("00-setup.md", "先に人がすること"),
    ("README.md", "台本づくりと実行を別の環境に分けるとき"),
    ("confidentiality.md", "社外秘の材料で進めるには"),
])
def test_anchor_targets_exist(target):
    name, anchor = target
    assert anchor in _anchors(GUIDE / name), (name, anchor)


def test_new_alternative_commands_parse():
    found = extract_commands(GUIDE / "troubleshooting.md")
    assert sum(1 for _, a in found if a.startswith("doctor")) >= 2
    for no, args in found:
        problems = check_command(args, f"troubleshooting.md:{no}: {args}")
        assert not problems, "\n".join(problems)


# ---- 試用の追加の回答から（erkit.exe の案内・PNG にできない環境・行落ち・辞書に無い語・--label・ZIP・公開の前）

def test_troubleshooting_names_install_message_and_protection():
    part = _section(_read(GUIDE / "troubleshooting.md"), "### `erkit` が「Access is denied」で動かない")
    assert "This PC cannot start erkit.exe" in part   # install.ps1 の案内と同じ文
    assert "install.ps1 -CheckOnly" in part
    assert "リアルタイム保護" in part
    assert "保護は切らず" in part and "PC の管理のルール" in part


def test_install_message_matches_guide():
    """手順書に書いた install.ps1 の案内の文が、install.ps1 に実在する。"""
    assert "This PC cannot start erkit.exe" in (ROOT / "install.ps1").read_text(encoding="ascii")


@pytest.mark.parametrize("path", [GUIDE / "05-visuals.md", GUIDE / "README.md"], ids=lambda p: p.name)
def test_png_less_environment(path):
    text = _read(path)
    assert "PNG にできない" in text
    assert "erkit check" in text
    assert "Windows" in text and "試作" in text


def test_review_line_drop():
    text = _read(GUIDE / "06-review.md")
    assert "最後の 1〜2 文字だけが次の行に落ちていないか" in text
    fix = next(ln for ln in text.splitlines() if ln.startswith("| 最後の 1〜2 文字だけが次の行に落ちる"))
    assert "文を短く" in fix and "改行" in fix


def test_export_unknown_words_only_two_kanji():
    """一覧に出る語の説明（0.5.1 から 1 字の漢字にカタカナが付いた語も出る: KA-12）。"""
    text = _read(GUIDE / "07-export.md")
    part = _section(text, "## 読みを文ごとに確かめる（erkit voice review）")
    assert "辞書に無い漢字の語（読みを確かめる候補）" in part
    assert "漢字が 2 字以上続く語" in part and "語だけ" not in part
    assert "1 字の漢字にカタカナが付いた語" in part and "0.5.1 から" in part
    assert "自分の辞書に足します" in part


def test_unknown_words_heading_is_what_the_kit_prints():
    src = (ROOT / "src" / "explainer_reel_kit" / "narration" / "kana.py").read_text(encoding="utf-8")
    assert "辞書に無い漢字の語（読みを確かめる候補）" in src


def test_export_label_and_capture_overwrite():
    part = _section(_read(GUIDE / "07-export.md"), "## 版を並べて作るとき（--label）")
    assert "--label v03" in part
    assert "`-2`" in part and "上書きしません" in part
    assert "撮影素材は台本 id ごとに 1 つ" in part and "上書きされる" in part


@pytest.mark.parametrize("path", [GUIDE / "README.md", PROMPTS / "README.md"], ids=lambda p: f"{p.parent.name}/{p.name}")
def test_zip_names_ascii(path):
    text = _read(path)
    assert "ファイル名・フォルダ名は英数字" in text
    assert "化ける" in text


def test_review_names_check_before_publishing():
    part = _section(_read(GUIDE / "06-review.md"), "## 公開の前に")
    assert "実在の会社・人・製品・地名を思わせる名前を、架空の名前に置き換えたか" in part
    assert "台本" in part and "説明図" in part and "PowerPoint" in part
    assert "区分" in part and "変わりません" in part

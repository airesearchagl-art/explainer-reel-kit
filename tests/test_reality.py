"""絵の確認の記録（reality.py）: 無い・古い・直す所が残る・数字どうしが合わない、を知らせる。絵は見ない。"""
from __future__ import annotations

import json
import re

import pytest
import yaml

from conftest import ROOT
from explainer_reel_kit import reality

DOC = ROOT / "docs" / "design" / "reality.md"


def _example() -> dict:
    """説明書の書き方の例。"""
    return yaml.safe_load(re.search(r"```yaml\n(.*?)```", DOC.read_text(encoding="utf-8"), re.S).group(1))


@pytest.fixture
def html(tmp_path):
    p = tmp_path / "question.html"
    p.write_bytes(b"<html>\n<body></body>\n</html>\n")
    return p


def _write(html, doc, fresh=True):
    if fresh and "after" in doc:
        doc["after"]["html_sha256"] = reality.html_sha256(html)
    reality.record_path(html).write_text(yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8")
    return reality.review(html)


def test_the_example_in_the_guide_is_complete(html):
    res = _write(html, _example())
    assert res["status"] == "recorded" and res["problems"] == [] and res["record"] == "question.reality.yaml"
    assert len(res["notes"]) == 1 and "確かめられていません: 題材の項目" in res["notes"][0]   # unknown は伝えるだけ


def test_missing_record(html):
    res = reality.review(html)
    assert res["status"] == "missing" and "question.reality.yaml" in res["problems"][0]


@pytest.mark.parametrize("change,where", [
    (lambda d: d.pop("format"), "format"),
    (lambda d: d["before"].pop("light"), "light"),
    (lambda d: d["before"].update(sizes=d["before"]["sizes"][:1]), "before.sizes"),      # 比べる相手が要る
    (lambda d: d["before"].update(scene=" "), "before.scene"),
    (lambda d: d["before"]["changed"].append({"what": "拡大", "why": "見せたい"}), "told"),
    (lambda d: d["after"]["results"].pop("layers"), "layers"),
    (lambda d: d["after"]["results"]["light"].update(result="たぶん"), "after.results.light.result"),
    (lambda d: d["after"].update(by="名前"), "after.by"),
])
def test_bad_record_says_where(html, change, where):
    doc = _example()
    change(doc)
    res = _write(html, doc)
    assert res["status"] == "invalid" and where in res["problems"][0]


def test_unreadable_record(html):
    reality.record_path(html).write_text("a: [", encoding="utf-8")
    assert reality.review(html)["status"] == "invalid"


@pytest.mark.parametrize("line,value", [
    ("  date: 2027-01-01", "  date: 2027-02-30"),             # YAML の日付の読み取りで落ちる
    ("  date: 2027-01-01", '  date: "2027-02-30"'),           # 形は合うが、無い日付
    ("px: 840", "px: .inf"), ("px: 840", "px: .nan"), ("px: 840", "px: -.inf"), ("px: 840", "px: 1" + "0" * 400),
    ("px: 840", "px: 1" + "0" * 5000), ("px: 840", "px: 0x" + "f" * 5000), ("mm: 21,", "mm: 1.0e-320,"), ("mm: [2, 4]", "mm: [.nan, 4]"),
])
def test_impossible_values_never_crash(html, line, value):
    """記録の書き間違いで、絵が描けなくなってはいけない（review は例外を出さず、書き方の間違いとして返す）。"""
    text = re.search(r"```yaml\n(.*?)```", DOC.read_text(encoding="utf-8"), re.S).group(1)
    assert line in text
    reality.record_path(html).write_text(text.replace(line, value), encoding="utf-8")
    res = reality.review(html)
    assert res["status"] == "invalid" and len(res["problems"]) == 1 and len(res["problems"][0]) < 1000
    json.dumps(res)


def test_before_only_is_open(html):
    doc = _example()
    doc.pop("after")
    res = _write(html, doc)
    assert res["status"] == "open" and res["problems"] == ["描いた後の確認がまだです（after が無い）"]


def test_changed_html_is_stale_but_line_endings_are_not(html):
    assert _write(html, _example())["problems"] == []
    html.write_bytes(html.read_bytes().replace(b"\n", b"\r\n"))       # Windows で取り出したとき
    assert reality.review(html)["problems"] == []
    html.write_bytes(html.read_bytes() + b"<!-- x -->")
    res = reality.review(html)
    assert res["status"] == "open" and "絵の HTML が変わっています" in res["problems"][0]


def test_ng_remains_and_author_only_is_a_note(html):
    doc = _example()
    doc["after"]["results"]["light"] = {"result": "ng", "how": "桟が溝に見える"}
    doc["after"]["by"] = "author"
    res = _write(html, doc)
    assert res["problems"] == ["直す所が残っています: 光（桟が溝に見える）"]
    assert any("描いた担当だけ" in n for n in res["notes"])


@pytest.mark.parametrize("item,stops", [("sizes", True), ("layers", True), ("light", True), ("support", True),
                                        ("topics", False), ("changed", False)])
def test_unknown_stops_only_for_the_items_seen_every_time(html, item, stops):
    doc = _example()
    doc["after"]["results"]["topics"]["result"] = "ok"
    doc["after"]["results"][item] = {"result": "unknown", "how": "読めない"}
    res = _write(html, doc)
    text = f"確かめられていません: {reality.ITEMS[item]}（読めない）"
    assert (res["problems"], res["notes"]) == (([text], []) if stops else ([], [text]))


def test_sizes_need_two_measured_things_at_the_same_depth(html):
    doc = _example()
    doc["before"]["sizes"][1].pop("px")
    assert "大きさを比べられません" in _write(html, doc)["problems"][0]
    doc["before"]["sizes"][1].update(px=120, depth="奥")
    assert "大きさを比べられません" in _write(html, doc)["problems"][0]
    doc.pop("after")                                                      # 描く前は px が無くてよい
    assert _write(html, doc)["problems"] == ["描いた後の確認がまだです（after が無い）"]


def test_changed_needs_how_it_is_told(html):
    doc = _example()
    doc["after"]["results"]["sizes"] = {"result": "changed", "how": "水滴を拡大した"}
    assert "before.changed にありません" in _write(html, doc)["problems"][0]
    doc["before"]["changed"] = [{"what": "水滴を拡大", "why": "形を見せる", "told": "絵の上に「拡大」"}]
    assert _write(html, doc)["problems"] == []


# ---------------------------------------------------------------- 書いた数字どうし

def _s(what, mm, px=None, depth=None):
    return {k: v for k, v in {"what": what, "mm": mm, "px": px, "depth": depth}.items() if v is not None}


def test_drop_far_larger_than_the_bar():
    """実際にあった間違い: 桟 42 px に、水滴 255 px（桟の幅は仮に 21 mm）。"""
    sizes = [_s("桟の幅", 21, 42), _s("水滴の幅", [2, 4], 255)]
    (text,) = reality.scale_problems(sizes)
    assert "「桟の幅」21 mm が 42 px なら、「水滴の幅」2〜4 mm は 4〜8 px のはずですが、255 px です" in text and "31.9 倍" in text
    assert reality.scale_problems(sizes[::-1]) == [text]                 # 書く順によらない
    assert reality.scale_problems([_s("桟の幅", 21, 840), _s("水滴の幅", [2, 4], 120)]) == []


def test_stretched_mat():
    """実際にあった間違い: 形を変えたときに、畳の縦と横が別々に伸びた（2 対 1 が 1.35 対 1）。"""
    assert reality.scale_problems([_s("畳の短い辺", 910, 241), _s("畳の長い辺", 1820, 324)])
    assert reality.scale_problems([_s("畳の短い辺", 910, 200), _s("畳の長い辺", 1820, 410)]) == []   # 測り方のずれは許す


def test_only_the_same_depth_is_compared():
    far = [_s("手前の猫", 460, 620, "手前"), _s("奥の扉", 2000, 353, "奥")]
    assert reality.scale_problems(far) == []
    assert reality.scale_problems([*far, _s("奥の窓", 1000, 400, "奥")])
    assert reality.scale_problems([_s("桟", 21), _s("水滴", 3, 255)]) == []   # px の無い物は比べられない


def test_deliberate_size_change_is_not_reported(html):
    doc = _example()
    doc["before"]["sizes"][1]["px"] = 2000
    assert any("大きさの比" in p for p in _write(html, doc)["problems"])
    doc["after"]["results"]["sizes"] = {"result": "changed", "how": "水滴を拡大"}
    doc["before"]["changed"] = [{"what": "水滴を拡大", "why": "形を見せる", "told": "絵の上に「拡大」"}]
    assert _write(html, doc)["problems"] == []


def test_schema_items_match_the_code():
    schema = json.loads(reality.SCHEMA.read_text(encoding="utf-8"))
    assert set(reality.ITEMS) == set(schema["properties"]["after"]["properties"]["results"]["required"])

"""絵の確認の記録（``<絵の HTML の名前>.reality.yaml``）を読み、足りない所を知らせる。

物理や自然に反した絵を防ぐのは、描く前の書き出しと、描いた後に人か AI が見ること（``docs/design/reality.md``）。
**ここでは絵を見ない。絵が正しいかは判定できない。** 確かめるのは次の 4 つだけ:

- 記録があり、決めた形で書いてあるか
- 見た後に、絵の HTML が変わっていないか（HTML が読む画像や CSS、要点シートの文の変更は分からない）
- 「直す」（ng）や、毎回見る項目の「確かめられない」（unknown）が残っていないか
- 記録に書いた大きさ（実物の mm と絵の px）どうしが、同じ倍率か
"""
from __future__ import annotations

import datetime
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import yaml

FORMAT = "explainer-reel-kit/reality@1"
SUFFIX = ".reality.yaml"
SCHEMA = Path(__file__).resolve().parent / "data" / "schema" / "reality.schema.json"
GUIDE = "docs/design/reality.md"
#: 同じ奥行きの物どうしの倍率が、これより違えば知らせる（測り方のずれは許す）
SCALE_TOLERANCE = 1.2
ITEMS = {"sizes": "大きさ", "layers": "前後", "light": "光", "support": "重さと支え",
         "topics": "題材の項目", "changed": "わざと変えた所"}
#: 毎回見る項目。ここが「確かめられない」なら、仕上げにしない
ALWAYS = ("sizes", "layers", "light", "support")


def record_path(html: Path) -> Path:
    html = Path(html)
    return html.with_name(html.stem + SUFFIX)


def html_sha256(html: Path) -> str:
    """絵の HTML の印。改行の違い（Windows の CRLF）では変わらない。"""
    return hashlib.sha256(Path(html).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _span(mm: float | list[float]) -> tuple[float, float]:
    return (min(mm), max(mm)) if isinstance(mm, list) else (mm, mm)


def _show(lo: float, hi: float) -> str:
    return f"{lo:g}" if lo == hi else f"{lo:g}〜{hi:g}"


def _comparable(sizes: list[dict[str, Any]]) -> bool:
    """同じ奥行きの中で、px を測った物が 2 つ以上あるか。"""
    depths = [s.get("depth") for s in sizes if "px" in s]
    return any(depths.count(d) >= 2 for d in depths)


def _finite(value: Any) -> bool:
    """YAML の ``.nan``・``.inf`` が無いか（JSON Schema の上限・下限では .nan を見つけられない）。"""
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, dict):
        return all(_finite(v) for v in value.values())
    return all(_finite(v) for v in value) if isinstance(value, list) else True


def _read(path: Path) -> tuple[Any, list[str]]:
    """記録と、書き方の間違い。**読めない記録でも例外を出さない**（記録の不備で、絵が描けなくならないように）。"""
    import jsonschema

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
        after = data.get("after") if isinstance(data, dict) else None
        if isinstance(after, dict) and isinstance(after.get("date"), datetime.date):   # YAML は引用符の無い日付を日付の型で読む
            after["date"] = after["date"].isoformat()[:10]
        if not _finite(data):
            return None, ["数に .nan か .inf があります"]
        schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
        errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(data), key=lambda e: [str(p) for p in e.absolute_path])
        bad = [f"{'.'.join(str(p) for p in e.absolute_path) or '（全体）'}: {_short(e.message)}" for e in errors]
        if not bad and after:
            datetime.date.fromisoformat(after["date"])   # 引用符つきの、無い日付
        return data, bad
    except (OSError, UnicodeDecodeError, RecursionError, yaml.YAMLError) as e:
        return None, [_short(str(e)) or type(e).__name__]
    except (ValueError, TypeError, ArithmeticError) as e:   # 無い日付（2027-02-30）、桁の多すぎる数など
        return None, [f"日付か数を読めません（{_short(str(e)) or type(e).__name__}）"]


def _short(text: str) -> str:
    line = (text.strip().splitlines() or [""])[0]
    return line if len(line) <= 200 else line[:200] + "…"


def scale_problems(sizes: list[dict[str, Any]]) -> list[str]:
    """記録に書いた mm と px から、倍率の合わない組を探す。px の無い物と、奥行き（depth）の違う物は比べない。"""
    groups: dict[str | None, list[dict[str, Any]]] = {}
    for s in sizes:
        if "px" in s:
            groups.setdefault(s.get("depth"), []).append(s)
    out = []
    for items in groups.values():
        if len(items) < 2:
            continue
        # 1 px が何 mm か。幅のある実物は、幅のどこかで合えばよい
        fine = min(items, key=lambda s: _span(s["mm"])[1] / s["px"])
        coarse = max(items, key=lambda s: _span(s["mm"])[0] / s["px"])
        f_hi, c_lo = _span(fine["mm"])[1] / fine["px"], _span(coarse["mm"])[0] / coarse["px"]
        if c_lo <= f_hi * SCALE_TOLERANCE:
            continue
        f_lo, c_hi = _span(fine["mm"])[0] / fine["px"], _span(coarse["mm"])[1] / coarse["px"]
        want = [round(v, 1) for v in (_span(fine["mm"])[0] / c_hi, _span(fine["mm"])[1] / c_lo)]
        out.append(f"大きさの比が合いません: 「{coarse['what']}」{_show(*_span(coarse['mm']))} mm が {coarse['px']:g} px なら、"
                   f"「{fine['what']}」{_show(*_span(fine['mm']))} mm は {_show(*want)} px のはずですが、{fine['px']:g} px です"
                   f"（約 {c_lo / f_hi:.1f} 倍以上大きい）")
    return out


def review(html: Path) -> dict[str, Any]:
    """絵の HTML 1 つの記録を見る。

    ``status``: missing（記録が無い）/ invalid（書き方が違う）/ open（直す所や、見ていない所が残る）/ recorded（記録がそろっている）。
    recorded は「記録がそろっている」だけで、絵が正しいという意味ではない。
    ``problems`` は仕上げ（--strict）で止めるもの、``notes`` は伝えるだけのもの。
    """
    html, path = Path(html), record_path(Path(html))
    out: dict[str, Any] = {"status": "recorded", "record": path.name, "html_sha256": html_sha256(html), "problems": [], "notes": []}
    problems, notes = out["problems"], out["notes"]
    if not path.is_file():
        problems.append(f"記録がありません（{path.name}）。描く前に決めたことと、描いた後に見た結果を書きます: {GUIDE}")
        return {**out, "status": "missing"}
    data, bad = _read(path)
    if bad:
        problems.append(f"記録の書き方が違います（{path.name}）: " + " / ".join(bad))
        return {**out, "status": "invalid"}

    after = data.get("after")
    results = after["results"] if after else {}
    sizes = data["before"]["sizes"]
    if results.get("sizes", {}).get("result") != "changed":
        problems += scale_problems(sizes)
        if after and not _comparable(sizes):
            problems.append("大きさを比べられません。同じ奥行きの物を 2 つ以上、絵の上で測って px を書きます")
    if not after:
        problems.append("描いた後の確認がまだです（after が無い）")
    else:
        if after["html_sha256"] != out["html_sha256"]:
            problems.append(f"{after['date']} に見た後で、絵の HTML が変わっています。もう一度全部の項目を見ます")
        problems += [f"直す所が残っています: {ITEMS[k]}（{r['how']}）" for k, r in results.items() if r["result"] == "ng"]
        if any(r["result"] == "changed" for r in results.values()) and not data["before"]["changed"]:
            problems.append("「わざと変えた」とした項目がありますが、何をどう知らせたかが before.changed にありません")
        for k, r in results.items():
            if r["result"] == "unknown":
                (problems if k in ALWAYS else notes).append(f"確かめられていません: {ITEMS[k]}（{r['how']}）")
        if after["by"] == "author":
            notes.append("描いた担当だけが見た絵です。別の人か、別の会話の AI にも見てもらいます")
    if problems:
        out["status"] = "open"
    return out

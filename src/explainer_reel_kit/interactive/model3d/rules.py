# -*- coding: utf-8 -*-
"""部材の名前から、階と種類（組み上がりの順）を決める。決め方は YAML で上書きできる。

YAML（モデルと同じ名前の .3d.yaml。無くてもよい）:
    scale: 1.0                    # 単位が違うときの倍率
    floors: {1F: [0, 4000], 2F: [4000, 8000], RF: [8000, 99999]}   # 名前で決まらないときの高さの範囲（mm）
    stages:                       # 種類 → 名前に含む語。上から順に見る。並びが組み上がりの順
      - {name: 基礎, words: [基礎, 地中梁]}
    hide: [作業用]                # 描かない部材の語
    fixed: [樹木, 人]             # 断面で切らず、持ち上げない部材の語
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import numpy as np

from .glb import Model, ModelError

STAGES = [   # 上から順に見る（細かい語を先に）
    ("外構", "外構 樹木 植栽 高木 低木 人物 人_ 点景 舗装 駐車 歩道 車両 敷地 tree person people landscape site"),
    ("設備", "ダクト 配管 空調 設備 照明 盤 太陽光 室外機 換気 スプリンクラー duct pipe hvac light panel_pv equipment"),
    ("屋根", "屋根 屋上 パラペット 笠木 トップライト 天窓 防水 roof parapet skylight"),
    ("内装", "間仕切 内壁 天井 床仕上 フローリング 家具 什器 机 椅子 棚 書架 手すり 手摺 建具内 内部建具 ceiling furniture partition rail table shelf"),
    ("外装", "外壁 外装 サッシ 窓 カーテンウォール 方立 ガラス ルーバー 庇 バルコニー facade cladding glass louver mullion window curtain"),
    ("基礎", "基礎 フーチング 地中梁 杭 捨てコン 土間 footing foundation pile"),
    ("躯体", "柱 梁 スラブ 床版 床 階段 コア 耐震壁 ブレース 鉄骨 壁 column beam slab stair core wall floor brace frame"),
]
ORDER = ["基礎", "躯体", "外装", "屋根", "設備", "内装", "外構"]
OTHER = "その他"
PEOPLE = ("人物", "人_", "点景", "person", "people")   # 階の中に居る人は、外構ではなく、入っているグループ（家具など）と一緒に出す
_FL = re.compile(r"(?<![A-Z0-9])(?:(B?)(\d{1,2})|(M?R)|(PH)(\d?))\s*(?:FL|F|階)(?![A-Z])", re.I)


def floor_of(name: str) -> str:
    """名前の中の階。1F・2階・B1F・RF・PH1F・屋上。無ければ空。"""
    s = unicodedata.normalize("NFKC", name)
    m = _FL.search(s)
    if m:
        if m[2]:
            return f"{m[1].upper()}{int(m[2])}F"
        return "RF" if m[3] else f"PH{m[5] or ''}F"
    return "RF" if re.search(r"屋上|屋根|塔屋", s) else ""


def floor_key(f: str) -> float:
    m = re.match(r"(B?)(\d+)F$", f)
    if m:
        return -int(m[2]) if m[1] else int(m[2])
    return 1000 if f == "RF" else 1001 if f.startswith("PH") else 0


def read_rules(path) -> dict:
    import yaml

    f = Path(path).name
    try:
        d = yaml.safe_load(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, yaml.YAMLError) as e:
        raise ModelError(f"{f} を読めません: {e}") from e
    return check_rules({} if d is None else d, f)


def check_rules(d, f: str = ".3d.yaml") -> dict:
    """書き間違いを、項目の名前と書き方を添えて止める。空の項目（hide: だけ）は、書いていないのと同じ。"""
    num = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool) and np.isfinite(x)
    word = lambda x: isinstance(x, str) and bool(x.strip())
    words = lambda v: isinstance(v, list) and bool(v) and all(map(word, v))

    def need(ok, key, how):
        if not ok:
            raise ModelError(f"{f} の {key}: {how}")

    if not isinstance(d, dict):
        raise ModelError(f"{f}: 「項目: 値」の形で書きます（例 hide: [作業用]）")
    bad = [str(k) for k in d if k not in ("scale", "floors", "stages", "hide", "fixed")]
    if bad:
        raise ModelError(f"{f}: 知らない項目 {', '.join(sorted(bad))}（使えるもの: scale・floors・stages・hide・fixed）")
    d = {k: v for k, v in d.items() if v is not None}
    if "scale" in d:
        need(num(d["scale"]) and d["scale"] > 0, "scale", "0 より大きい数で書きます（例 0.001）")
    for k in ("hide", "fixed"):
        if k in d:
            need(d[k] == [] or words(d[k]), k, "語の並びで書きます（例 [作業用, 仮設]）")
    if "floors" in d:
        need(isinstance(d["floors"], dict) and d["floors"], "floors", "階の名前と高さの範囲（mm）で書きます（例 {1F: [0, 4000]}）")
        for k, v in d["floors"].items():
            need(isinstance(v, list) and len(v) == 2 and all(map(num, v)) and v[0] < v[1], f"floors の {k}", "[下, 上] の 2 つの数（mm）で書きます（例 [0, 4000]）")
        d["floors"] = {str(k): v for k, v in d["floors"].items()}
    if "stages" in d:
        need(isinstance(d["stages"], list) and d["stages"], "stages", "種類の並びで書きます（例 [{name: 躯体, words: [柱, 梁]}]）")
        for i, s in enumerate(d["stages"]):
            need(isinstance(s, dict) and set(s) == {"name", "words"} and word(s["name"]) and words(s["words"]), f"stages[{i}]", "name と words（語の並び）を書きます（例 {name: 躯体, words: [柱, 梁]}）")
    return d


def apply(model: Model, rules: dict | None = None) -> Model:
    rules = check_rules(dict(rules or {}))
    if rules.get("stages"):
        table = [(s["name"], [w.lower() for w in s["words"]]) for s in rules["stages"]]
        order = [s["name"] for s in rules["stages"]]
    else:
        table, order = [(n, w.lower().split()) for n, w in STAGES], list(ORDER)
    hide = [w.lower() for w in rules.get("hide", [])]
    fixed = [w.lower() for w in rules.get("fixed", [])]
    keep = []
    for p in model.parts:
        path = [unicodedata.normalize("NFKC", s).lower() for s in p.path]
        if any(w in s for w in hide for s in path):
            continue
        for s in reversed(path):                 # 自分の名前から外へ
            hit = next((n for n, ws in table if any(w in s for w in ws)), None)
            if hit:
                p.stage = hit
                break
        else:
            p.stage = OTHER
        for s in reversed(p.path):
            f = floor_of(s)
            if f:
                p.floor, p.why = f, "名前"
                break
        people = p.stage == "外構" and any(w in path[-1] for w in PEOPLE)
        p.whole = p.stage == "外構" or any(w in s for w in fixed for s in path)   # 切らずに、まるごと出すか隠す
        p.fixed = p.whole and not p.floor                                         # 持ち上げない（階の中の人物は階と動く）
        if people and p.floor and not rules.get("stages"):
            outer = (next((n for n, ws in table if any(w in s for w in ws)), None) for s in reversed(path[:-1]))
            p.stage = next((n for n in outer if n), "内装")
        keep.append(p)
    if not keep:
        raise ModelError("描く部材がありません（hide を見直してください）")
    model.parts = keep
    if any(p.stage == OTHER for p in keep):
        order = order + [OTHER]
    model.stages = [s for s in order if any(p.stage == s for p in keep)]
    # 階が名前で決まらない部材: YAML の高さ → 名前で決まった部材の高さの範囲
    rng = {k: (v[0] / 1000, v[1] / 1000) for k, v in (rules.get("floors") or {}).items()}
    if not rng:
        named: dict = {}
        for p in keep:
            if p.floor and not p.fixed:
                named.setdefault(p.floor, []).append(p.lo[2])
        lows = sorted((float(np.median(v)), k) for k, v in named.items())
        rng = {k: (z if i else -1e9, lows[i + 1][0] if i + 1 < len(lows) else 1e9) for i, (z, k) in enumerate(lows)}
    for p in keep:
        if not p.floor and rng and not p.fixed:
            z = float((p.lo[2] + p.hi[2]) / 2)
            p.floor = min(rng, key=lambda k: 0 if rng[k][0] <= z < rng[k][1] else min(abs(z - rng[k][0]), abs(z - rng[k][1])))
            p.why = "高さ"
    model.floors = sorted({p.floor for p in keep if p.floor and not p.fixed}, key=floor_key)
    if any(not floor_key(f) for f in model.floors):      # 1F・B1F・RF の形でない名前（.3d.yaml で付けた「中2階」など）があれば、高さの順
        at = {f: float(np.median([p.lo[2] for p in keep if p.floor == f and not p.fixed])) for f in model.floors}
        model.floors.sort(key=lambda f: (at[f], f))
    other = [p.name for p in keep if p.stage == OTHER]
    if other:
        model.warnings.append(f"種類が分からない部材が {len(other)} 個あります: {'、'.join(list(dict.fromkeys(other))[:6])}")
    if not model.floors:
        model.warnings.append("階が分かりません。名前に 1F などを入れるか、.3d.yaml の floors に高さを書いてください")
    return model


def split(model: Model, limit: int = 6000) -> Model:
    """1 つのグループに入った別々の形（柱 15 本など）を、1 つずつの部材に分ける。組み上がりで 1 本ずつ動かすため。"""
    from .cut import pieces
    from .glb import Part

    out = []
    for p in model.parts:
        k = pieces(p.tris) if not p.whole else np.zeros(len(p.tris), int)
        if k.max() == 0:
            out.append(p); continue
        for j in range(k.max() + 1):
            w = k == j
            q = Part(p.path, p.tris[w], p.normals[w], p.colors[w], p.materials, p.floor, p.stage, p.why)
            q.whole, q.fixed = p.whole, p.fixed
            out.append(q)
    if len(out) <= limit:
        model.info["groups"] = len(model.parts); model.parts = out; model.info["parts"] = len(out)
    return model

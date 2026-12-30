# -*- coding: utf-8 -*-
"""部品の確かめ。SketchUp が書いた GLB は使わない（形をまねた代用品 model3d_data/write_glb.py が書くもの と、その場で作る形だけ）。"""
import json
import math
import struct
import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")

pytest.importorskip("moderngl")
DATA = Path(__file__).resolve().parent / "model3d_data"
sys.path.insert(0, str(DATA))
import write_glb  # noqa: E402
from explainer_reel_kit.interactive.model3d import cut, glb, rules  # noqa: E402

HOUSE = write_glb.house_glb()


@pytest.fixture(scope="module")
def house():
    return rules.apply(glb.load(HOUSE))


def js(path):
    b = Path(path).read_bytes()
    n = struct.unpack("<I", b[12:16])[0]
    return json.loads(b[20:20 + n]), b[20 + n:]


def pack(j, rest, path):
    d = json.dumps(j).encode(); d += b" " * (-len(d) % 4)
    path.write_bytes(b"glTF" + struct.pack("<II", 2, 20 + len(d) + len(rest)) + struct.pack("<I", len(d)) + b"JSON" + d + rest)
    return path


def one(tmp_path, solids, name="t.glb"):
    write_glb.write(dict(materials={"白": [1, 1, 1, 1]}, solids=[dict(material="白", **s) for s in solids]), str(tmp_path / name))
    return glb.load(tmp_path / name)


def ring(r, k, a0=0, a1=360):
    return [[r * math.cos(math.radians(a0 + (a1 - a0) * i / k)), r * math.sin(math.radians(a0 + (a1 - a0) * i / k))] for i in range(k if a1 - a0 == 360 else k + 1)]


# ---- 単位と名前
def test_size_is_metres_and_z_up(house):
    """mm で作った 24.7 m × 高さの建物が m で読め、Z が上になる。"""
    s = [p for p in house.parts if p.name == "2F_スラブ"][0]
    assert np.allclose(s.lo, [-.35, -.35, 4.02], atol=1e-4) and np.allclose(s.hi, [24.35, 12.35, 4.22], atol=1e-4)


def test_names_survive_and_suffix_is_removed(house):
    names = {p.name for p in house.parts}
    assert "柱" in names and not any(n.endswith("_1") or n.startswith("Geom3D") or n.startswith("Assembly") for n in names)
    assert [p for p in house.parts if p.path == ("3F", "3F_柱", "柱")]


def test_floor_and_stage_from_names(house):
    assert house.floors == ["1F", "2F", "3F", "RF"]
    assert house.stages == ["基礎", "躯体", "外装", "屋根", "設備", "内装", "外構"]
    assert not house.warnings


def test_people_inside_a_floor_come_with_their_group(house):
    """1F_家具 の中の人は内装と一緒に出す。外に居る人は外構のまま。どちらも断面で切らない。"""
    p = [p for p in house.parts if "人物" in p.name]
    inside = [x for x in p if x.floor]; outside = [x for x in p if not x.floor]
    assert inside and outside and all(x.whole for x in p)
    assert {x.stage for x in inside} == {"内装"} and {x.stage for x in outside} == {"外構"}


@pytest.mark.parametrize("name,floor", [("1F_柱", "1F"), ("２階 床", "2F"), ("B1F壁", "B1F"), ("RF_スラブ", "RF"), ("屋上機器", "RF"), ("PH1F", "PH1F"), ("10F", "10F"), ("H-200", ""), ("W1F2X", "")])
def test_floor_names(name, floor):
    assert rules.floor_of(name) == floor


def test_unit_mistake_is_told(tmp_path):
    j, rest = js(HOUSE)
    for n in j["nodes"]:
        if n.get("name") == "Assembly-1": n.pop("scale")
    m = glb.load(pack(j, rest, tmp_path / "mm.glb"))
    assert "0.001" in m.warnings[0]
    assert glb.load(tmp_path / "mm.glb", scale=.001).info["size_m"] == glb.load(HOUSE).info["size_m"]


def test_no_floor_names_uses_yaml_heights(tmp_path):
    b = lambda z: dict(kind="extrude", axis="z", at=z, len=200, outer=[[0, 0], [9000, 0], [9000, 6000], [0, 6000]], holes=[])
    m = one(tmp_path, [dict(path=["床A"], **b(0)), dict(path=["床B"], **b(4000))])
    assert "階が分かりません" in rules.apply(m).warnings[-1]
    m = rules.apply(glb.load(tmp_path / "t.glb"), dict(floors={"1F": [-100, 3900], "2F": [3900, 9000]}))
    assert [p.floor for p in m.parts] == ["1F", "2F"]


# ---- 切り口
def area_of(tris, n, d):
    r = cut.section([(0, tris)], n, d)
    return sum(x[2] for x in r[3]), r


def test_curved_wall(tmp_path):
    o = ring(2800, 64, 200, 340) + ring(2600, 64, 200, 340)[::-1]
    t = one(tmp_path, [dict(path=["壁"], kind="extrude", axis="z", at=0, len=2600, outer=o, holes=[])]).parts[0].tris
    a, r = area_of(t, (0, 0, 1), 1.0)
    assert a == pytest.approx(math.pi * (2.8 ** 2 - 2.6 ** 2) * 140 / 360, rel=1e-3) and not len(r[2])
    a, _ = area_of(t, (1, 0, 0), 1.0)      # 縦に切ると、厚さは斜めに長くなる
    w = math.sqrt(2.8 ** 2 - 1) - math.sqrt(2.6 ** 2 - 1)
    assert a == pytest.approx(w * 2.6, rel=5e-3)


@pytest.mark.parametrize("n", [(0, 1, 0), (1, 2, 0), (1, 1, 1), (-.3, .2, 1)])
def test_leaning_wall_any_plane(tmp_path, n):
    """斜めの壁を任意の平面で切った面積が、体積の微分（別の計算）と一致する。"""
    t = one(tmp_path, [dict(path=["壁"], kind="extrude", axis="y", at=0, len=5000, outer=[[0, 0], [250, 0], [1450, 3720], [1200, 3720]], holes=[])]).parts[0].tris
    u = np.array(n) / np.linalg.norm(n); c = t.reshape(-1, 3).mean(0) @ u
    P = np.random.RandomState(1).rand(400000, 3) * [1.45, 5, 3.72]; x = P[:, 0] - P[:, 2] * 1.2 / 3.72
    inside = (x >= 0) & (x <= .25); s = P @ u; h = .05
    mc = (inside & (abs(s - c) < h)).mean() * 1.45 * 5 * 3.72 / (2 * h)
    a, r = area_of(t, u, c)
    assert a == pytest.approx(mc, rel=.06) and not len(r[2])


def test_slab_with_hole(house):
    t = [p for p in house.parts if p.name == "2F_スラブ"][0].tris
    assert area_of(t, (0, 1, 0), 3.0)[0] == pytest.approx((24.7 - 6) * .2, rel=1e-6)
    assert area_of(t, (0, 0, 1), 4.1)[0] == pytest.approx(24.7 * 12.7 - 48, rel=1e-6)


def test_open_shape_is_not_filled(tmp_path):
    t = one(tmp_path, [dict(path=["壁"], kind="extrude", axis="z", at=0, len=2600, outer=[[0, 0], [4000, 0], [4000, 200], [0, 200]], holes=[])]).parts[0].tris
    assert area_of(t, (0, 0, 1), 1.)[0] == pytest.approx(.8)
    a, r = area_of(t[3:], (0, 0, 1), 1.)     # 上下の面が 1 枚欠けても、横の輪郭が閉じていれば塗れる
    side = [i for i in range(len(t)) if np.ptp(t[i][:, 2]) > 1][0]
    a, r = area_of(np.delete(t, side, 0), (0, 0, 1), 1.)
    assert a == 0 and len(r[2]) and not r[3][0][1]


def box(x0, x1, path=("1F", "1F_壁")):
    return dict(path=list(path), kind="extrude", axis="z", at=0, len=3000, outer=[[x0, 0], [x1, 0], [x1, 200], [x0, 200]], holes=[])


def test_touching_solids_in_one_part_are_filled(tmp_path):
    """1 つの部材の中で箱どうしが接していても（間の面が二重でも）、切り口は 1 つの形として塗れる。"""
    m = one(tmp_path, [box(0, 1000), box(1000, 2500)]); assert len(m.parts) == 1
    for z in (1.0, 1.5):         # 1.5 では間の面の線がぴったり重なる
        r = cut.section([(0, m.parts[0].tris)], (0, 0, 1), z)[3]
        assert [ok for _, ok, _ in r] == [True] and r[0][2] == pytest.approx(2.5 * .2, abs=1e-6)


def test_unnamed_groups_take_the_outer_name(tmp_path):
    """名前を付けていないグループ（グループ#3 など）は、外のグループの名前で扱う。"""
    m = one(tmp_path, [box(0, 1000, ("1F", "1F_壁", "グループ#3")), box(3000, 4000, ("1F", "1F_壁", "Group#12"))])
    assert {p.name for p in m.parts} == {"1F_壁"} and {p.path for p in m.parts} == {("1F", "1F_壁")}


def test_plane_on_a_face(house):
    """床の上面とちょうど同じ高さで切っても、二重や欠けにならない。"""
    for z in (4.02, 4.22, 4.3, .3):
        r = cut.section([(i, p.tris) for i, p in enumerate(house.parts) if not p.whole], (0, 0, 1), z)
        assert not len(r[2])


def test_split_keeps_every_triangle(house):
    n = sum(len(p.tris) for p in house.parts); m = rules.split(rules.apply(glb.load(HOUSE)))
    assert sum(len(p.tris) for p in m.parts) == n and len([p for p in m.parts if p.name == "柱"]) == 45


# ---- 止め方
def test_refuses(tmp_path):
    with pytest.raises(glb.ModelError): glb.load(tmp_path / "無い.glb")
    (tmp_path / "x.glb").write_bytes(b"abc")
    with pytest.raises(glb.ModelError): glb.load(tmp_path / "x.glb")
    j, rest = js(HOUSE); j["extensionsRequired"] = ["EXT_meshopt_compression"]
    with pytest.raises(glb.ModelError, match="圧縮"): glb.load(pack(j, rest, tmp_path / "c.glb"))
    j, rest = js(HOUSE); j["buffers"][0]["uri"] = "https://example.com/a.bin"
    with pytest.raises(glb.ModelError, match="外のファイル"): glb.load(pack(j, rest, tmp_path / "u.glb"))
    j["buffers"][0]["uri"] = "../../etc/passwd"
    with pytest.raises(glb.ModelError): glb.load(pack(j, rest, tmp_path / "u.glb"))


# ---- 壊れたファイル・書き間違い（場所を添えて止まる）
def edited(tmp_path, change, name="bad.glb"):
    j, rest = js(HOUSE); change(j)
    return pack(j, rest, tmp_path / name)


def acc0(j):
    return j["accessors"][j["meshes"][0]["primitives"][0]["attributes"]["POSITION"]]


@pytest.mark.parametrize("change,word", [
    (lambda j: acc0(j).update(count=10 ** 8), "外を指して"),                         # 範囲の外を読まない
    (lambda j: acc0(j).update(byteOffset=10 ** 7), "外を指して"),
    (lambda j: acc0(j).update(byteOffset=-8), "外を指して"),
    (lambda j: j["bufferViews"][acc0(j)["bufferView"]].update(byteLength=10 ** 9), "外を指して"),
    (lambda j: j["bufferViews"][acc0(j)["bufferView"]].update(byteStride=400000), "外を指して"),
    (lambda j: j["bufferViews"][acc0(j)["bufferView"]].update(byteStride=4), "外を指して"),
    (lambda j: j["nodes"][0].update(children=[0]), "輪"),
    (lambda j: j["nodes"][0].update(mesh=99999), "壊れて"),
    (lambda j: j.update(nodes="x"), "壊れて"),
    (lambda j: j["meshes"][0]["primitives"][0].pop("attributes"), "壊れて"),
    (lambda j: j.update(scene=7), "壊れて"),
])
def test_broken_glb_is_told_with_its_name(tmp_path, change, word):
    with pytest.raises(glb.ModelError, match=word) as e:
        glb.load(edited(tmp_path, change))
    assert "bad.glb" in str(e.value)


def test_index_to_a_missing_point(tmp_path):
    def few(j): acc0(j).update(count=3); j["accessors"][j["meshes"][0]["primitives"][0]["attributes"]["NORMAL"]].update(count=3)
    with pytest.raises(glb.ModelError, match="無い点"):
        glb.load(edited(tmp_path, few))


def test_cut_off_file(tmp_path):
    b = HOUSE.read_bytes()
    for n in (4, 9, 15, 100, len(b) // 2, len(b) - 1):
        (tmp_path / "cut.glb").write_bytes(b[:n])
        with pytest.raises(glb.ModelError, match="cut.glb"):
            glb.load(tmp_path / "cut.glb")


def test_random_damage_never_escapes(tmp_path):
    """JSON の部分をでたらめに壊しても、読めるか ModelError かのどちらかになる。"""
    b = HOUSE.read_bytes(); n = struct.unpack("<I", b[12:16])[0]; rnd = np.random.RandomState(3); told = 0
    for _ in range(60):
        c = bytearray(b)
        for k in rnd.randint(20, 20 + n, 4): c[k] = rnd.choice(list(b'0123456789-,:"[]{}'))
        (tmp_path / "r.glb").write_bytes(c)
        try: glb.load(tmp_path / "r.glb")
        except glb.ModelError as e: told += 1; assert "r.glb" in str(e)
    assert told > 10


@pytest.mark.parametrize("name", ["\\\\pc\\share\\a.glb", "//pc/share/a.glb", "C" + ":\\a.glb", "c:a.glb", "/a.glb", "../a.glb", "x/../../a.glb", "http://a/b.glb", "", " "])
def test_names_outside_the_folder(name):
    assert not glb.inside_name(name)


def test_names_inside_the_folder():
    assert glb.inside_name("house.glb") and glb.inside_name("models/3階建て v2.glb")


def test_outside_buffers_are_not_opened(tmp_path, monkeypatch):
    p = edited(tmp_path, lambda j: j["buffers"][0].update(uri="%5C%5Cpc%5Cshare%5Ca.bin"))
    monkeypatch.setattr(Path, "resolve", lambda self, *a, **k: pytest.fail("パスを開きにいった"))
    with pytest.raises(glb.ModelError, match="外のファイル"):
        glb.load(p)


@pytest.mark.parametrize("text,word", [
    ("hide: 作業用", "hide"), ("fixed: [1, 2]", "fixed"), ("hide: ['']", "hide"), ("scale: 0", "scale"), ("scale: mm", "scale"),
    ("floors: [1F, 2F]", "floors"), ("floors: {1F: 4000}", "floors の 1F"), ("floors: {1F: [4000, 0]}", "floors の 1F"),
    ("stages: 躯体", "stages"), ("stages: [躯体]", "stages\\[0\\]"), ("stages: [{name: 躯体, words: 柱}]", "stages\\[0\\]"),
    ("- a", "項目: 値"), ("階: 1", "知らない項目"), ("hide: [", "読めません"),
])
def test_rule_mistakes_are_told(tmp_path, text, word):
    (tmp_path / "h.3d.yaml").write_text(text, encoding="utf-8")
    with pytest.raises(glb.ModelError, match=word) as e:
        rules.read_rules(tmp_path / "h.3d.yaml")
    assert "h.3d.yaml" in str(e.value)


def test_empty_rules(tmp_path):
    (tmp_path / "h.3d.yaml").write_text("hide:\nscale: 1.0\n", encoding="utf-8")
    assert rules.read_rules(tmp_path / "h.3d.yaml") == {"scale": 1.0}


def test_floor_names_of_ones_own_are_ordered_by_height(tmp_path):
    m = one(tmp_path, [dict(box(0, 1000, (f"箱{z}",)), at=z) for z in (8000, 0, 4000)])
    rules.apply(m, {"floors": {"上": [7000, 12000], "中2階": [3500, 7000], "下": [0, 3500]}})
    assert m.floors == ["下", "中2階", "上"]

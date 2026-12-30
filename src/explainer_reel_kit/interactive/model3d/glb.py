# -*- coding: utf-8 -*-
"""GLB / glTF を読み、部材（SketchUp のグループ・コンポーネント）の並びにする。単位は m、Z が上。

SketchUp 26.2 の標準の書き出し（asset.generator は「SimLab GLTF」）の形:
  名前の無い根（Y が上に直す） → Assembly-番号（mm → m） → グループ（inch → mm の倍率） → 入れ子のグループ
  → Geom3D_… （面。材質ごとに分かれる）
- 面は、名前の付いたいちばん近いグループにまとめる（材質で分かれた面も 1 つの部材に戻す）
- 同じ名前の 2 つ目からは末尾に _1 が付くので、元の名前に戻す
- 名前を付けていないグループ（グループ#12 など）は、外のグループの名前で扱う
- タグ（レイヤ）は、この形式のファイルに入らない
"""
from __future__ import annotations

import base64
import json
import re
import struct
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote

import numpy as np


class ModelError(ValueError):
    """モデルを読めない・使えないとき（描く前に止める）。"""


CT = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
NC = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
_AUTO = re.compile(r"^(geom3d(_.*)?|3dgeom[-_]?\d*|nodes?\[?\d*\]?|root( node)?|mesh[-_ ]?\d*|\d+)$", re.I)
_UNNAMED = re.compile(r"^(group|component|グループ|コンポーネント|组|組|组件|組件)\s*#?\s*\d*$", re.I)   # SketchUp が自動で付けた名前
_WRAP = re.compile(r"^assembly-\d+$", re.I)


@dataclass
class Part:
    path: tuple            # 外側のグループから自分までの名前
    tris: np.ndarray       # (n, 3, 3) m・Z が上
    normals: np.ndarray    # (n, 3, 3)
    colors: np.ndarray     # (n, 4) 画面の色 0..1
    materials: tuple = ()
    floor: str = ""
    stage: str = ""
    why: str = ""          # 階・種類を何で決めたか

    @property
    def name(self) -> str:
        return self.path[-1] if self.path else ""

    @property
    def lo(self): return self.tris.reshape(-1, 3).min(0)

    @property
    def hi(self): return self.tris.reshape(-1, 3).max(0)


@dataclass
class Model:
    parts: list
    info: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)

    @property
    def lo(self): return np.min([p.lo for p in self.parts], 0)

    @property
    def hi(self): return np.max([p.hi for p in self.parts], 0)


def _read(path: Path):
    b = path.read_bytes()
    if b[:4] == b"glTF":
        if struct.unpack("<I", b[4:8])[0] != 2:
            raise ModelError(f"{path.name}: glTF 2.0 ではありません")
        o, js, binary = 12, None, None
        while o + 8 <= len(b):
            n, k = struct.unpack("<I4s", b[o:o + 8])
            d = b[o + 8:o + 8 + n]
            o += 8 + n + (-n % 4 if k == b"BIN\0" else 0)
            if k == b"JSON":
                js = json.loads(d)
            elif k == b"BIN\0" and binary is None:
                binary = d
        return js, binary
    try:
        return json.loads(b.decode("utf-8-sig")), None
    except (UnicodeDecodeError, ValueError) as e:
        raise ModelError(f"{path.name}: GLB・glTF として読めません") from e


def _near(path: Path, uri: str) -> bytes:
    """data: か、モデルと同じフォルダより下のファイルだけを読む（ネットワークは使わない）。"""
    if uri.startswith("data:"):
        return base64.b64decode(uri.split(",", 1)[1])
    if "://" in uri:
        raise ModelError(f"{path.name}: 外のファイルは読みません: {uri[:60]}")
    q = (path.parent / unquote(uri)).resolve()
    if path.parent.resolve() not in q.parents or not q.is_file():
        raise ModelError(f"{path.name}: 一緒に要るファイルがありません: {uri}")
    return q.read_bytes()


def _local(n: dict) -> np.ndarray:
    if "matrix" in n:
        return np.array(n["matrix"], float).reshape(4, 4).T
    M = np.eye(4)
    x, y, z, w = np.array(n.get("rotation", (0, 0, 0, 1)), float)
    R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    M[:3, :3] = R * np.array(n.get("scale", (1, 1, 1)), float)
    M[:3, 3] = n.get("translation", (0, 0, 0))
    return M


def load(path, *, scale: float = 1.0) -> Model:
    """GLB を読む。scale は全体の倍率（単位が違うファイルを直すとき。mm のまま書かれた物なら 0.001）。"""
    path = Path(path)
    if not path.is_file():
        raise ModelError(f"モデルがありません: {path}")
    js, binary = _read(path)
    bad = [e for e in js.get("extensionsRequired", []) if e in ("KHR_draco_mesh_compression", "EXT_meshopt_compression", "KHR_meshopt_compression")]
    if bad:
        raise ModelError(f"{path.name}: 形が圧縮されています（{', '.join(bad)}）。圧縮しない GLB を使ってください")
    bufs = [binary if "uri" not in b else _near(path, b["uri"]) for b in js.get("buffers", [])]
    gen = str((js.get("asset") or {}).get("generator") or "")
    from_su = bool(re.search(r"sketch\s*up|simlab gltf", gen, re.I)) or any(_WRAP.match(str(n.get("name", ""))) for n in js.get("nodes", []))

    def view(i):
        v = js["bufferViews"][i]
        o = v.get("byteOffset", 0)
        return bufs[v["buffer"]], o, v["byteLength"], v.get("byteStride")

    def acc(i):
        a = js["accessors"][i]
        dt, nc, cnt = CT[a["componentType"]], NC[a["type"]], a["count"]
        if "sparse" in a or "bufferView" not in a:
            raise ModelError(f"{path.name}: この形の数値（sparse）は読めません")
        b, o, _, st = view(a["bufferView"])
        o += a.get("byteOffset", 0)
        size = np.dtype(dt).itemsize * nc
        if st and st != size:
            raw = np.lib.stride_tricks.as_strided(np.frombuffer(b, np.uint8, offset=o), (cnt, size), (st, 1))
            v = np.frombuffer(raw.tobytes(), dt).reshape(cnt, nc)
        else:
            v = np.frombuffer(b, dt, cnt * nc, o).reshape(cnt, nc)
        if a.get("normalized") and dt is not np.float32:
            v = np.maximum(v.astype(float) / np.iinfo(dt).max, -1)
        return v

    warn: list[str] = []
    tex_cache: dict = {}

    def tex_mean(ti):
        """模様の画像は、平均の色 1 色にする（線と面で見せる絵なので）。"""
        if ti in tex_cache:
            return tex_cache[ti]
        c = np.array([1.0, 1.0, 1.0, 1.0])
        try:
            from PIL import Image
            im = js["images"][js["textures"][ti]["source"]]
            if "bufferView" in im:
                b, o, n, _ = view(im["bufferView"])
                raw = bytes(b[o:o + n])
            else:
                raw = _near(path, im["uri"])
            a = np.asarray(Image.open(BytesIO(raw)).convert("RGBA").resize((32, 32)), float) / 255
            w = a[..., 3:] + 1e-6
            c = np.r_[(a[..., :3] * w).sum((0, 1)) / w.sum(), a[..., 3].mean()]
        except Exception as e:  # 画像が無くても形は見せる
            warn.append(f"模様の画像を読めないので白にしました（{type(e).__name__}）")
        tex_cache[ti] = c
        return c

    mats = []
    for m in js.get("materials", []):
        p = m.get("pbrMetallicRoughness") or {}
        sg = (m.get("extensions") or {}).get("KHR_materials_pbrSpecularGlossiness") or {}
        f = np.array(p.get("baseColorFactor") or sg.get("diffuseFactor") or (1, 1, 1, 1), float)
        t = p.get("baseColorTexture") or sg.get("diffuseTexture")
        if not from_su:      # SketchUp の書き出しは画面の色のまま。ほかは線形なので画面の色に直す
            f[:3] = np.where(f[:3] <= .0031308, f[:3] * 12.92, 1.055 * np.maximum(f[:3], 1e-9) ** (1 / 2.4) - .055)
        c = np.clip(f * (tex_mean(t["index"]) if t else 1), 0, 1)
        mats.append((str(m.get("name") or ""), c))
    default = ("", np.array([.95, .95, .94, 1.]))

    nodes = js.get("nodes", [])
    names = [str(n.get("name") or "").strip() for n in nodes]
    known = set(names)

    def clean(s):
        if not s or _AUTO.match(s) or _WRAP.match(s):
            return ""
        one = re.sub(r"_1$", "", s)
        return one if one != s and one in known else s

    groups: dict = {}
    order: list = []
    counts = dict(lines=0, tris=0, cameras=0)

    def walk(i, M, trail, owner):
        n = nodes[i]
        M = M @ _local(n)
        nm = clean(names[i])
        if nm and not (_UNNAMED.match(nm) and trail):
            trail, owner = trail + (nm,), i
        elif nm:                     # 名前を付けていないグループ: 別の部材として分けるが、名前は外のグループのもの
            owner = i
        if "camera" in n:
            counts["cameras"] += 1
        if "mesh" in n:
            for p in js["meshes"][n["mesh"]]["primitives"]:
                if "extensions" in p and any("draco" in k for k in p["extensions"]):
                    raise ModelError(f"{path.name}: 形が圧縮されています（draco）。圧縮しない GLB を使ってください")
                if p.get("mode", 4) != 4 or "POSITION" not in p["attributes"]:
                    counts["lines"] += 1
                    continue
                v = acc(p["attributes"]["POSITION"]).astype(float)
                ix = acc(p["indices"]).ravel().astype(np.int64) if "indices" in p else np.arange(len(v))
                ix = ix[:len(ix) // 3 * 3]
                w = v @ M[:3, :3].T + M[:3, 3]
                t = w[ix].reshape(-1, 3, 3)
                if "NORMAL" in p["attributes"]:
                    N = acc(p["attributes"]["NORMAL"]).astype(float) @ np.linalg.inv(M[:3, :3])
                    nn = N[ix].reshape(-1, 3, 3)
                else:
                    nn = np.repeat(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])[:, None], 3, 1)
                if np.linalg.det(M[:3, :3]) < 0:
                    t, nn = t[:, ::-1], nn[:, ::-1]
                key = owner if owner is not None else f"top{i}"
                if key not in groups:
                    groups[key] = (trail, [], [], [], [])
                    order.append(key)
                mn, c = mats[p["material"]] if p.get("material") is not None else default
                g = groups[key]
                g[1].append(t); g[2].append(nn); g[3].append(np.repeat(c[None], len(t), 0)); g[4].append(mn)
                counts["tris"] += len(t)
        for k in n.get("children", []):
            walk(k, M, trail, owner)

    sc = (js.get("scenes") or [{}])[js.get("scene", 0)]
    kids = {k for n in nodes for k in n.get("children", [])}
    for r in sc.get("nodes", [i for i in range(len(nodes)) if i not in kids]):
        walk(r, np.eye(4), (), None)
    if not groups:
        raise ModelError(f"{path.name}: 面のある形が入っていません")
    zup = lambda a: np.stack([a[..., 0], -a[..., 2], a[..., 1]], -1)
    parts = []
    for k in order:
        trail, t, nn, c, m = groups[k]
        t, nn = zup(np.concatenate(t)) * scale, zup(np.concatenate(nn))
        nn /= np.maximum(np.linalg.norm(nn, axis=-1, keepdims=True), 1e-12)
        parts.append(Part(trail or ("（名前なし）",), t, nn, np.concatenate(c), tuple(dict.fromkeys(x for x in m if x))))
    M = Model(parts, warnings=list(dict.fromkeys(warn)))
    size = M.hi - M.lo
    M.info = dict(generator=gen, sketchup=from_su, size_m=[round(float(x), 3) for x in size], parts=len(parts), **counts)
    big = float(size[:2].max())
    if big > 1500:
        M.warnings.append(f"全体が {big:,.0f} m あります。mm のまま書かれた物なら scale: 0.001 を付けてください")
    elif big < 1.0:
        M.warnings.append(f"全体が {big * 1000:,.0f} mm しかありません。単位の違いか、部品だけのモデルです")
    if counts["lines"]:
        M.warnings.append(f"線だけの図形は描きません（{counts['lines']} 個）")
    return M

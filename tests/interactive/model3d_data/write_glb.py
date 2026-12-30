# -*- coding: utf-8 -*-
"""house.json → GLB。SketchUp 26.2 の標準の書き出しで見られた形（SimLab GLTF）をまねた代用品で、SketchUp が作った物ではない。
形: 根（軸）→ Assembly-n（mm→m）→ グループ（inch→mm）→ 入れ子 → Geom3D_名前（材質ごと）。2 つ目の同名は _1。"""
import json, math, struct, sys, tempfile
from pathlib import Path
import numpy as np
INCH = 25.4
def ear(outer, holes):
    """輪郭（穴つき）を三角形に分ける（耳切り）。"""
    area = lambda p: sum(p[i][0] * p[(i + 1) % len(p)][1] - p[(i + 1) % len(p)][0] * p[i][1] for i in range(len(p))) / 2
    P = [tuple(map(float, q)) for q in (outer if area(outer) > 0 else outer[::-1])]
    for h in holes:
        h = [tuple(map(float, q)) for q in (h if area(h) < 0 else h[::-1])]
        i, j = min(((i, j) for i in range(len(P)) for j in range(len(h))), key=lambda t: math.dist(P[t[0]], h[t[1]]))
        P = P[:i + 1] + h[j:] + h[:j + 1] + P[i:]
    cr = lambda a, b, c: (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    I = list(range(len(P))); T = []
    while len(I) > 3:
        for k in range(len(I)):
            a, b, c = I[k - 1], I[k], I[(k + 1) % len(I)]
            if cr(P[a], P[b], P[c]) <= 1e-9: continue
            if any(P[q] not in (P[a], P[b], P[c]) and min(cr(P[a], P[b], P[q]), cr(P[b], P[c], P[q]), cr(P[c], P[a], P[q])) >= -1e-9 for q in I): continue
            T.append((P[a], P[b], P[c])); I.pop(k); break
        else:
            k = min(range(len(I)), key=lambda k: abs(cr(P[I[k - 1]], P[I[k]], P[I[(k + 1) % len(I)]]))); I.pop(k)   # まっすぐな点
    T.append(tuple(P[i] for i in I)); return T, area
def mesh(s):
    T = []
    if s['kind'] == 'lathe':
        cx, cy, cz = s['at']; k = s['k']; p = lambda j, i: (cx + s['rings'][j][0] * math.cos(2 * math.pi * i / k), cy + s['rings'][j][0] * math.sin(2 * math.pi * i / k), cz + s['rings'][j][1])
        for j in range(len(s['rings']) - 1):
            for i in range(k):
                a, b, c, d = p(j, i), p(j, i + 1), p(j + 1, i + 1), p(j + 1, i)
                if s['rings'][j][0] > 0: T.append((a, b, c))
                if s['rings'][j + 1][0] > 0: T.append((a, c, d))
        return np.array(T)
    ax, z0, z1 = s['axis'], s['at'], s['at'] + s['len']
    to = (lambda q, z: (q[0], q[1], z)) if ax == 'z' else (lambda q, z: (q[0], z, q[1]))
    tri, area = ear(s['outer'], s['holes'])
    for a, b, c in tri: T += [(to(c, z0), to(b, z0), to(a, z0)), (to(a, z1), to(b, z1), to(c, z1))]
    for l, sign in [(s['outer'], 1)] + [(h, -1) for h in s['holes']]:
        l = l if area(l) * sign > 0 else l[::-1]
        for i in range(len(l)): a, b = l[i], l[(i + 1) % len(l)]; T += [(to(a, z0), to(b, z0), to(b, z1)), (to(a, z0), to(b, z1), to(a, z1))]
    T = np.array(T, float)
    return T if ax == 'z' else T[:, ::-1]
def write(house, out, form='sketchup26'):
    mats = list(house['materials']); nodes = []; meshes = []; views = []; accs = []; blob = bytearray(); used = {}
    def acc(a, typ, ct):
        while len(blob) % 4: blob.append(0)
        views.append(dict(buffer=0, byteOffset=len(blob), byteLength=a.nbytes)); blob.extend(a.tobytes())
        accs.append(dict(bufferView=len(views) - 1, componentType=ct, count=len(a) if typ != 'SCALAR' else a.size, type=typ, **({'min': a.min(0).tolist(), 'max': a.max(0).tolist()} if typ == 'VEC3' else {}))); return len(accs) - 1
    tree = {}
    for s in house['solids']:
        t = tree
        for n in s['path']: t = t.setdefault(n, {})
        t.setdefault(None, []).append(s)
    def emit(name, sub, top):
        again = name in used; used[name] = 1; kids = []; g = sub.get(None, []); org = np.zeros(3)
        for m in dict.fromkeys(s['material'] for s in g):
            T = np.concatenate([mesh(s) for s in g if s['material'] == m]) / INCH; V = T.reshape(-1, 3).astype('f4')
            N = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]); N = N / np.linalg.norm(N, axis=1, keepdims=True); N = np.repeat(N, 3, 0).astype('f4')
            U, inv = np.unique(np.c_[V, N].round(5), axis=0, return_inverse=True); U = U.astype('f4')
            meshes.append(dict(primitives=[dict(attributes=dict(POSITION=acc(U[:, :3].copy(), 'VEC3', 5126), NORMAL=acc(U[:, 3:].copy(), 'VEC3', 5126)), indices=acc(inv.ravel().astype('u4'), 'SCALAR', 5125), material=mats.index(m), mode=4)]))
            nodes.append(dict(name=f'Geom3D_{name}', mesh=len(meshes) - 1)); kids.append(len(nodes) - 1)
        for k, v in sub.items():
            if k is not None: kids.append(emit(k, v, False))
        n = dict(name=name + ('_1' if again else ''), children=kids)
        if top: n['matrix'] = [INCH, 0, 0, 0, 0, INCH, 0, 0, 0, 0, INCH, 0, 0, 0, 0, 1]
        nodes.append(n); return len(nodes) - 1
    top = [emit(k, v, True) for k, v in tree.items()]
    nodes.append(dict(name='Assembly-1', scale=[.001] * 3, children=top)); nodes.append(dict(matrix=[1, 0, 0, 0, 0, 0, -1, 0, 0, 1, 0, 0, 0, 0, 0, 1], children=[len(nodes) - 1]))
    M = [dict(name=k, alphaMode='MASK', doubleSided=True, pbrMetallicRoughness=dict(baseColorFactor=list(house['materials'][k]), metallicFactor=0)) for k in mats]
    J = dict(asset=dict(version='2.0', generator='SimLab GLTF', copyright='stand-in, not made by SketchUp'), scene=0, scenes=[dict(nodes=[len(nodes) - 1])], nodes=nodes, meshes=meshes, materials=M, accessors=accs, bufferViews=views, buffers=[dict(byteLength=len(blob))])
    j = json.dumps(J, ensure_ascii=False).encode(); j += b' ' * (-len(j) % 4); blob += b'\0' * (-len(blob) % 4)
    open(out, 'wb').write(b'glTF' + struct.pack('<II', 2, 28 + len(j) + len(blob)) + struct.pack('<I', len(j)) + b'JSON' + j + struct.pack('<I', len(blob)) + b'BIN\0' + bytes(blob))
def house_glb():
    """架空の3階建てを一時フォルダに書き、その場所を返す（1 回だけ）。GLB そのものはリポジトリに置かない。"""
    global _HOUSE
    if _HOUSE is None:
        d = Path(tempfile.mkdtemp()); _HOUSE = d / 'house.glb'
        write(json.loads((Path(__file__).parent / 'house.json').read_text(encoding='utf-8')), str(_HOUSE))
    return _HOUSE
_HOUSE = None
if __name__ == '__main__': write(json.load(open(sys.argv[1], encoding='utf-8')), sys.argv[2])

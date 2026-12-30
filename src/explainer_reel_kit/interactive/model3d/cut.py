# -*- coding: utf-8 -*-
"""切り口: 平面と部材の三角形の交わりから輪郭を作り、閉じた部材だけを塗る。

- 箱でなくてよい。曲面・斜めの壁・穴のある床も、輪郭をつないで塗る
- 閉じていない部材（面だけの壁、欠けのある形）は塗らず、切れた線だけを太く描く
"""
from __future__ import annotations

import numpy as np

TOL = 1e-3    # 端どうしをつなぐ幅（1 mm）


def basis(n):
    n = np.asarray(n, float); n = n / np.linalg.norm(n)
    u = np.cross((0, 0, 1.0), n)
    u = np.array([1.0, 0, 0]) if np.linalg.norm(u) < 1e-6 else u / np.linalg.norm(u)
    return n, u, np.cross(n, u)


def segments(tris: np.ndarray, n, d: float) -> np.ndarray:
    """平面 n·x = d と三角形の交わりの線分 (k, 2, 3)。平面にちょうど乗る点は裏側として数える。"""
    q = np.round(tris, 6)
    s = q @ n - d
    pos = s > 0
    k = pos.sum(1)
    hit = (k == 1) | (k == 2)
    if not hit.any():
        return np.zeros((0, 2, 3))
    T, S, P = q[hit], s[hit], pos[hit]
    lone = np.where(P.sum(1) == 1, P.argmax(1), (~P).argmax(1))   # 1 つだけ反対側の頂点
    r = np.arange(len(T))
    a, b, c = lone, (lone + 1) % 3, (lone + 2) % 3
    A, B, C, sa, sb, sc = T[r, a], T[r, b], T[r, c], S[r, a], S[r, b], S[r, c]

    def cross(p, q_, sp, sq):   # 端点は、値の小さい順に計算して、隣の三角形と同じ点にする
        k_ = sp / (sp - sq)
        return p + (q_ - p) * k_[:, None]
    X, Y = cross(A, B, sa, sb), cross(A, C, sa, sc)
    g = np.stack([X, Y], 1)
    return g[np.linalg.norm(g[:, 0] - g[:, 1], axis=1) > 1e-7]


def loops(seg2: np.ndarray):
    """2 次元の線分をつなぐ。戻り値は (閉じた輪の並び, 閉じなかった線分)。"""
    if not len(seg2):
        return [], np.zeros((0, 2, 2))
    best = None
    for shift in (0.0, 0.5):         # 丸めの境目に端が乗ったときのために 2 通り試す
        key = np.floor(seg2.reshape(-1, 2) / TOL + .5 + shift).astype(np.int64)
        _, ids = np.unique(key, axis=0, return_inverse=True)
        ids = ids.ravel().reshape(-1, 2)
        keep = ids[:, 0] != ids[:, 1]
        ids, sg = ids[keep], seg2[keep]
        # 同じ場所を 2 回通る線分（重なった面）は打ち消す
        e = np.sort(ids, 1)
        _, inv, cnt = np.unique(e, axis=0, return_inverse=True, return_counts=True)
        inv = inv.ravel()
        first = np.zeros(len(e), bool)
        first[np.unique(inv, return_index=True)[1]] = True
        ok = first & (cnt[inv] % 2 == 1)
        ids, sg = ids[ok], sg[ok]
        deg = np.bincount(ids.ravel(), minlength=1) if len(ids) else np.zeros(1, int)
        odd = int((deg % 2).sum())
        if best is None or odd < best[0]:
            best = (odd, ids, sg)
        if odd == 0:
            break
    _, ids, sg = best
    pos: dict = {}
    adj: dict = {}
    for i, (a, b) in enumerate(ids.tolist()):
        adj.setdefault(a, []).append(i); adj.setdefault(b, []).append(i)
        pos.setdefault(a, sg[i, 0]); pos.setdefault(b, sg[i, 1])
    used = np.zeros(len(ids), bool)
    out, bad = [], []
    # 端の余る点から始まる線を先に取り除く（閉じない線）
    starts = [k for k, v in adj.items() if len(v) % 2]
    I = ids.tolist()

    def trail(k):
        pts, segs, cur = [k], [], k
        while True:
            i = next((i for i in adj[cur] if not used[i]), None)
            if i is None:
                return pts, segs
            used[i] = True; segs.append(i)
            cur = I[i][1] if I[i][0] == cur else I[i][0]
            pts.append(cur)
            if cur == k:
                return pts, segs
    for k in starts:
        pts, segs = trail(k)
        if segs:
            (out if pts[0] == pts[-1] else bad).append((pts, segs))
    for i in range(len(I)):
        if not used[i]:
            pts, segs = trail(I[i][0])
            (out if pts[0] == pts[-1] else bad).append((pts, segs))
    L = [np.array([pos[p] for p in pts[:-1]]) for pts, _ in out if len(pts) > 3]
    B = [sg[i] for _, segs in bad for i in segs]
    return L, (np.array(B) if B else np.zeros((0, 2, 2)))


def area(l):
    x, y = l[:, 0], l[:, 1]
    return .5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def _inside(p, l):
    x, y = l[:, 0], l[:, 1]; x2, y2 = np.roll(x, -1), np.roll(y, -1)
    c = (y > p[1]) != (y2 > p[1])
    if not c.any():
        return False
    return bool((p[0] < x[c] + (p[1] - y[c]) * (x2[c] - x[c]) / (y2[c] - y[c])).sum() % 2)


def orient(L):
    """外の輪を左回り、穴を右回りにそろえる。"""
    out = []
    for i, l in enumerate(L):
        a = area(l)
        if abs(a) < 1e-7:
            continue
        m = (l[0] + l[1]) / 2 + 1e-6 * np.array([-(l[1] - l[0])[1], (l[1] - l[0])[0]]) / max(np.linalg.norm(l[1] - l[0]), 1e-9) * np.sign(a)
        depth = sum(_inside(m, k) for j, k in enumerate(L) if j != i)
        out.append(l if (a > 0) == (depth % 2 == 0) else l[::-1])
    return out


def pieces(tris):
    """つながった形ごとの番号（頂点を 0.01 mm でまとめる）。1 つの部材に別々の形が入っているとき、別々に判定する。"""
    _, v = np.unique(np.round(tris.reshape(-1, 3), 5), axis=0, return_inverse=True)
    v = v.ravel().reshape(-1, 3)
    p = np.arange(v.max() + 1)
    while True:
        m = p[v].min(1)
        q = p.copy()
        for k in range(3):
            np.minimum.at(q, p[v[:, k]], m)
        q = np.minimum(q, q[q]); q = q[q]
        if (q == p).all():
            break
        p = q
    return np.unique(p[v[:, 0]], return_inverse=True)[1].ravel()


def section(parts_tris, n, d):
    """部材（と、その中のつながった形）ごとの三角形の並び → 塗る三角形 (k,3,3)＋符号、閉じない部材の線、切り口の面積（m²）と部材ごとの結果。"""
    n, u, v = basis(n)
    F, G, O, rep = [], [], [], []
    for i, t in parts_tris:
        s = segments(t, n, d)
        if not len(s):
            continue
        s2 = np.stack([s @ u, s @ v], -1)
        L, bad = loops(s2)
        L = orient(L)
        if len(bad):          # 一部でも閉じない部材は塗らない（まちがった塗りを出さない）
            rep.append((i, False, 0.0))
            O.append(s)
            continue
        A = 0.0
        for l in L:
            A += area(l)
            k = len(l)
            f = np.stack([np.repeat(l[:1], k - 2, 0), l[1:-1], l[2:]], 1)
            x = f[:, 1] - f[:, 0]; y = f[:, 2] - f[:, 0]
            F.append(f); G.append(np.sign(x[:, 0] * y[:, 1] - x[:, 1] * y[:, 0]))
        rep.append((i, True, A))
    to3 = lambda p: p[..., :1] * u + p[..., 1:] * v + n * d
    return (to3(np.concatenate(F)) if F else np.zeros((0, 3, 3)), np.concatenate(G) if G else np.zeros(0),
            np.concatenate(O) if O else np.zeros((0, 2, 3)), rep)

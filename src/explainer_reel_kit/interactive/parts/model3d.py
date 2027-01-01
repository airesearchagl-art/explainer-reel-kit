# -*- coding: utf-8 -*-
"""3D の部品: model3d（SketchUp などの GLB を、断面・分解・組み上がりで見せる）。

    - type: model3d
      src: house.glb                       # scenes/assets/ の GLB。決め方は house.3d.yaml（無くてもよい）
      moves:
        - {move: cut, at: 外して, from: 南, depth: 3300}
        - {move: lift, sentence: 2, sec: 2.2}
        - {move: assemble, sentence: 1, stages: [{stage: 躯体, at: 柱と梁}, {stage: 外装, at: 外装}]}
      labels:
        - {text: 吹抜け, at: 吹抜けを, point: [15000, 3300, 8600]}

きっかけ（at・sentence・delay・until）は、キットのほかの部品と同じ。秒は書かない。
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from .. import engine
from ..spec import CUE_PROPS, SpecError
from .base import ITEM_CUE, UNTIL, Part

try:   # 任意の依存（pip install -e ".[model3d]"）。無くても、ほかの部品は動く
    import moderngl  # noqa: F401
    import numpy as np

    from ..model3d import glb, rules, view
    MISSING = None
except ImportError as e:
    np = glb = rules = view = None
    MISSING = e.name

LABEL_ROW = 34
FROM = {"南": (0, 1, 0), "北": (0, -1, 0), "西": (1, 0, 0), "東": (-1, 0, 0), "上": (0, 0, -1)}
VIEW = {"南": (-90, 4), "北": (90, 4), "西": (180, 4), "東": (0, 4), "上": (-90, 89.9)}
DEFAULT_LABEL = "説明用再構成図"
CHIP_ON, CHIP_DONE, CHIP_OFF = "#d65c28", "#1e2a3e", "#cfcdc6"

VIEW_SCHEMA = {"type": "object", "additionalProperties": False, "description": "見る向き。az: 方位（度。-90 が南から）、el: 見下ろす角度、fov: 小さいほど平行投影、zoom: 1 より大きいと寄る",
               "properties": {"az": {"type": "number"}, "el": {"type": "number", "minimum": -89, "maximum": 90}, "fov": {"type": "number", "minimum": 1, "maximum": 80}, "zoom": {"type": "number", "minimum": 0.2, "maximum": 10}}}

_models: dict = {}
_live: dict = {}


def ease(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * x * (x * (6 * x - 15) + 10)


def out(x):
    return 1 - (1 - np.clip(x, 0, 1)) ** 3


def load_model(path: Path):
    side = path.with_suffix(".3d.yaml")
    key = (str(path), path.stat().st_mtime_ns, side.stat().st_mtime_ns if side.is_file() else 0)
    if key not in _models:
        r = rules.read_rules(side) if side.is_file() else {}
        while len(_models) > 3:
            _models.pop(next(iter(_models)))
        _models[key] = rules.split(rules.apply(glb.load(path, scale=float(r.get("scale", 1.0))), r))
    return _models[key]


class Model3D(Part):
    TYPE = "model3d"
    TITLE = "3D の建物"
    DOC = "SketchUp などの GLB を、断面でひらく（cut）・階ごとに持ち上げる（lift）・組み上がる順に見せる（assemble）。画像の右下に来歴ラベルを必ず出す"
    SCHEMA = {
        "src": {"type": "string", "minLength": 1, "description": "GLB（scenes/assets/ の中）"},
        "label": {"enum": ["説明用再構成図", "途中成果"], "description": "来歴ラベル（既定 説明用再構成図）"},
        "view": VIEW_SCHEMA,
        "chips": {"type": "boolean", "description": "組み上がりの段階の札を出す（既定 true）"},
        "moves": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["move"], "properties": dict(
            CUE_PROPS, until=UNTIL, move={"enum": ["cut", "lift", "assemble"]},
            sec={"type": "number", "exclusiveMinimum": 0, "maximum": 30, "description": "動く長さ（秒。既定 cut 2.6・lift 2.2・assemble は段階ごとに 1.4）"},
            view=VIEW_SCHEMA, depth={"type": "number", "description": "cut: 外面から何 mm 入った所で切るか"},
            gap={"type": "number", "minimum": 0, "description": "lift: 階と階の間（mm）"},
            stages={"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["stage"], "properties": dict(CUE_PROPS, stage={"type": "string"})}},
            color={"type": "object", "additionalProperties": False, "properties": dict(CUE_PROPS), "description": "assemble: 白から色に変わるきっかけ（無ければ組み上がった後）"},
            **{"from": {"enum": list(FROM), "description": "cut: どちらから切るか（SketchUp の緑の軸の向きを北とする）"}})}},
        "labels": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["text"], "properties": dict(
            ITEM_CUE, text={"type": "string", "minLength": 1}, part={"type": "string", "description": "部材の名前（一部でよい）"}, floor={"type": "string", "description": "階（1F・RF など）"},
            point={"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3, "description": "モデルの中の位置（mm）"},
            place={"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2, "description": "文字を置く画面の位置（px）。無ければ左右に並べる"})}},
    }
    REQUIRED = ("src",)
    HEIGHT = 740
    ITEMS = None

    # ---------------------------------------------------------------- 組み立て
    def build(self):
        if MISSING:
            raise SpecError(f'{self.ctx.where}: 3D の部品には {MISSING} が要ります。キットのフォルダで python -m pip install -e ".[model3d]"')
        if not glb.inside_name(self.spec["src"]):          # パスを開く前に、文字だけで見る
            raise SpecError(f"{self.ctx.where}: モデルは場面のフォルダの assets/ に置き、その中の名前を書いてください: {self.spec['src']}")
        if self.x < 0 or self.y < 0 or self.x + self.w > engine.canvas().w or self.w < 160 or self.h < LABEL_ROW + 90:
            raise SpecError(f"{self.ctx.where}: 枠は画面の中に、幅 160・高さ {LABEL_ROW + 90} 以上で置いてください（来歴ラベルまで見えるように）: {list(self.ctx.box)}")
        try:
            self.path = engine.asset_path(self.spec["src"])
            if not any(Path(d).resolve() in self.path.resolve().parents for d in engine.ASSET_DIRS):   # 外に置くと、直しても古い区間が使い回される
                raise SpecError(f"{self.ctx.where}: モデルは場面のフォルダの assets/ に置いてください: {self.spec['src']}")
            self.m = load_model(self.path)
        except glb.ModelError as e:
            raise SpecError(f"{self.ctx.where}: {e}") from e
        self.notes = [f"{self.ctx.where}: {self.path.name}: {w}" for w in self.m.warnings]
        self.bw, self.bh = int(self.w), int(self.h) - LABEL_ROW
        self.asp = self.bw / self.bh
        P = self.m.parts
        self.lo, self.hi = np.array([p.lo for p in P]), np.array([p.hi for p in P])
        self.solid = np.array([not p.fixed for p in P])
        self.whole = np.array([p.whole for p in P])
        self.blo, self.bhi = self.lo[self.solid].min(0), self.hi[self.solid].max(0)
        fl = {f: i for i, f in enumerate(self.m.floors)}
        self.level = np.array([0 if p.fixed else fl.get(p.floor, 0) for p in P])
        if "1F" in fl:
            self.level = np.maximum(self.level - fl["1F"], 0) if not any(f.startswith("B") for f in fl) else self.level
        n = max(1, int(self.level.max()))
        self.storey = (self.bhi[2] - self.blo[2]) / (n + (0 if n == 1 and len(fl) < 2 else 0))
        self.moves = [self._move(i, mv) for i, mv in enumerate(self.spec.get("moves") or [])]
        self.moves.sort(key=lambda v: v["t"])
        self.home = self._cam(self.spec.get("view") or {}, dict(az=-60, el=32, fov=2), np.zeros((len(P), 3)))
        for v in self.moves:
            v["cam"] = self._cam(v["spec"].get("view") or self.spec.get("view") if v["kind"] == "assemble" else v["spec"].get("view") or {}, v["cam0"], v["off"], (v["n"], v["d1"]) if v["kind"] == "cut" else None)
        self.labels = [self._label(i, it) for i, it in enumerate(self.spec.get("labels") or [])]
        self._place_labels()
        self.uid = f"{self.path.name}:{self.ctx.sid}:{id(self)}"
        _live[self.uid] = self

    def preflight(self):
        """描く前（erkit make では音声の合成の前）に、この PC で 3D を描けるかを確かめる。"""
        try:
            view.check_gl()
        except glb.ModelError as e:
            raise SpecError(f"{self.ctx.where}: {e}") from e

    def _move(self, i, mv):
        w = f".moves[{i}]"
        c = self.ctx.cue(mv, w)
        v = dict(kind=mv["move"], spec=mv, cue=c, t=c.t, t1=self.ctx.cue(mv["until"], w + ".until").t if "until" in mv else None, off=np.zeros((len(self.m.parts), 3)))
        allow = {"cut": {"from", "depth"}, "lift": {"gap"}, "assemble": {"stages", "color"}}
        wrong = {"from", "depth", "gap", "stages", "color"} & set(mv) - allow[v["kind"]]
        if wrong:
            raise SpecError(f"{self.ctx.where}{w}: {', '.join(sorted(wrong))} は move: {v['kind']} では使えません")
        sp = self.speed
        if v["kind"] == "cut":
            side = mv.get("from", "南"); n = np.array(FROM[side], float)
            a = [float(self.blo @ n), float(self.bhi @ n)]; lo, hi = min(a), max(a)
            dep = mv["depth"] / 1000 if "depth" in mv else (hi - lo) * (.3 if side != "上" else .45)
            if not 0 < dep < hi - lo:
                raise SpecError(f"{self.ctx.where}{w}: depth は 0〜{(hi - lo) * 1000:,.0f}（mm）の間で書きます")
            v.update(n=n, d0=lo - .02 * (hi - lo) - .05, d1=lo + dep, sec=mv.get("sec", 2.6) / sp, cam0=dict(az=VIEW[side][0], el=VIEW[side][1], fov=26 if side != "上" else 8))
        elif v["kind"] == "lift":
            if len(self.m.floors) < 2:
                raise SpecError(f"{self.ctx.where}{w}: 階が 2 つ以上見つかりません（見つかった階: {'、'.join(self.m.floors) or 'なし'}）。グループの名前に 1F などを入れるか、{self.path.stem}.3d.yaml の floors に高さを書いてください")
            z = [np.median(self.lo[(self.level == k) & self.solid, 2]) for k in range(int(self.level.max()) + 1) if ((self.level == k) & self.solid).any()]
            g = mv["gap"] / 1000 if "gap" in mv else 1.5 * float(np.median(np.diff(z)) if len(z) > 1 else 3.5)
            v["off"][:, 2] = self.level * g
            v.update(sec=mv.get("sec", 2.2) / sp, cam0=dict(az=-60, el=26, fov=2))
        else:
            v.update(self._assemble(mv, w, c.t), cam0=dict(az=-60, el=32, fov=2))
        return v

    def _assemble(self, mv, w, t0):
        S = self.m.stages; sec = mv.get("sec", 1.4) / self.speed
        cues, t = {}, t0
        given = {}
        for j, st in enumerate(mv.get("stages") or []):
            if st["stage"] not in S:
                raise SpecError(f"{self.ctx.where}{w}.stages[{j}]: 種類「{st['stage']}」の部材がありません（あるもの: {'、'.join(S)}）")
            given[st["stage"]] = self.ctx.cue(st, f"{w}.stages[{j}]")
        order = [s["stage"] for s in mv.get("stages") or []]
        order = order + [s for s in S if s not in order] if order else list(S)
        for s in order:
            if s in given:
                t = given[s].t
            cues[s] = t
            t = t + sec
        rnd = np.random.RandomState(7).rand(len(self.m.parts))
        a = np.zeros(len(rnd))
        for s in S:
            k = np.flatnonzero([p.stage == s for p in self.m.parts])
            lv = self.level[k]; u = np.unique(lv, return_inverse=True)[1].ravel(); m = u.max() + 1
            x = (self.lo[k, 0] - self.blo[0]) / max(1e-6, self.bhi[0] - self.blo[0])
            beam = np.array(["梁" in p.name or "スラブ" in p.name or "床" in p.name or "beam" in p.name.lower() for p in (self.m.parts[i] for i in k)])
            a[k] = (u + .45 * np.clip(x, 0, 1) * .7 + .2 * rnd[k] + .3 * beam) / m * .62        # 段階の中の始まり 0..0.62
        self.idx = np.array([S.index(p.stage) for p in self.m.parts])
        cc = self.ctx.cue(mv["color"], w + ".color").t if "color" in mv else max(cues.values()) + sec + .2
        return dict(sec=sec, stage_t=[cues[s] for s in S], start=a, color_t=cc, gcues=list(given.values()))

    def _cam(self, view_, base, off, plane=None):
        v = {**base, **(view_ or {})}
        k = self.solid
        lo, hi = (self.lo + off)[k], (self.hi + off)[k]
        C = np.array([np.where(b, hi, lo) for b in ((0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0), (0, 0, 1), (1, 0, 1), (0, 1, 1), (1, 1, 1))]).reshape(-1, 3)
        C = C[np.unique(np.r_[C.argmin(0), C.argmax(0), np.arange(0, len(C), max(1, len(C) // 4000))])]
        if plane is not None:      # 切って残る側だけを枠に収める
            C = C + np.maximum(plane[1] - C @ plane[0], 0)[:, None] * plane[0]
        tgt = (lo.min(0) + hi.max(0)) / 2; vh = float(np.linalg.norm(hi.max(0) - lo.min(0)))
        R = vh * 3
        for _ in range(6):
            cam = view.Cam(tgt, v["az"], v["el"], vh, v["fov"], self.asp, R)
            q = cam.ndc(C); a, b = q.min(0), q.max(0)
            up = np.cross(cam.dir, _right(cam.dir, v["az"]))
            tgt = tgt + _right(cam.dir, v["az"]) * (a[0] + b[0]) / 2 * vh / 2 * self.asp + up * (a[1] + b[1]) / 2 * vh / 2
            vh *= max((b[0] - a[0]) / 2 / .86, (b[1] - a[1]) / 2 / .84)
        return dict(tgt=tgt, az=v["az"], el=v["el"], vh=vh / v.get("zoom", 1.0), fov=v["fov"])

    # ---------------------------------------------------------------- 時刻 → 状態
    def progress(self, t):
        """動きごとの進み（丸めた数）。同じなら同じ絵なので、止まっている間は描き直さない。"""
        r = []
        for v in self.moves:
            if v["kind"] == "assemble":
                r += [round(min(1.0, max(0.0, (t - s) / v["sec"])), 4) for s in v["stage_t"]] + [round(ease((t - v["color_t"]) / 1.0), 3), round(ease((t - v["t"]) / 1.6), 4)]
            else:
                p = ease((t - v["t"]) / v["sec"])
                if v["t1"] is not None:
                    p *= 1 - ease((t - v["t1"]) / v["sec"])
                r.append(round(p, 4))
        return tuple(r)

    def state(self, pr):
        n = len(self.m.parts); off, al, gr = np.zeros((n, 3)), np.ones(n), np.ones(n); plane, warm = None, 1.0
        cam = dict(self.home); k = 0
        for v in self.moves:
            if v["kind"] == "assemble":
                S = len(v["stage_t"]); q = np.array(pr[k:k + S])[self.idx]; warm = min(warm, pr[k + S]) if pr[k + S] < 1 else warm; cp = pr[k + S + 1]; k += S + 2
                u = out((q - v["start"]) / .38); w = 1 - u
                for i, p in enumerate(self.m.parts):
                    if u[i] >= 1: continue
                    if u[i] <= 0: al[i] = 0; continue
                    if "柱" in p.name or "column" in p.name.lower() or p.stage == "外構": gr[i] = max(u[i], .02)
                    elif p.stage == "外装":
                        c = (self.lo[i] + self.hi[i]) / 2; e = np.minimum(abs(c - self.blo), abs(self.bhi - c))[:2]; a = int(e.argmin())
                        off[i, a] += (1 if c[a] > (self.blo[a] + self.bhi[a]) / 2 else -1) * w[i] * 4
                    elif p.stage == "基礎": off[i, 2] -= w[i] * 1.5
                    else: off[i, 2] += w[i] * 3.5
            else:
                p = pr[k]; cp = p; k += 1
                if v["kind"] == "cut" and p > 0:
                    d = v["d0"] + (v["d1"] - v["d0"]) * ease(min(1, max(0, p * 1.15 - .15))); plane = (v["n"], d)
                    s = ((self.lo + self.hi) / 2) @ v["n"]                 # 手前の樹木・人物は、切らずに薄くして消す
                    w = np.where(s < v["d0"], 1 - ease(p / .25), np.clip((s - d) / .8 + 1, 0, 1))
                    al = np.where(self.whole & (s < v["d1"]), al * w, al)
                if v["kind"] == "lift": off = off + v["off"] * p
            if cp > 0:
                b = v["cam"]; daz = (b["az"] - cam["az"] + 180) % 360 - 180
                cam = dict(tgt=cam["tgt"] + (b["tgt"] - cam["tgt"]) * cp, az=cam["az"] + daz * cp, el=cam["el"] + (b["el"] - cam["el"]) * cp, fov=cam["fov"] + (b["fov"] - cam["fov"]) * cp, vh=float(np.exp(np.log(cam["vh"]) * (1 - cp) + np.log(b["vh"]) * cp)))
        size = float(np.linalg.norm((self.hi + off)[self.solid].max(0) - self.blo))
        return dict(off=off, al=al, gr=gr, plane=plane, warm=warm, cam=view.Cam(cam["tgt"], cam["az"], cam["el"], cam["vh"], cam["fov"], self.asp, max(size * 2, 60)))

    def render(self, pr) -> Image.Image:
        if getattr(self, "_view", None) is None:
            key = (id(self.m), self.bw, self.bh)
            try:
                self._view = _views.get(key) or view.View(self.m, self.bw, self.bh)
            except glb.ModelError as e:
                raise SpecError(f"{self.ctx.where}: {e}") from e
            _views[key] = self._view
        s = self.state(pr)
        a = self._view.frame(s["cam"], offset=s["off"], alpha=s["al"], grow=s["gr"], plane=s["plane"], warm=s["warm"], sun=(-.35, -.55, .85) if s["plane"] is not None else (-.4, -.65, .85), expo=1.3 if s["plane"] is not None else 1.15)
        im = Image.fromarray(a.copy()).convert("RGBA")
        k = Image.new("L", (self.bw * 2, self.bh * 2), 0); ImageDraw.Draw(k).rounded_rectangle((0, 0, self.bw * 2 - 1, self.bh * 2 - 1), 28, fill=255)
        im.putalpha(k.resize((self.bw, self.bh), Image.LANCZOS))
        return im

    # ---------------------------------------------------------------- 引き出し線の文字
    def _label(self, i, it):
        w = f".labels[{i}]"; c = self.ctx.cue(it, w); end = self.ctx.cue(it["until"], w + ".until").t if "until" in it else None
        if sum(k in it for k in ("part", "floor", "point")) != 1:
            raise SpecError(f"{self.ctx.where}{w}: part・floor・point のどれか 1 つで、指す所を書きます")
        idx = None
        if "point" in it:
            pt = np.array(it["point"], float) / 1000
        else:
            key, val = ("part", it["part"]) if "part" in it else ("floor", it["floor"])
            hit = [k for k, p in enumerate(self.m.parts) if (val in "/".join(p.path) if key == "part" else p.floor == val) and (self.solid[k] or key == "part")]
            if not hit:
                raise SpecError(f"{self.ctx.where}{w}: {'部材' if key == 'part' else '階'}「{val}」がモデルにありません" + (f"（階: {'、'.join(self.m.floors)}）" if key == "floor" else ""))
            idx = hit[len(hit) // 2]
            if key == "floor":
                lo, hi = self.lo[hit].min(0), self.hi[hit].max(0); pt = np.array([hi[0], lo[1], np.median(self.lo[hit, 2])])
            else:
                pt = (self.lo[idx] + self.hi[idx]) / 2
        return dict(spec=it, cue=c, end=end, pt=pt, idx=idx, text=it["text"])

    def screen(self, st, L):
        q = st["cam"].ndc([L["pt"] + (st["off"][L["idx"]] if L["idx"] is not None else 0)])[0]
        return self.x + (q[0] + 1) / 2 * self.bw, self.y + (1 - q[1]) / 2 * self.bh

    def _place_labels(self):
        """文字の位置は、出そろった時の絵で決めて動かさない。左右の端に、重ならないように縦に並べる。"""
        side = {0: [], 1: []}
        for L in self.labels:
            st = self.state(self.progress(L["cue"].t + 3.5)); x, y = self.screen(st, L)
            wd = engine.tw(L["text"], "B", 28) + 40
            if wd > self.w * .4: raise SpecError(f"{self.ctx.where}: 引き出し線の文字が長すぎます: {L['text']}")
            L["wd"] = wd
            if "place" in L["spec"]: L["at"] = tuple(L["spec"]["place"]); continue
            side[int(x > self.x + self.w / 2)].append((y, L))
        for k, v in side.items():
            v.sort(key=lambda a: a[0]); last = self.y + 20
            for y, L in v:
                y = max(last, min(self.y + self.bh - 60 - 64 * (len(v) - v.index((y, L)) - 1), y - 26)); last = y + 64
                L["at"] = (self.x + self.bw - 24 - L["wd"] / 2 if k else self.x + 24 + L["wd"] / 2, y + 26)

    # ---------------------------------------------------------------- 描く
    def cue_points(self):
        pts = [(self.cue, self.cue.t + .4)]
        for v in self.moves:
            pts.append((v["cue"], (max(v["stage_t"]) if v["kind"] == "assemble" else v["t"]) + v["sec"]))
            pts += [(c, c.t + v["sec"]) for c in v.get("gcues", [])]
        return pts + [(L["cue"], L["cue"].t + .6) for L in self.labels]

    def draw(self, f, t):
        a = min(1.0, max(0.0, (t - self.cue.t) / .4)) * self.alive(t)
        if a <= 0: return
        pr = self.progress(t)
        f.fn("model3d", self.x, self.y, self.uid, pr, a=a)
        self._chips(f, t, a)
        st = None
        for L in self.labels:
            k = min(1.0, max(0.0, (t - L["cue"].t) / .5)); k = k if L["end"] is None else min(k, 1 - min(1.0, max(0.0, (t - L["end"]) / .3)))
            if k <= 0: continue
            st = st or self.state(pr); x, y = self.screen(st, L); tx, ty = L["at"]
            x, y = max(self.x + 6, min(self.x + self.bw - 6, x)), max(self.y + 6, min(self.y + self.bh - 6, y))
            f.path([(x, y), (tx, ty)], color=CHIP_ON, width=3, prog=ease(k), a=a)
            f.circ(x, y, 12, fill=CHIP_ON, a=a * min(1, k * 3))
            q = a * max(0.0, min(1.0, k * 2 - 1))
            f.rr(tx - L["wd"] / 2, ty - 26, L["wd"], 52, r=26, fill=CHIP_ON, a=q); f.text(L["text"], tx, ty - 14, size=28, w="B", color="#ffffff", anchor="c", a=q)
        tall = engine.canvas().tall   # 縦長は左寄せ（右の端は投稿のアプリのボタンが重なる）
        f.text(self.spec.get("label", DEFAULT_LABEL), self.x + (0 if tall else self.bw), self.y + self.bh + 8, size=24,
               color=engine.TEXT2, anchor="l" if tall else "r")

    def _chips(self, f, t, a):
        for v in self.moves:
            if v["kind"] != "assemble" or not self.spec.get("chips", True) or t < v["t"]: continue
            S = sorted(zip(v["stage_t"], self.m.stages)); x = self.x + 20; y = self.y + self.bh - 66
            now = sum(t >= s for s, _ in S) - 1
            for i, (s, n) in enumerate(S):
                w = engine.tw(n, "B", 24) + 34; on = i == now and t < v["color_t"]
                f.rr(x, y, w, 46, r=23, fill=CHIP_ON if on else CHIP_DONE if i <= now else CHIP_OFF, a=a); f.text(n, x + w / 2, y + 10, size=24, w="B", color="#ffffff" if i <= now else "#70757c", anchor="c", a=a); x += w + 10


def _right(d, az):
    a = np.radians(az); return np.array([-np.sin(a), np.cos(a), 0.0])


_views: dict = {}


def _make(uid, pr):
    """engine.FN。3D の絵は 1 枚が大きいので、同じ部品の前の絵はためずに捨てる（キットのためおきは 900 枚まで残すため）。"""
    for k in [k for k in engine._cache if k[0] == "fn" and k[1] == "model3d" and k[2] == uid]:
        engine._cache.pop(k)
    return _live[uid].render(pr)


engine.FN["model3d"] = _make
PARTS = [Model3D]

# -*- coding: utf-8 -*-
"""ModernGL で 1 枚ずつ描く。形は 1 度だけ GPU に送り、部材ごとの状態（ずらし・濃さ・伸び）だけを毎回書きかえる。"""
from __future__ import annotations

import functools
import math
import os
import subprocess
import sys

import numpy as np

from . import cut as cutmod
from .glb import ModelError

TW = 1024   # 部材の状態を入れる表の幅

HEAD = '''#version 330
uniform sampler2D st; uniform mat4 VP;
vec4 S(int i,int k){ return texelFetch(st,ivec2(i%1024,(i/1024)*2+k),0); }
'''
VS = HEAD + '''in vec3 p; in vec3 n; in vec4 col; in float pid;
out vec3 wp; out vec3 nn; out vec4 c; flat out vec3 m;
void main(){ int i=int(pid+.5); vec4 a=S(i,0),b=S(i,1); vec3 q=p; q.z=b.y+(p.z-b.y)*b.x; wp=q+a.xyz; nn=n; c=vec4(col.rgb,col.a*a.w); m=vec3(fract(float(i)*.61803)*.9+.05,b.z,b.w); gl_Position=a.w<.004?vec4(2.,2.,2.,1.):VP*vec4(wp,1.); }'''
CLIP = 'if(m.y>.5 && dot(wp,pl.xyz)-pl.w<0.) discard;'
FS_SH = '#version 330\nin vec3 wp; in vec3 nn; in vec4 c; flat in vec3 m; uniform vec4 pl; void main(){ ' + CLIP + ' if(c.a<.6) discard; }'
FS = '''#version 330
in vec3 wp; in vec3 nn; in vec4 c; flat in vec3 m;
uniform vec4 pl; uniform vec3 sun,eye,paper; uniform mat4 SVP; uniform sampler2DShadow sh; uniform float warm,shk,expo,bias; uniform int pass_;
layout(location=0) out vec4 o0; layout(location=1) out vec4 o1;
float shadow(vec3 n){ vec4 q=SVP*vec4(wp+n*bias,1.); vec3 u=q.xyz/q.w*.5+.5; if(u.x<0.||u.y<0.||u.x>1.||u.y>1.||u.z>1.) return 1.;
 float s=0.; float d=1./3072.; for(int i=-1;i<=1;i++)for(int j=-1;j<=1;j++) s+=texture(sh,vec3(u.xy+vec2(i,j)*d*1.2,u.z-.0012)); return s/9.; }
void main(){ ''' + CLIP + '''
 if((c.a<.985)!=(pass_==1)) discard;
 vec3 n=normalize(nn); if(dot(n,eye-wp)<0.) n=-n; float s=shadow(n);
 if(m.z>.5){ o0=vec4(paper*(1.-shk*(1.-s)*vec3(1.,.9,.74)),1.); o1=vec4(0.,0.,1.,0.)*.5+vec4(.5,.5,.5,0.); return; }
 float nl=max(dot(n,sun),0.)*s, up=n.z*.5+.5;
 vec3 white=vec3(.985,.985,.98)*(.70+.12*up+.22*nl)*mix(vec3(.93,.965,1.),vec3(1.),nl);
 vec3 lit=c.rgb*(vec3(.60,.61,.64)*(.62+.45*up)+vec3(1.0,.93,.82)*nl*.72)*expo;
 o0=vec4(mix(white,lit,warm),c.a); o1=vec4(n*.5+.5,m.x); }'''
VM = '#version 330\nin vec3 p; in float g; uniform mat4 VP; flat out float k; void main(){ k=g; gl_Position=VP*vec4(p,1.); }'
FM = '#version 330\nflat in float k; out float o; void main(){ o=k; }'
VC = '#version 330\nin vec3 p; uniform mat4 VP; void main(){ gl_Position=VP*vec4(p,1.); }'
FC = '''#version 330
uniform sampler2D mk; uniform vec3 poche,nrm; layout(location=0) out vec4 o0; layout(location=1) out vec4 o1;
void main(){ if(abs(texelFetch(mk,ivec2(gl_FragCoord.xy),0).r)<.5) discard; o0=vec4(poche,1.); o1=vec4(nrm*.5+.5,.99); }'''
VQ = '#version 330\nin vec2 p; out vec2 uv; void main(){ uv=p*.5+.5; gl_Position=vec4(p,0.,1.);}'
POST = '''#version 330
in vec2 uv; out vec4 o; uniform sampler2D c0,c1,dz; uniform vec2 px; uniform float lw,ink,zn,zf,ao,orad; uniform vec3 inkc;
float h21(vec2 p){ p=fract(p*vec2(123.34,456.21)); p+=dot(p,p+45.32); return fract(p.x*p.y);}
float lz(vec2 u){ float d=texture(dz,u).r*2.-1.; return 2.*zn*zf/(zf+zn-d*(zf-zn)); }
float edge(vec2 u,float w){ vec4 a=texture(c1,u); float e=0.; vec2 d[4]=vec2[4](vec2(1,0),vec2(0,1),vec2(.7,.7),vec2(.7,-.7));
 for(int i=0;i<4;i++){ vec4 p=texture(c1,u+d[i]*px*w),q=texture(c1,u-d[i]*px*w);
  e=max(e,max(step(.0015,abs(p.a-a.a)),step(.0015,abs(q.a-a.a)))); e=max(e,max(step(.25,length(p.rgb-a.rgb)),step(.25,length(q.rgb-a.rgb)))); } return e; }
void main(){ vec2 u=uv; vec3 col=texture(c0,u).rgb; vec4 g=texture(c1,u);
 if(ao>0. && g.a>.0005){ float z0=lz(u),s=0.; for(int i=0;i<6;i++){ float an=float(i)*2.399+h21(u*900.)*1.2; float r=(float(i)+1.)/6.; vec2 v=vec2(cos(an),sin(an))*r*26.*px; float dd=(z0-(lz(u+v)+lz(u-v))*.5)/orad; s+=smoothstep(.02,.4,dd)*(1.-smoothstep(1.2,3.,dd)); } col*=1.-ao*s/6.; }
 col=mix(col,inkc,edge(u,lw)*ink); o=vec4(col,1.); }'''
LV = '#version 330\nin vec2 p; in vec4 c; out vec4 k; void main(){ k=c; gl_Position=vec4(p,0.,1.);}'
LF = '#version 330\nin vec4 k; out vec4 o; void main(){ o=k; }'
DN = '#version 330\nin vec2 uv; out vec4 o; uniform sampler2D t; uniform vec2 px; void main(){ o=(texture(t,uv+px*vec2(-.5,-.5))+texture(t,uv+px*vec2(.5,-.5))+texture(t,uv+px*vec2(-.5,.5))+texture(t,uv+px*vec2(.5,.5)))*.25; }'

INK = (.16, .27, .46)
PAPER = (.957, .945, .918)
POCHE = (.13, .16, .21)


def norm(v): v = np.asarray(v, float); return v / np.linalg.norm(v)


def look(eye, tgt, up=(0, 0, 1)):
    f = norm(np.subtract(tgt, eye)); s = np.cross(f, up)
    s = norm(s) if np.linalg.norm(s) > 1e-6 else np.array([1., 0, 0]); u = np.cross(s, f)
    M = np.eye(4); M[0, :3], M[1, :3], M[2, :3] = s, u, -f; M[:3, 3] = -M[:3, :3] @ np.asarray(eye, float); return M


class Cam:
    """tgt を高さ vh（m）で写す。fov を小さくすると平行投影（アクソメ）に近づく。R は前後に写す範囲。"""

    def __init__(s, tgt, az, el, vh, fov, asp, R):
        d = vh / 2 / math.tan(math.radians(fov) / 2); a, e = math.radians(az), math.radians(el)
        s.dir = np.array([math.cos(e) * math.cos(a), math.cos(e) * math.sin(a), math.sin(e)])
        s.eye = np.asarray(tgt, float) + s.dir * d; s.zn = max(d - R, .03 * d); s.zf = d + R; s.asp = asp
        up = (-math.sin(e) * math.cos(a), -math.sin(e) * math.sin(a), math.cos(e))
        f = 1 / math.tan(math.radians(fov) / 2); P = np.zeros((4, 4)); P[0, 0], P[1, 1] = f / asp, f
        P[2, 2], P[2, 3], P[3, 2] = (s.zf + s.zn) / (s.zn - s.zf), 2 * s.zf * s.zn / (s.zn - s.zf), -1
        s.VP = P @ look(s.eye, tgt, up)

    def ndc(s, pts):
        p = np.atleast_2d(np.asarray(pts, float)); q = np.c_[p, np.ones(len(p))] @ s.VP.T
        return q[:, :2] / q[:, 3:4]


def new_context():
    """画面を使わない描画の場。使えない PC では、理由を添えて ModelError。"""
    import moderngl
    try:
        g = moderngl.create_standalone_context() if os.name == "nt" else moderngl.create_standalone_context(backend="egl")
    except Exception:
        try:
            g = moderngl.create_standalone_context()
        except Exception as e:
            raise ModelError(f"3D を描けません。OpenGL 3.3 が使える画面用の装置とドライバが要ります（{e}）") from e
    return g


@functools.lru_cache(None)
def check_gl() -> str:
    """この PC で描けるかを 1 度だけ確かめる（音声の合成の前に止めるため）。描く装置の名前を返す。

    別のプロセスで試す。ここで描画の場を作ると、Linux では、区間を並列に描く子のプロセス（fork）が止まったままになるため。
    """
    code = "from explainer_reel_kit.interactive.model3d import view\ntry: print(view.new_context().info.get('GL_RENDERER', ''))\nexcept view.ModelError as e: print(e); raise SystemExit(3)"
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p), "PYTHONUTF8": "1"}
    try:
        r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ModelError(f"3D を描けるかを確かめられません（{type(e).__name__}）") from e
    text = (r.stdout.strip() or r.stderr.strip()).splitlines()
    if r.returncode:
        raise ModelError(text[-1] if text else f"3D を描けません（終了コード {r.returncode}）")
    return text[-1] if text else ""


class View:
    """モデル 1 つと、描く大きさ 1 つの組。frame() が RGB の配列を返す。

    組ごとに描画の場を持つ。場は 1 つずつしか使えないので、作る・描くの間だけ自分の場に切り替える（with s.g）。
    """

    def __init__(s, model, w: int, h: int, ss: int = 2):
        import moderngl
        s.mgl = moderngl; s.model = model; s.w, s.h, s.ss = w, h, ss; W, H = w * ss, h * ss; s.W, s.H = W, H
        s.g = new_context()
        with s.g:
            s._setup(model, w, h)

    def _setup(s, model, w, h):
        moderngl, g, W, H = s.mgl, s.g, s.W, s.H
        s.renderer = g.info.get("GL_RENDERER", "")
        P = model.parts; s.n = len(P) + 1                       # 0 番は地面
        s.lo, s.hi = model.lo, model.hi; size = s.hi - s.lo; s.size = float(np.linalg.norm(size))
        solid = [p for p in P if not p.fixed] or P
        s.blo, s.bhi = np.min([p.lo for p in solid], 0), np.max([p.hi for p in solid], 0)
        zg = 0.0 if s.lo[2] < -1e-3 and s.lo[2] > -8 else float(s.lo[2]); s.zg = zg
        k = s.size * 40; q = [(-k, -k), (k, -k), (k, k), (-k, -k), (k, k), (-k, k)]
        c0 = (s.blo + s.bhi) / 2
        rows = [np.array([(c0[0] + x, c0[1] + y, zg - .004 * max(1, s.size / 40), 0, 0, 1, 1, 1, 1, 1, 0) for x, y in q], "f4")]
        s.ranges = [(0, 6)]; at = 6
        for i, p in enumerate(P, 1):
            m = len(p.tris) * 3; a = np.empty((m, 11), "f4"); a[:, :3] = p.tris.reshape(-1, 3); a[:, 3:6] = p.normals.reshape(-1, 3); a[:, 6:10] = np.repeat(p.colors, 3, 0); a[:, 10] = i
            rows.append(a); s.ranges.append((at, m)); at += m
        V = np.concatenate(rows); s.pz = np.r_[zg, [p.lo[2] for p in P]]
        s.ctr = np.r_[[c0], [(p.lo + p.hi) / 2 for p in P]]; s.plo = np.r_[[c0], [p.lo for p in P]]; s.phi = np.r_[[c0], [p.hi for p in P]]
        s.vb = g.buffer(V.tobytes()); tp = V[::3, 10].astype(int); ta = V[::3, 9]; s.tpid, s.talpha = tp, ta
        s.clear_tri = np.flatnonzero(ta < .985)
        s.ib = g.buffer(reserve=max(len(tp), 1) * 12, dynamic=True)
        prog = lambda a, b: g.program(vertex_shader=a, fragment_shader=b)
        s.pg, s.ps, s.pm, s.pc, s.pp, s.pl, s.pd = prog(VS, FS), prog(VS, FS_SH), prog(VM, FM), prog(VC, FC), prog(VQ, POST), prog(LV, LF), prog(VQ, DN)
        L = [(s.vb, "3f 3f 4f 1f", "p", "n", "col", "pid")]
        s.va = g.vertex_array(s.pg, L); s.vt = g.vertex_array(s.pg, L, index_buffer=s.ib)
        s.vs = g.vertex_array(s.ps, [(s.vb, "3f 12x 4f 1f", "p", "col", "pid")] if "n" not in s.ps else L)
        s.st = g.texture((TW, (s.n + TW - 1) // TW * 2), 4, dtype="f4"); s.st.filter = (moderngl.NEAREST,) * 2
        N = (moderngl.NEAREST,) * 2
        s.t0, s.t1 = g.texture((W, H), 4), g.texture((W, H), 4, dtype="f2"); s.t1.filter = N; s.dz = g.depth_texture((W, H)); s.dz.compare_func = ""; s.fb = g.framebuffer([s.t0, s.t1], s.dz)
        s.mk = g.texture((W, H), 1, dtype="f2"); s.mk.filter = N; s.fm = g.framebuffer([s.mk]); s.t2 = g.texture((W, H), 4); s.fp = g.framebuffer([s.t2]); s.fo = g.framebuffer([g.texture((w, h), 4)])
        s.sz = g.depth_texture((3072, 3072)); s.sz.compare_func = "<="; s.sz.repeat_x = s.sz.repeat_y = False; s.fs = g.framebuffer(depth_attachment=s.sz)
        b = g.buffer(np.array([-1, -1, 1, -1, -1, 1, 1, 1], "f4").tobytes()); s.qp, s.qd = g.vertex_array(s.pp, b, "p"), g.vertex_array(s.pd, b, "p")
        s.bg1 = np.tile(np.array([.5, .5, 1., 0.], "f2"), (W * H, 1)).tobytes()
        s._pieces: dict = {}; s._sec: dict = {}; s.last_section: list = []

    @staticmethod
    def _u(p, **k):
        for n, v in k.items():
            if n in p: p[n].value = tuple(np.ravel(v)) if isinstance(v, (np.ndarray, list)) else v

    @staticmethod
    def _m(p, n, M):
        if n in p: p[n].write(np.asarray(M).T.astype("f4").tobytes())

    def _section(s, plane, off, grow, on):
        """切り口。部材のずれが同じなら使い回す。"""
        n, d = np.asarray(plane[0], float), float(plane[1]); u = norm(n)
        idx = []
        for i in range(1, s.n):
            p = s.model.parts[i - 1]
            if p.whole or not on[i] or grow[i] < .999 or (p.colors[:, 3] < .9).all(): continue
            c = np.array([[x, y, z] for x in (s.plo[i, 0], s.phi[i, 0]) for y in (s.plo[i, 1], s.phi[i, 1]) for z in (s.plo[i, 2], s.phi[i, 2])]) + off[i]
            v = c @ u - d
            if v.min() < 0 < v.max(): idx.append(i)
        key = (round(d, 5), tuple(np.round(u, 6)), tuple(idx), np.round(off[idx], 4).tobytes())
        if key in s._sec: return s._sec[key]
        L = []
        for i in idx:
            p = s.model.parts[i - 1]
            if i not in s._pieces:
                k = cutmod.pieces(p.tris); s._pieces[i] = [p.tris[k == j] for j in range(k.max() + 1)]
            for t in s._pieces[i]:
                v = t.reshape(-1, 3) @ u - (d - off[i] @ u)
                if v.min() < 0 < v.max(): L.append((i, t + off[i]))
        r = cutmod.section(L, u, d); s._sec = {key: r}
        return r

    def frame(s, cam: Cam, **k) -> np.ndarray:
        with s.g:
            return s._frame(cam, **k)

    def _frame(s, cam: Cam, *, offset=None, alpha=None, grow=None, plane=None, warm=1.0, sun=(-.4, -.65, .85), ink=.75, lw=1.0, ao=.45, shk=.22, expo=1.15, lines=()) -> np.ndarray:
        """offset (n,3) m・alpha (n,)・grow (n,)（下端から伸びる割合）: 部材の並びの順。plane (法線, 値): 法線の反対側を消して切り口を塗る。"""
        mg, g = s.mgl, s.g; N = s.n; sun = norm(sun)
        off = np.zeros((N, 3)); al = np.ones(N); gr = np.ones(N)
        if offset is not None: off[1:] = offset
        if alpha is not None: al[1:] = alpha
        if grow is not None: gr[1:] = grow
        cutf = np.zeros(N)
        if plane is not None:
            u = norm(plane[0]); d = float(plane[1])
            for i, p in enumerate(s.model.parts, 1):
                cutf[i] = not p.whole      # 樹木・人物は切らない（出す・隠すは alpha で決める）
            pl = (*u, d)
        else: pl = (0, 0, 1, -1e9)
        A = np.zeros((s.st.height, TW, 4), "f4"); i = np.arange(N); A[i // TW * 2, i % TW] = np.c_[off, al]; A[i // TW * 2 + 1, i % TW] = np.c_[gr, s.pz, cutf, i == 0]; s.st.write(A.tobytes())
        vis = al[1:] > .004
        lo = (s.plo + off)[1:][vis].min(0) if vis.any() else s.blo; hi = (s.phi + off)[1:][vis].max(0) if vis.any() else s.bhi
        ctr = (lo + hi) / 2; rad = float(np.linalg.norm(hi - lo)) / 2 * 1.15; DD = rad * 3 + 10; Q = np.eye(4); Q[0, 0] = Q[1, 1] = 1 / rad; Q[2, 2] = -1 / DD; Q[2, 3] = -1.
        SVP = Q @ look(ctr + sun * DD, ctr, (0, 1, 0) if abs(sun[2]) > .95 else (0, 0, 1))
        sec = s._section(plane, off, gr, al > .5) if plane is not None else None; s.last_section = sec[3] if sec else []
        s.st.use(3)
        g.enable(mg.DEPTH_TEST); g.disable(mg.BLEND); s.fs.use(); s.fs.clear(depth=1.); s._m(s.ps, "VP", SVP); s._u(s.ps, st=3, pl=pl); s.vs.render(first=6)
        s.fb.color_mask = ((True,) * 4,) * 2; s.fb.depth_mask = True; s.fb.use(); s.fb.clear(*PAPER, 1.); s.t1.write(s.bg1); p = s.pg; s._m(p, "VP", cam.VP); s._m(p, "SVP", SVP); s.sz.use(0)
        s._u(p, st=3, pl=pl, sun=sun, eye=cam.eye, sh=0, warm=float(warm), shk=shk, paper=PAPER, expo=expo, bias=rad / 700, pass_=0); s.va.render()
        if sec is not None and len(sec[0]):
            F, G = sec[0], sec[1]; b = g.buffer(np.c_[F.reshape(-1, 3), np.repeat(G, 3)].astype("f4").tobytes())
            g.disable(mg.DEPTH_TEST); g.enable(mg.BLEND); g.blend_func = mg.ONE, mg.ONE; s.fm.use(); s.fm.clear(); s._m(s.pm, "VP", cam.VP); g.vertex_array(s.pm, [(b, "3f 1f", "p", "g")]).render(); g.disable(mg.BLEND); g.enable(mg.DEPTH_TEST)
            u, a1, a2 = cutmod.basis(plane[0]); R = s.size * 6 + 50; o = ctr - u * (ctr @ u - pl[3]) - u * 1e-3
            q = np.array([o - a1 * R - a2 * R, o + a1 * R - a2 * R, o - a1 * R + a2 * R, o + a1 * R + a2 * R], "f4"); b2 = g.buffer(q.tobytes())
            s.fb.use(); s.mk.use(4); s._m(s.pc, "VP", cam.VP); s._u(s.pc, mk=4, poche=POCHE, nrm=tuple(-u)); g.vertex_array(s.pc, [(b2, "3f", "p")]).render(mg.TRIANGLE_STRIP); b.release(); b2.release()
        tri = np.arange(len(s.tpid)) if (al[(al > .004)] < .985).any() else s.clear_tri
        if len(tri):
            tri = tri[(al[s.tpid[tri]] > .004) & (s.talpha[tri] * al[s.tpid[tri]] < .985)]
        if len(tri):
            dist = np.linalg.norm(s.ctr + off - cam.eye, axis=1); tri = tri[np.argsort(-dist[s.tpid[tri]], kind="stable")]
            ix = (tri[:, None] * 3 + np.arange(3)).astype("u4").ravel(); s.ib.orphan(); s.ib.write(ix.tobytes())
            g.enable(mg.BLEND); g.blend_func = mg.SRC_ALPHA, mg.ONE_MINUS_SRC_ALPHA; s.fb.use(); s.fb.color_mask = ((True,) * 4, (False,) * 4); s.fb.depth_mask = False; s._u(p, pass_=1); s.vt.render(vertices=len(ix)); s.fb.color_mask = ((True,) * 4,) * 2; s.fb.depth_mask = True
        g.disable(mg.BLEND | mg.DEPTH_TEST); s.fp.use(); s.t0.use(0); s.t1.use(1); s.dz.use(2)
        s._u(s.pp, c0=0, c1=1, dz=2, px=(1 / s.W, 1 / s.H), lw=lw * s.ss / 2 * s.h / 900 + .2, ink=ink, zn=cam.zn, zf=cam.zf, ao=ao, orad=s.size / 30, inkc=INK); s.qp.render(mg.TRIANGLE_STRIP)
        P2 = [(cam.ndc(x), POCHE, 1., 5.) for x in sec[2]] if sec is not None else []
        s._lines(P2 + [(cam.ndc(pts), c, a, w) for pts, c, a, w in lines])
        s.fo.use(); s.t2.use(0); s._u(s.pd, t=0, px=(1 / s.W, 1 / s.H)); s.qd.render(mg.TRIANGLE_STRIP)
        return np.frombuffer(s.fo.read(components=3, alignment=1), "u1").reshape(s.h, s.w, 3)[::-1]

    def _lines(s, L):
        V = []
        for q, rgb, a, w in L:
            q = np.c_[(q[:, 0] + 1) / 2 * s.w, (q[:, 1] + 1) / 2 * s.h]; al = np.broadcast_to(np.asarray(a, float), (len(q),))
            for i in range(len(q) - 1):
                d = q[i + 1] - q[i]; l = np.linalg.norm(d)
                if l < 1e-6: continue
                d /= l; n = np.array([-d[1], d[0]]) * w / 2; e = d * w * .3 * (np.ndim(a) == 0); A, B = q[i] - e, q[i + 1] + e
                for P, x in ((A + n, al[i]), (A - n, al[i]), (B + n, al[i + 1]), (B + n, al[i + 1]), (A - n, al[i]), (B - n, al[i + 1])): V.append((P[0] / s.w * 2 - 1, P[1] / s.h * 2 - 1, *rgb, x))
        if not V: return
        g, mg = s.g, s.mgl; g.enable(mg.BLEND); g.blend_func = mg.SRC_ALPHA, mg.ONE_MINUS_SRC_ALPHA; b = g.buffer(np.array(V, "f4").tobytes()); g.vertex_array(s.pl, [(b, "2f 4f", "p", "c")]).render(); g.disable(mg.BLEND); b.release()

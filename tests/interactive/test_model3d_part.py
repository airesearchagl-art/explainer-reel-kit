# -*- coding: utf-8 -*-
"""キット（コード描画）につないだときの確かめ。"""
import copy
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from interactive_helpers import timeline_doc, write_doc
from reel_helpers import needs_ffmpeg

pytest.importorskip("numpy")
pytest.importorskip("moderngl")
DATA = Path(__file__).resolve().parent / "model3d_data"
from explainer_reel_kit.interactive import engine, render, scenes, spec  # noqa: E402
from explainer_reel_kit.interactive.timeline import Timeline  # noqa: E402
sys.path.insert(0, str(DATA))
import write_glb  # noqa: E402
from explainer_reel_kit.interactive.parts.model3d import Model3D  # noqa: E402
TL = json.loads((DATA / "render-timeline.json").read_text(encoding="utf-8"))


def _has_gl() -> bool:
    from explainer_reel_kit.interactive.model3d import glb, rules, view
    try:
        view.View(rules.apply(glb.load(write_glb.house_glb())), 64, 36)
    except glb.ModelError:
        return False
    return True


needs_gl = pytest.mark.skipif(not _has_gl(), reason="OpenGL 3.3 の使えない環境（画面用の装置の無い CI など）")


@pytest.fixture()
def assets(tmp_path):
    d = tmp_path / "scenes" / "assets"; d.mkdir(parents=True); shutil.copy(write_glb.house_glb(), d)
    engine.set_asset_dirs([d]); return d


def make(part, sid="s03", tl=TL):
    p = {"type": "model3d", "src": "house.glb", "box": [72, 160, 1776, 760], **part}
    assert not spec.validate_doc({"version": 1, "scenes": {sid: {"parts": [p]}}})
    return spec.compile_scene(Timeline(copy.deepcopy(tl)), sid, {"parts": [p]}).parts[0]


CUT = {"moves": [{"move": "cut", "at": "南側を", "from": "南", "depth": 3700}]}


def test_starts_on_the_word_and_follows_it(assets):
    p = make(CUT); t = p.moves[0]["t"]; T = Timeline(copy.deepcopy(TL))
    assert t == T.at("s03-1", "南側を") and p.progress(t) == (0,) and p.progress(t + .3)[0] > 0
    tl = copy.deepcopy(TL)                       # 声を録り直して文が 1.5 秒遅れたら、動きも 1.5 秒遅れる
    for s in tl["sentences"]:
        if s["id"] == "s03-1": s["start_sec"] += 1.5; s["end_sec"] += 1.5
    assert make(CUT, tl=tl).moves[0]["t"] == pytest.approx(t + 1.5, abs=.01)


def test_sentence_number_delay_until(assets):
    T = Timeline(copy.deepcopy(TL))
    p = make({"moves": [{"move": "cut", "sentence": 2, "delay": .5, "until": {"sentence": 3}}]})
    assert p.moves[0]["t"] == pytest.approx(T.S("s03-2") + .5) and p.progress(T.S("s03-3") + 4) == (0,)


def test_stage_cues(assets):
    p = make({"moves": [{"move": "assemble", "stages": [{"stage": "躯体", "at": "柱と"}, {"stage": "外装", "at": "外装で"}]}]}, "s01")
    T = Timeline(copy.deepcopy(TL)); v = p.moves[0]; at = dict(zip(p.m.stages, v["stage_t"]))
    assert at["躯体"] == T.at("s01-2", "柱と") and at["外装"] == T.at("s01-3", "外装で")
    st = p.state(p.progress(at["外装"]))
    seen = {q.stage for q, a in zip(p.m.parts, st["al"]) if a > 0}
    assert "躯体" in seen and "外装" not in seen


@pytest.mark.parametrize("part,sid,msg", [
    ({"moves": [{"move": "cut", "at": "無い言葉"}]}, "s03", "ナレーションにありません"),
    ({"moves": [{"move": "cut", "depth": 99999}]}, "s03", "の間で書きます"),
    ({"moves": [{"move": "lift", "depth": 100}]}, "s02", "では使えません"),
    ({"moves": [{"move": "assemble", "stages": [{"stage": "免震"}]}]}, "s01", "部材がありません"),
    ({"labels": [{"text": "a", "floor": "9F"}]}, "s02", "モデルにありません"),
    ({"labels": [{"text": "a"}]}, "s02", "どれか 1 つ")])
def test_mistakes_stop_before_drawing(assets, part, sid, msg):
    with pytest.raises(spec.SpecError, match=msg): make(part, sid)


def test_model_outside_assets_is_refused(assets, tmp_path):
    shutil.copy(assets / "house.glb", tmp_path / "x.glb")
    with pytest.raises(spec.SpecError, match="assets/"): make({"src": str(tmp_path / "x.glb")})


def test_provenance_label_always(assets):
    p = make(CUT)
    for t in (p.moves[0]["t"] + .01, p.moves[0]["t"] + 5):
        f = engine.Frame(); p.draw(f, t); assert "説明用再構成図" in engine.texts_of(f.ops)
    assert spec.validate_doc({"version": 1, "scenes": {"s03": {"parts": [{"type": "model3d", "src": "a.glb", "label": ""}]}}})


@needs_gl
def test_still_part_reuses_the_picture_and_cache_stays_small(assets):
    p = make({**CUT, "box": [72, 160, 480, 270]}); t = p.moves[0]["t"]; keys = set()
    for i in range(24):
        f = engine.Frame(); p.draw(f, t + i / 10); engine.raster(f.ops); keys |= {k for k, *_ in f.ops if k[0] == "fn"}
    assert len(keys) > 15 and sum(k[0] == "fn" for k in engine._cache) == 1
    a, b = engine.Frame(), engine.Frame(); p.draw(a, t + 5); p.draw(b, t + 6)
    assert a.ops[0] == b.ops[0]


@needs_gl
def test_same_time_same_picture(assets):
    p, q = make({**CUT, "box": [72, 160, 480, 270]}), make({**CUT, "box": [72, 160, 480, 270]}); pr = p.progress(p.moves[0]["t"] + 1.3)
    a = p.render(pr); p.render(p.progress(p.moves[0]["t"] + 2)); assert a.tobytes() == p.render(pr).tobytes() == q.render(pr).tobytes()


@needs_gl
def test_changing_the_model_redraws(tmp_path):
    d = tmp_path / "p"; (d / "data").mkdir(parents=True); (d / "scenes/assets").mkdir(parents=True)
    shutil.copy(DATA / "render-timeline.json", d / "data"); shutil.copy(write_glb.house_glb(), d / "scenes/assets"); shutil.copy(DATA / "scenes.yaml", d / "scenes")
    pr = render.Project.from_dir(d)
    a = render.input_stamp(render.Renderer(pr)); b = (d / "scenes/assets/house.glb").read_bytes(); assert a == render.input_stamp(render.Renderer(pr))
    (d / "scenes/assets/house.glb").write_bytes(b + b"\0\0\0\0"); assert render.input_stamp(render.Renderer(pr)) != a


@needs_gl
def test_two_sizes_and_two_models_do_not_mix(tmp_path, assets):
    """大きさの違う 3D・別の 3D を交互に描いても、1 つだけで描いたときと同じ絵になる（描画の場を切り替える）。"""
    small = dict(materials={"白": [1, 1, 1, 1]}, solids=[dict(path=["1F", "1F_壁"], kind="extrude", axis="z", at=0, len=3000, outer=[[0, 0], [9000, 0], [9000, 6000], [0, 6000]], holes=[], material="白"),
                                                       dict(path=["2F", "2F_壁"], kind="extrude", axis="z", at=3000, len=3000, outer=[[0, 0], [5000, 0], [5000, 6000], [0, 6000]], holes=[], material="白")])
    write_glb.write(small, str(assets / "small.glb"))
    ps = [make({**CUT, "box": [72, 160, 484, 272]}), make({**CUT, "box": [600, 160, 324, 320]}), make({"src": "small.glb", "moves": [{"move": "lift", "sentence": 1}], "box": [1000, 160, 484, 272]})]
    at = [p.progress(p.moves[0]["t"] + 1.4) for p in ps]
    alone = [p.render(a).tobytes() for p, a in zip(ps[:1], at)]     # 1 つ目は、ほかの場を作る前の絵
    first = alone + [p.render(a).tobytes() for p, a in zip(ps[1:], at[1:])]
    for order in ((0, 1, 2), (2, 0, 1), (1, 2, 0)):
        for i in order: assert ps[i].render(at[i]).tobytes() == first[i], (order, i)


def test_warnings_reach_the_person(assets, monkeypatch):
    """単位・階・種類の注意は、部品 → 場面 → 描く前の確かめ・書き出しの記録へ届く。"""
    monkeypatch.setattr("explainer_reel_kit.interactive.parts.model3d.Model3D.preflight", lambda self: None)
    write_glb.write(dict(materials={"白": [1, 1, 1, 1]}, solids=[dict(path=["部材"], kind="extrude", axis="z", at=0, len=300, outer=[[0, 0], [400, 0], [400, 300], [0, 300]], holes=[], material="白")]), str(assets / "odd.glb"))
    (assets.parent / "scenes.yaml").write_text("version: 1\nscenes:\n  s03:\n    parts:\n      - {type: model3d, src: odd.glb, box: [72, 160, 1776, 760]}\n", encoding="utf-8")
    T = Timeline(copy.deepcopy(TL)); sset = scenes.load_scenes(assets.parent, list(T.by_id)); sset.compile(T)
    text = "\n".join(sset.notes)
    assert "odd.glb" in text and "mm しかありません" in text and "種類が分からない" in text and "階が分かりません" in text and "s03" in text


@needs_gl
@needs_ffmpeg
def test_parallel_render_finishes(tmp_path):
    """区間を 2 つ並列に描き終える。描く前の確かめで描画の場を作ると、Linux では子のプロセスが止まったままになる。"""
    d = tmp_path / "p"; (d / "scenes/assets").mkdir(parents=True)
    shutil.copy(write_glb.house_glb(), d / "scenes/assets")
    write_doc(d / "data/render-timeline.json", timeline_doc(total=660, scenes=[("s01", 0, 660)], sentences=[{"id": "s01-1", "scene": "s01", "spoken": "持ち上げます。", "start_sec": 19, "end_sec": 21}],
                                                             cues=[{"sentence": "s01-1", "text": "持ち上げます", "start_frame": 570, "end_frame": 630}]))
    (d / "scenes/scenes.yaml").write_text("version: 1\nscenes:\n  s01:\n    parts:\n      - {type: model3d, src: house.glb, box: [72, 160, 484, 272], moves: [{move: lift, sentence: 1, sec: 1.6}]}\n", encoding="utf-8")
    cmd = [sys.executable, "-m", "explainer_reel_kit.interactive", "render", "--project", str(d), "--out", str(tmp_path / "o.mp4"), "--jobs", "2"]
    r = subprocess.run(cmd, env={**os.environ, "PYTHONPATH": os.pathsep.join(x for x in sys.path if x)}, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240)
    assert r.returncode == 0, r.stderr
    assert "並列 2" in r.stderr and (tmp_path / "o.mp4").is_file()


@needs_gl
def test_sheet_and_render_show_the_warnings(tmp_path):
    d = tmp_path / "p"; (d / "data").mkdir(parents=True); (d / "scenes/assets").mkdir(parents=True)
    write_glb.write(dict(materials={"白": [1, 1, 1, 1]}, solids=[dict(path=["部材"], kind="extrude", axis="z", at=0, len=3000, outer=[[0, 0], [4000, 0], [4000, 3000], [0, 3000]], holes=[], material="白")]), str(d / "scenes/assets/odd.glb"))
    shutil.copy(DATA / "render-timeline.json", d / "data")
    (d / "scenes/scenes.yaml").write_text("version: 1\nscenes:\n  s03:\n    parts:\n      - {type: model3d, src: odd.glb, box: [72, 160, 1776, 760]}\n", encoding="utf-8")
    from explainer_reel_kit.interactive import cli
    out = []
    cli._notes(render.Renderer(render.Project.from_dir(d)), out.append)
    assert any("種類が分からない" in x and x.startswith("[interactive] 注意") for x in out)


def test_place_is_checked_before_opening(assets, monkeypatch):
    monkeypatch.setattr(engine, "asset_path", lambda n: pytest.fail("パスを開きにいった"))
    for src in ("\\\\pc\\share\\house.glb", "C" + ":\\house.glb", "../house.glb"):
        with pytest.raises(spec.SpecError, match="assets/"):
            make({"src": src})


@pytest.mark.parametrize("box", [[1000, 160, 1000, 700], [-10, 160, 800, 600], [72, 160, 800, 60]])
def test_label_must_stay_on_the_screen(assets, box):
    with pytest.raises(spec.SpecError, match="来歴ラベル"):
        make({"box": box})


def test_no_gl_stops_before_the_voice(assets, monkeypatch):
    """描けない PC では、試し描き（erkit make では音声の合成の前）で止まる。"""
    from explainer_reel_kit.interactive.model3d import view
    (assets / "moderngl.py").write_text("def create_standalone_context(*a, **k): raise RuntimeError('no device')\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(assets)); view.check_gl.cache_clear()
    p = make(CUT); sc = spec.CompiledScene("s03", [p])
    with pytest.raises(spec.SpecError, match="OpenGL 3.3"):
        spec.dry_run(p.T, sc)
    view.check_gl.cache_clear()


def test_no_gl_is_told_in_words(assets, monkeypatch):
    import moderngl

    def no(*a, **k): raise RuntimeError("no device")
    monkeypatch.setattr(moderngl, "create_standalone_context", no)
    p = make({**CUT, "box": [72, 160, 484, 272]})
    with pytest.raises(spec.SpecError, match="OpenGL 3.3"):
        p.render(p.progress(p.moves[0]["t"]))


@pytest.mark.parametrize("missing", ["moderngl", "numpy"])
def test_without_the_optional_packages(missing):
    """任意の依存の無い環境でも、ほかの部品は動き、3D の部品だけが入れ方を添えて止まる。"""
    code = """
import json, sys
class Block:
    def find_spec(self, name, path=None, target=None):
        if name.split('.')[0] == sys.argv[2]: raise ModuleNotFoundError(name, name=sys.argv[2])
sys.meta_path.insert(0, Block())
from explainer_reel_kit.interactive import parts, spec
from explainer_reel_kit.interactive.timeline import Timeline
assert len(parts.PART_TYPES) == 12
T = Timeline(json.load(open(sys.argv[1], encoding='utf-8')))
part = {'type': 'model3d', 'src': 'house.glb', 'box': [0, 0, 100, 100], 'moves': [{'move': 'lift', 'sentence': 1}]}
try: spec.compile_scene(T, 's03', {'parts': [part]})
except spec.SpecError as e: assert '.[model3d]' in str(e) and sys.argv[2] in str(e)
else: raise SystemExit('止まらなかった')
"""
    r = subprocess.run([sys.executable, "-c", code, str(DATA / "render-timeline.json"), missing], capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r.returncode == 0, r.stderr

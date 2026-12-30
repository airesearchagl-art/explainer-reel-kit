# -*- coding: utf-8 -*-
"""キット（コード描画）につないだときの確かめ。"""
import copy
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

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


def test_changing_the_model_redraws(tmp_path):
    d = tmp_path / "p"; (d / "data").mkdir(parents=True); (d / "scenes/assets").mkdir(parents=True)
    shutil.copy(DATA / "render-timeline.json", d / "data"); shutil.copy(write_glb.house_glb(), d / "scenes/assets"); shutil.copy(DATA / "scenes.yaml", d / "scenes")
    pr = render.Project.from_dir(d)
    a = render.input_stamp(render.Renderer(pr)); b = (d / "scenes/assets/house.glb").read_bytes(); assert a == render.input_stamp(render.Renderer(pr))
    (d / "scenes/assets/house.glb").write_bytes(b + b"\0\0\0\0"); assert render.input_stamp(render.Renderer(pr)) != a


def test_no_gl_is_told_in_words(assets, monkeypatch):
    import moderngl

    def no(*a, **k): raise RuntimeError("no device")
    monkeypatch.setattr(moderngl, "create_standalone_context", no)
    p = make({**CUT, "box": [72, 160, 484, 272]})
    with pytest.raises(spec.SpecError, match="OpenGL 3.3"):
        p.render(p.progress(p.moves[0]["t"]))


def test_without_the_optional_packages():
    """moderngl の無い環境でも、ほかの部品は動き、3D の部品だけが入れ方を添えて止まる。"""
    code = """
import json, sys
class Block:
    def find_spec(self, name, path=None, target=None):
        if name.split('.')[0] == 'moderngl': raise ModuleNotFoundError(name, name='moderngl')
sys.meta_path.insert(0, Block())
from explainer_reel_kit.interactive import parts, spec
from explainer_reel_kit.interactive.timeline import Timeline
assert len(parts.PART_TYPES) == 12
T = Timeline(json.load(open(sys.argv[1], encoding='utf-8')))
part = {'type': 'model3d', 'src': 'house.glb', 'box': [0, 0, 100, 100], 'moves': [{'move': 'lift', 'sentence': 1}]}
try: spec.compile_scene(T, 's03', {'parts': [part]})
except spec.SpecError as e: assert '.[model3d]' in str(e) and 'moderngl' in str(e)
else: raise SystemExit('止まらなかった')
"""
    r = subprocess.run([sys.executable, "-c", code, str(DATA / "render-timeline.json")], capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r.returncode == 0, r.stderr

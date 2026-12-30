"""撮影の操作 set_files: ファイルの場所の決まり・検証・ページに渡すとき・社外秘・記録モードの注意。

試験用のファイルは、ここで作る小さなもの（図面などは入れない）。
"""
from __future__ import annotations

import http.server
import json
import threading
from types import SimpleNamespace

import pytest
import yaml

from conftest import write_storyboard
from explainer_reel_kit.capture.web import capture as wc
from explainer_reel_kit.capture.web import files as wf
from explainer_reel_kit.capture.web import recorder as rc
from explainer_reel_kit.capture.web import serve
from explainer_reel_kit.cli import main

SUB = "sub-folder-name"      # 結果に出てはいけないフォルダの名前
NAME = "試験 用の図.txt"       # 日本語と空白を含む名前


def _quiet(*_):
    pass


@pytest.fixture
def base(tmp_path):
    """操作定義のフォルダ。中に試験用のファイル、外（1 つ上）に渡してはいけないファイル。"""
    b = tmp_path / "reel"
    (b / SUB).mkdir(parents=True)
    (b / SUB / NAME).write_text("a", encoding="utf-8")
    (b / SUB / "b.txt").write_text("bb", encoding="utf-8")
    (b / "c.bin").write_bytes(b"\0")
    (tmp_path / "outside.txt").write_text("x", encoding="utf-8")
    return b


def _set(files, selector="#one"):
    return {"op": "set_files", "selector": selector, "files": files}


def _doc(**scenes):
    return {"schema": wc.ACTIONS_SCHEMA, "reel_id": "t",
            "defaults": {"settle_ms": 0, "timeout_ms": 3000, "device_scale_factor": 1}, "scenes": scenes}


def _link(path, target):
    try:
        path.symlink_to(target, target_is_directory=target.is_dir())
    except (OSError, NotImplementedError):
        pytest.skip("この PC ではリンクを作れません")


# ---------------------------------------------------------------- 検証（ブラウザ不要）

@pytest.mark.parametrize("files", [f"{SUB}/{NAME}", [f"{SUB}/{NAME}"], [f"{SUB}/{NAME}", f"./{SUB}/b.txt", "c.bin"]])
def test_valid_files(base, files):
    assert wc.validate_actions(_doc(s01={"actions": [_set(files)]}), base) == []


@pytest.mark.parametrize("files,msg", [
    ("", "文字列"), ("  ", "文字列"), ([], "文字列"), (12, "文字列"), (None, "文字列"), ([1], "文字列"), (["c.bin", ""], "文字列"),
    ({"a": "c.bin"}, "文字列"),
    ("/tmp/x.txt", "絶対パス"), ("C" + ":/x.txt", "絶対パス"), ("C" + ":x.txt", "絶対パス"), ("//server/share/x.txt", "絶対パス"),
    (f"{SUB}\\b.txt", "区切り"), ("\\\\server\\share\\x.txt", "区切り"),
    ("../outside.txt", ".. は使えません"), (f"{SUB}/../c.bin", ".. は使えません"),
    ("none.txt", "「none.txt」: ファイルがありません"), (SUB, "フォルダです"), (".", "フォルダです"),
    ("a\0b", "ファイル"),
])
def test_invalid_files(base, files, msg):
    errs = wc.validate_actions(_doc(s01={"actions": [_set(files)]}), base)
    assert len(errs) == 1 and errs[0].startswith("scenes.s01.actions[1]: set_files.files") and msg in errs[0], errs


def test_each_bad_file_is_reported(base):
    errs = wc.validate_actions(_doc(s01={"actions": [_set(["none.txt", "c.bin", "../outside.txt"])]}), base)
    assert len(errs) == 2 and "none.txt" in errs[0] and "outside.txt" in errs[1]


def test_required_keys(base):
    errs = " ".join(wc.validate_actions(_doc(s01={"actions": [{"op": "set_files"}]}), base))
    assert "set_files には files が必要" in errs and "set_files には selector が必要" in errs


def test_link_loop_is_reported_without_path(base):
    """互いを指し合うリンク（Python 3.12 までは、パスの入った RuntimeError になる）。"""
    _link(base / "x.txt", base / "y.txt")
    _link(base / "y.txt", base / "x.txt")
    errs = wc.validate_actions(_doc(s01={"actions": [_set("x.txt")]}), base)
    assert len(errs) == 1 and "「x.txt」" in errs[0] and str(base) not in errs[0], errs
    page = FakePage("http://localhost/")
    with pytest.raises(wf.SetFilesError) as e:
        wf.set_files(page, _set("x.txt"), base, 1000, confidential=False, log=_quiet)
    assert page.sent == [] and str(base) not in str(e.value)


def test_links_are_followed(base):
    _link(base / "out.txt", base.parent / "outside.txt")
    _link(base / "outdir", base.parent)
    _link(base / "in.txt", base / "c.bin")
    for name in ("out.txt", "outdir/outside.txt"):
        errs = wc.validate_actions(_doc(s01={"actions": [_set(name)]}), base)
        assert len(errs) == 1 and "フォルダの外" in errs[0], errs
    assert wf.resolve_file(base, "in.txt") == (base / "c.bin").resolve()


@pytest.mark.parametrize("accept,name,ok", [
    ("", "a.pdf", True), (".pdf", "a.PDF", True), (".PDF, .txt", "a.pdf", True), (".pdf", "a.txt", False),
    ("application/pdf", "a.pdf", True), ("image/*", "a.png", True), ("image/*", "a.pdf", False), ("*/*", "a.pdf", True),
    (".csv,image/*", "a.pdf", False), ("application/x-thing", "a.unknownext", True), (".pdf", "a.unknownext", False),
])
def test_accepts(accept, name, ok):
    assert wf.accepts(accept, name) is ok


def test_crosscheck_warns_without_wait_for(tmp_path):
    sb = write_storyboard(tmp_path / "t.json", [_web(f"s0{i}", "http://localhost/") for i in range(1, 5)])
    wait = {"op": "wait_for", "selector": "#out"}
    rep = wc.crosscheck(wc.load_storyboard(sb), _doc(
        s01={"reset": True, "actions": [_set("a.txt"), _set("b.txt"), wait]},
        s02={"actions": [wait, _set("a.txt")]},
        s03={"actions": [_set("a.txt"), wait, _set("b.txt")]},
        s04={"actions": [wait]}))
    assert rep.ok, rep.errors      # base_dir を渡さなければ、ファイルの有無は見ない
    assert [w.split(":")[0] for w in rep.warnings] == ["s02", "s03"] and all("wait_for" in w for w in rep.warnings)


def test_cli_check_looks_in_actions_folder(base, tmp_path, monkeypatch, capsys):
    sb = write_storyboard(tmp_path / "t.storyboard.json", [_web("s01", "http://localhost/")])
    acts = base / "t.actions.yaml"
    acts.write_text(yaml.safe_dump(_doc(s01={"reset": True, "actions": [_set("c.bin")]})), encoding="utf-8")
    assert main(["capture", str(sb), "--check", "--actions", str(acts)]) == 0
    assert "WARN s01: set_files の後に wait_for がありません" in capsys.readouterr().out
    monkeypatch.chdir(base)
    assert main(["capture", str(sb), "--check", "--actions", "t.actions.yaml"]) == 0
    (base / "c.bin").unlink()
    assert main(["capture", str(sb), "--check", "--actions", str(acts)]) == 1
    assert "「c.bin」: ファイルがありません" in capsys.readouterr().err
    # 撮影も、ブラウザを開く前に止まる
    with pytest.raises(wc.CaptureError, match="ファイルがありません"):
        wc.run_capture(sb, tmp_path / "out", acts, log=_quiet)
    assert not (tmp_path / "out").exists()


# ---------------------------------------------------------------- ページに渡す（代わりのページで、順番とエラーの文）

class FakePage:
    """set_files が使う分だけの代わりのページ。"""

    def __init__(self, url, info=None, fail=None, during=None):
        self.url, self.sent = url, []
        self.main = SimpleNamespace(url=url)
        self.info = {"input": True, "disabled": False, "multiple": False, "directory": False, "accept": "", "current": [],
                     **(info or {})}
        self.fail, self.during = fail, during      # during: 部品を調べている間に起こすこと

    def locator(self, _):
        return SimpleNamespace(first=self)

    def element_handle(self, timeout):
        return self

    def owner_frame(self):
        return self.main

    def evaluate(self, _):
        if self.during:
            self.during()
        return self.info

    def set_input_files(self, paths, timeout):
        if self.fail:
            raise self.fail
        self.sent += paths


def test_error_from_browser_has_no_path(base):
    page = FakePage("http://localhost/", fail=OSError(f"stat {base / SUB / NAME}"))
    with pytest.raises(wf.SetFilesError) as e:
        wf.set_files(page, _set(f"{SUB}/{NAME}"), base, 1000, confidential=True, log=_quiet)
    assert NAME in str(e.value) and "OSError" in str(e.value) and SUB not in str(e.value)


def test_file_swapped_after_check_is_refused(base):
    """検証の後にフォルダの外へのリンクに差し替わっても、渡さない。"""
    (base / "c.bin").unlink()
    _link(base / "c.bin", base.parent / "outside.txt")
    page = FakePage("http://localhost/")
    with pytest.raises(wf.SetFilesError, match="フォルダの外"):
        wf.set_files(page, _set("c.bin"), base, 1000, confidential=False, log=_quiet)
    assert page.sent == []


def test_file_swapped_while_waiting_is_refused(base):
    """部品を待つ間に、フォルダの外へのリンクに差し替わっても、渡さない。"""
    def swap():
        (base / "c.bin").unlink()
        _link(base / "c.bin", base.parent / "outside.txt")

    page = FakePage("http://localhost/", during=swap)
    with pytest.raises(wf.SetFilesError, match="フォルダの外"):
        wf.set_files(page, _set("c.bin"), base, 1000, confidential=False, log=_quiet)
    assert page.sent == []


def test_file_gone_while_waiting_has_no_path(base):
    page = FakePage("http://localhost/", during=(base / SUB / "b.txt").unlink)
    with pytest.raises(wf.SetFilesError, match="ファイルがありません") as e:
        wf.set_files(page, _set(f"{SUB}/b.txt"), base, 1000, confidential=False, log=_quiet)
    assert page.sent == [] and "b.txt" in str(e.value) and SUB not in str(e.value)


def test_file_gone_between_check_and_stat_has_no_path(base, monkeypatch):
    monkeypatch.setattr(wf, "resolve_file", lambda b, n: b / SUB / "gone.txt")
    with pytest.raises(wf.SetFilesError, match="FileNotFoundError") as e:
        wf.set_files(FakePage("http://localhost/"), _set(f"{SUB}/gone.txt"), base, 1000, confidential=False, log=_quiet)
    assert SUB not in str(e.value)


@pytest.mark.parametrize("url", ["https://a.example/x?token=1", "about:blank", "data:text/html,x", "chrome-error://chromewebdata/"])
def test_confidential_refuses_non_local_pages(base, url):
    page = FakePage(url)
    with pytest.raises(wf.SetFilesError, match="社外秘") as e:
        wf.set_files(page, _set("c.bin"), base, 1000, confidential=True, log=_quiet)
    assert page.sent == [] and "token" not in str(e.value)


# ---------------------------------------------------------------- 実際のページで撮る

PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>
body{margin:0;font-size:24px} .hide{display:none} #out{width:600px;height:80px;background:#eef}</style></head><body>
<input id="one" type="file" class="hide" accept=".txt" onchange="got(this)">
<input id="many" type="file" multiple onchange="got(this)">
<input id="off" type="file" disabled onchange="got(this)">
<fieldset disabled><input id="off2" type="file" onchange="got(this)"></fieldset>
<input id="dir" type="file" webkitdirectory onchange="got(this)">
<input id="text" type="text"><div id="box">部品</div>
<button id="go" onclick="location.href = location.href.replace('localhost', '127.0.0.1')">移る</button>
<div id="out">まだ</div><div id="count">0 回</div>
<script>
document.body.dataset.host = location.hostname;
let n = 0;
async function got(el) {
  const names = [...el.files].map(f => f.name).join('|');
  await fetch('/got?' + encodeURIComponent(names)).catch(() => 0);   // 届いたことをサーバーの側でも確かめる
  document.getElementById('out').textContent = names;
  document.getElementById('count').textContent = (++n) + ' 回';
}
</script></body></html>"""


def _web(sid, url):
    return {"id": sid, "image": {"source": "web", "ref": f"captures/t/{sid}.png", "label": "実キャプチャ"},
            "capture": {"url": url, "steps": ["テスト"], "viewport": {"width": 800, "height": 600}}}


@pytest.fixture
def site(tmp_path):
    """ページを配り、/got への要求（ページにファイルが届いた印）を数える。"""
    got = []
    # /frame: 外のページを埋め込む。/outer: 移った先（外）が、この PC のページを埋め込む
    go = PAGE[PAGE.index('<button id="go"'):PAGE.index("</button>")] + "</button>"
    frame = ('<!doctype html><body>' + go + '<iframe width="700" height="500" src="http://%s:%d/"></iframe>'
             '<script>document.body.dataset.host = location.hostname</script></body>')
    inner = {"/frame": "127.0.0.1", "/outer": "localhost"}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith("/got"):
                got.append(self.path)
            host = inner.get(self.path)
            body = (frame % (host, self.server.server_address[1]) if host else PAGE).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield SimpleNamespace(url=f"http://localhost:{srv.server_address[1]}/", got=got)
    srv.shutdown()
    srv.server_close()


def _capture(base, site, browser_opts, scenes, *, only=None, log=_quiet, confidentiality="general", path=""):
    sb = write_storyboard(base / "t.storyboard.json", [_web(s, site.url + path) for s in scenes],
                          confidentiality=confidentiality)
    (base / "t.actions.yaml").write_text(yaml.safe_dump(_doc(**scenes), allow_unicode=True), encoding="utf-8")
    out = base.parent / "out"
    res = wc.run_capture(sb, out, only=only, log=log, **browser_opts)
    text = (out / wc.RESULT_NAME).read_text(encoding="utf-8")
    assert SUB not in text      # 選んだファイルのフォルダは、成功でも失敗でも残さない
    return {r["id"]: r for r in json.loads(text)["scenes"]}, res


def _out(text):
    return {"op": "wait_for", "selector": f'#out:text-is("{text}")'}


def _count(n):
    return {"op": "wait_for", "selector": f'#count:text-is("{n} 回")'}


def test_capture_with_files(base, site, browser_opts):
    logs = []
    by, res = _capture(base, site, browser_opts, {
        "s01": {"reset": True, "actions": [_set(f"{SUB}/{NAME}"), _out(NAME)], "marks": {"out": "#out"}},      # 非表示の部品
        "s02": {"actions": [_set([f"{SUB}/{NAME}", f"{SUB}/b.txt"], "#many"), _out(f"{NAME}|b.txt"), _count(2)]},
        "s03": {"actions": [_set("c.bin"), _out("c.bin")]},                                                      # accept に合わない
        "s04": {"actions": [_set("c.bin"), {"op": "wait", "ms": 500}, _count(3)]},                                # 同じファイル
    }, log=logs.append)
    assert (res["ok"], res["failed"]) == (4, 0), by
    assert by["s01"]["files"] == [NAME] and by["s01"]["marks"] == ["out"] and "notes" not in by["s01"]
    assert by["s02"]["files"] == [NAME, "b.txt"] and "notes" not in by["s02"]
    assert by["s03"]["files"] == ["c.bin"] and ".txt" in by["s03"]["notes"][0] and "合いません" in by["s03"]["notes"][0]
    assert any("同じファイル" in n and "reset: true" in n for n in by["s04"]["notes"])
    assert any(m.startswith("WARN s04: 同じファイル") for m in logs)
    assert len(site.got) == 3 and not any("外のページ" in m for m in logs)


@pytest.mark.parametrize("op,msg", [
    (_set("c.bin", "#off"), "disabled"), (_set("c.bin", "#off2"), "disabled"), (_set("c.bin", "#dir"), "フォルダを選ぶ部品"),
    (_set("c.bin", "#box"), "ではありません"), (_set("c.bin", "#text"), "ではありません"),
    (_set(["c.bin", f"{SUB}/b.txt"]), "1 つしか選べない"), (_set("c.bin", "#nothing"), "TimeoutError"),
])
def test_wrong_part_fails_the_scene(base, site, browser_opts, op, msg):
    by, res = _capture(base, site, browser_opts, {
        "s01": {"reset": True, "actions": [op, {"op": "wait", "ms": 200}]}, "s02": {"reset": True, "actions": []}})
    assert by["s01"]["status"] == "failed" and msg in by["s01"]["error"] and "files" not in by["s01"], by
    assert by["s02"]["status"] == "ok" and site.got == []


def test_only_replays_file_selection(base, site, browser_opts):
    by, _ = _capture(base, site, browser_opts, {
        "s01": {"reset": True, "actions": [_set(f"{SUB}/{NAME}"), _out(NAME)]}, "s02": {"actions": [_out(NAME)]}}, only=["s02"])
    assert by["s01"]["status"] == "prepared" and by["s01"]["files"] == [NAME] and by["s02"]["status"] == "ok"


GO = [{"op": "click", "selector": "#go"}, {"op": "wait_for", "selector": 'body[data-host="127.0.0.1"]'}]
IN_FRAME = [_set("c.bin", "iframe >> internal:control=enter-frame >> #many")]


@pytest.mark.parametrize("path,actions", [("", [*GO, _set("c.bin", "#many")]), ("frame", IN_FRAME), ("outer", [*GO, *IN_FRAME])])
def test_page_outside_this_pc(base, site, browser_opts, monkeypatch, path, actions):
    """途中で外のページへ移った・外のページを埋め込んだ・外のページの中にこの PC の枠があるとき。127.0.0.1 を外の PC の代わりにする。"""
    monkeypatch.setattr(serve, "LOCAL_HOSTS", ("localhost",))
    scenes = {"s01": {"reset": True, "actions": [*actions, {"op": "wait", "ms": 500}]}}
    by, _ = _capture(base, site, browser_opts, scenes, confidentiality=None, path=path)
    assert by["s01"]["status"] == "failed" and "社外秘" in by["s01"]["error"] and "127.0.0.1" in by["s01"]["error"]
    assert "files" not in by["s01"] and site.got == []
    # 一般の台本は渡せる。行き先とファイルの名前を表示する
    logs = []
    by, _ = _capture(base, site, browser_opts, scenes, log=logs.append, path=path)
    assert by["s01"]["status"] == "ok" and by["s01"]["files"] == ["c.bin"] and len(site.got) == 1
    assert any("外のページ（http://127.0.0.1）" in m and "c.bin" in m for m in logs)


# ---------------------------------------------------------------- 記録モード

def test_recorder_leaves_a_note(base, site, browser_opts):
    def drive(page):
        page.set_input_files("#many", str(base / "c.bin"))
        page.wait_for_selector('#out:text-is("c.bin")')
        page.keyboard.press("F8")

    out = base / "rec.yaml"
    res = rc.record(site.url, "t", out, headed=False, drive=drive, log=_quiet, **browser_opts)
    s1 = res["data"]["scenes"]["s01"]
    assert [a["op"] for a in s1["actions"]] == ["wait_load", "scroll"]
    assert "op: set_files" in s1["note"] and "#many" in s1["note"]
    assert "c.bin" not in out.read_text(encoding="utf-8")


def test_recorder_note_from_events():
    ev = {"type": "file", "tag": "input", "text": "",
          "candidates": [{"kind": "testid", "selector": '[data-testid="f"]', "count": 1}]}
    data, warns = rc.events_to_actions([ev, {"type": "shot", "scrollY": 0}], "t")
    assert '[data-testid="f"]' in data["scenes"]["s01"]["note"] and warns == []

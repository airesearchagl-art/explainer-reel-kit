"""一時: 直す前と後で、最後の F8 が抜ける回数を数える（見たら消す）。"""
import os, subprocess, sys, time
from explainer_reel_kit.capture.web import recorder as rc

PAGE = "<!doctype html><meta charset=utf-8><title>t</title><button>a</button>"

def test_race(tmp_path, browser_opts, capsys, monkeypatch):
    (tmp_path / "s").mkdir(); (tmp_path / "s" / "index.html").write_text(PAGE, encoding="utf-8")
    fixed = rc.Recorder.settle
    saved = {}
    real_attach = rc.Recorder.attach
    def attach(self, ctx):
        real_attach(self, ctx); saved["ctx"] = ctx
    monkeypatch.setattr(rc.Recorder, "attach", attach)

    def once(k, how):
        info = {}
        def press(page):
            page.keyboard.press("F8")
        def log(m):
            if "操作してください" in m and how != "drive":
                page = saved["ctx"].pages[0]
                info["t"] = time.monotonic()
                key = "document.dispatchEvent(new KeyboardEvent('keydown', {key: 'F8', bubbles: true}));"
                page.evaluate("() => { setTimeout(() => { " + key + " window.close(); }, 100); }")
        try:
            rc.record("http://localhost:8000/index.html", "t", tmp_path / f"o{k}.yaml", headed=False, verify=False,
                      drive=press if how == "drive" else None, max_minutes=0.08, serve=tmp_path / "s", log=log, **browser_opts)
            lost = 0
        except rc.CaptureError:
            lost = 1
        return lost, (time.monotonic() - info["t"]) if "t" in info else 0

    k = 0
    for load in (False, True):
        procs = [subprocess.Popen([sys.executable, "-c", "while True: sum(range(10000))"])
                 for _ in range((os.cpu_count() or 2) * 2 if load else 0)]
        try:
            for how, n in (("drive", 60), ("close", 25)):
                for mode in ("old", "new"):
                    monkeypatch.setattr(rc.Recorder, "settle", fixed if mode == "new" else (lambda self, ctx, timeout=0: True))
                    lost, slow, t0 = 0, 0, time.monotonic()
                    for _ in range(n):
                        k += 1
                        a, t = once(k, how); lost += a; slow = max(slow, t)
                    with capsys.disabled():
                        print(f"\nRACE load={load} {how} {mode}: lost {lost}/{n} max_wait {slow:.2f}s total {time.monotonic() - t0:.0f}s", flush=True)
        finally:
            [(p.kill(), p.wait()) for p in procs]

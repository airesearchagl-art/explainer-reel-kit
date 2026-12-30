"""一時: 直す前と後で、最後の F8 が抜ける回数を数える（見たら消す）。"""
import os, subprocess, sys, time
from explainer_reel_kit.capture.web import recorder as rc

PAGE = "<!doctype html><meta charset=utf-8><title>t</title><button>a</button>"
F8 = "document.dispatchEvent(new KeyboardEvent('keydown', {key: 'F8', bubbles: true}));"

def test_race(tmp_path, browser_opts, capsys, monkeypatch):
    (tmp_path / "s").mkdir(); (tmp_path / "s" / "index.html").write_text(PAGE, encoding="utf-8")
    fixed, saved, real_attach = rc.Recorder.settle, {}, rc.Recorder.attach
    def attach(self, ctx):
        real_attach(self, ctx); saved["ctx"] = ctx
    monkeypatch.setattr(rc.Recorder, "attach", attach)
    drives = {"press": (lambda p: p.keyboard.press("F8"), 1), "tick": (lambda p: p.evaluate("() => { setTimeout(() => {" + F8 + "}, 0) }"), 1),
              "burst": (lambda p: p.evaluate("() => { setTimeout(() => { for (let i = 0; i < 30; i++) " + F8 + " }, 0) }"), 30), "close": (None, 1)}

    def once(k, how):
        drive, want = drives[how]
        info = {}
        def log(m):
            if "操作してください" in m:
                page = saved["ctx"].pages[0]
                page.keyboard.press("F8"); page.close(); info["t"] = time.monotonic()
        try:
            res = rc.record("http://localhost:8000/index.html", "t", tmp_path / f"o{k}.yaml", headed=False, verify=False,
                            drive=drive, max_minutes=0.08, serve=tmp_path / "s", log=log, **browser_opts)
            lost = int(len(res["data"]["scenes"]) != want)
        except rc.CaptureError:
            lost = 1
        return lost, (time.monotonic() - info["t"]) if "t" in info else 0

    k = 0
    procs = [subprocess.Popen([sys.executable, "-c", "while True: sum(range(10000))"]) for _ in range((os.cpu_count() or 2) * 2)]
    try:
        for how, n in (("press", 100), ("tick", 30), ("burst", 30), ("close", 40)):
            for mode in ("old", "new"):
                monkeypatch.setattr(rc.Recorder, "settle", fixed if mode == "new" else (lambda self, ctx, timeout=0: True))
                lost, slow, t0 = 0, 0, time.monotonic()
                for _ in range(n):
                    k += 1
                    a, t = once(k, how); lost += a; slow = max(slow, t)
                with capsys.disabled():
                    print(f"\nRACE2 {how} {mode}: lost {lost}/{n} max_wait {slow:.2f}s total {time.monotonic() - t0:.0f}s", flush=True)
    finally:
        [(p.kill(), p.wait()) for p in procs]

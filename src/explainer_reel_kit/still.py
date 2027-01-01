"""問いの絵（``erkit still``）: 要点シートの文を HTML に差し込み、サムネイルや投稿に使う静止画を書き出す。

- 元は 1 つの HTML。横長（wide 16:9）・4:5（portrait）・縦長（vertical 9:16）の 3 つの形で描く
- 文は要点シート ``<id>.points.yaml``（``explainer-reel-kit/points@1``）に書き、HTML は ``data-point="名前"`` で受け取る
- **答えは絵に出さない**（HTML が ``answer`` を求めたら止める）。来歴の表示（label）は必ず出す
- **社外に出すための絵なので、``confidentiality: general`` と書いた題材だけ**を描く。同じ題材の台本が general でなければ止める
- 物理や自然に反した絵にしないための記録（``<絵>.reality.yaml``）が無い・古いときは知らせる（``reality.py``。絵の正しさは判定しない）
- 説明図と同じく、ネットワークを止めたブラウザで描く。書体は同梱の Noto Sans JP（OS の差で絵が変わらない）

書き方は ``docs/design/still.md``。共通の CSS は ``samples/_shared/still.css``。
"""
from __future__ import annotations

import base64
import functools
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import yaml

from . import browser as br
from . import reality
from . import storyboard as sb

FORMAT = "explainer-reel-kit/points@1"
SUFFIX = ".points.yaml"
SCHEMA = Path(__file__).resolve().parent / "data" / "schema" / "points.schema.json"
FONT_DIR = Path(__file__).resolve().parent / "interactive" / "fonts"
FONT_FAMILY = "ERKit Noto Sans JP"
RESULT_NAME = "still-result.json"
DEFAULT_LABEL = "説明用のイメージ"
SETTLE_MS = 100
SCALES = (1, 2)
FORMATS = {"png": ".png", "jpeg": ".jpg"}
JPEG_QUALITY = 92

#: 形: (幅, 高さ, 呼び名)。CSS px。書き出す画像はこの --scale 倍（既定 2）
SHAPES: dict[str, tuple[int, int, str]] = {
    "wide": (1920, 1080, "横長 16:9"),
    "portrait": (1080, 1350, "4:5"),
    "vertical": (1080, 1920, "縦長 9:16"),
}

# data-point の要素に文を入れる。戻り値は HTML が求めた名前の並び
FILL_JS = """([shape, texts]) => {
  document.documentElement.dataset.shape = shape;
  const names = [];
  for (const el of document.querySelectorAll('[data-point]')) {
    const name = el.getAttribute('data-point');
    names.push(name);
    if (Object.hasOwn(texts, name)) el.textContent = texts[name];
  }
  return names;
}"""

# 文が見えているかと、文字の範囲（行ごと）を測る
MEASURE_JS = """() => [...document.querySelectorAll('[data-point]')].map(el => {
  let shown = true;
  for (let e = el; e; e = e.parentElement) {
    const cs = getComputedStyle(e);
    if (cs.display === 'none' || parseFloat(cs.opacity || '1') === 0) shown = false;
  }
  if (getComputedStyle(el).visibility !== 'visible') shown = false;
  const range = document.createRange();
  range.selectNodeContents(el);
  const rects = [...range.getClientRects()].filter(r => r.width > 0 && r.height > 0);
  return {name: el.getAttribute('data-point'), shown: shown && rects.length > 0,
          box: rects.length ? [Math.min(...rects.map(r => r.left)), Math.min(...rects.map(r => r.top)),
                               Math.max(...rects.map(r => r.right)), Math.max(...rects.map(r => r.bottom))] : null};
})"""


class StillError(Exception):
    """要点シート・HTML の不備や区分のため、描き始められない。"""


class NotReviewed(Exception):
    """``--strict``: 絵の確認の記録がそろっていないので、仕上げとして書き出さない。"""


# ---------------------------------------------------------------- 要点シート

def load_points(path: Path) -> dict[str, Any]:
    """要点シートを読み、形を確かめる。"""
    import jsonschema

    path = Path(path)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        raise StillError(f"要点シートを読めません: {path}（{str(e).splitlines()[0]}）") from e
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(data), key=lambda e: [str(p) for p in e.absolute_path])
    if errors:
        lines = [f"{'.'.join(str(p) for p in e.absolute_path) or '（全体）'}: {e.message}" for e in errors]
        raise StillError(f"要点シートの書き方が違います: {path.name}\n  " + "\n  ".join(lines))
    return data


def same_subject(a: Any, b: Any) -> bool:
    """同じ題材の id か: 同じ、または片方がもう片方に ``-`` で言葉を足したもの（``x`` と ``x-sns``）。"""
    return isinstance(a, str) and isinstance(b, str) and (a == b or a.startswith(b + "-") or b.startswith(a + "-"))


def check_public(points: dict[str, Any], folder: Path) -> None:
    """社外に出してよい題材か。要点シートと、同じフォルダにある同じ題材の台本の両方が general のときだけ通す。

    同じ題材かは id で見る（same_subject）。まったく違う id を付けた台本は見つけられない。
    """
    if points["confidentiality"] != sb.GENERAL:
        raise StillError("問いの絵は社外に出すためのものなので、confidentiality が general の題材だけを書き出します"
                         f"（いま: {points['confidentiality']}）")
    for path in sorted([*Path(folder).glob("*.storyboard.md"), *Path(folder).glob("*.storyboard.json")]):
        try:
            doc = sb.load_storyboard(path)
        except (sb.ConversionError, json.JSONDecodeError, UnicodeDecodeError, OSError) as e:
            raise StillError(f"同じフォルダの台本を読めず、区分を確かめられません: {path.name}（{e}）") from e
        reel = doc.get("reel") if isinstance(doc, dict) else None
        reel_id = reel.get("id") if isinstance(reel, dict) else None
        if same_subject(reel_id, points["id"]) and sb.confidentiality(doc) != sb.GENERAL:
            raise StillError(f"台本 {path.name} の区分が general ではないので、問いの絵を書き出しません"
                             "（区分を general に変えるのは人だけです）")


def still_texts(points: dict[str, Any], spec: dict[str, Any]) -> dict[str, str]:
    """HTML の ``data-point`` に入れる文。答え（answer）と動画の問いは入れない。"""
    out = {"name": points["name"], "label": spec.get("label", DEFAULT_LABEL)}
    if points.get("tagline"):
        out["tagline"] = points["tagline"]
    for i, line in enumerate(points["question"]["still"], 1):
        out[f"still.{i}"] = line
    return out


def source_path(folder: Path, src: str) -> Path:
    """絵の HTML。要点シートのフォルダの下だけ。"""
    folder = Path(folder).resolve()
    path = (folder / src).resolve()
    if not path.is_relative_to(folder):
        raise StillError(f"絵の HTML は要点シートのフォルダの下に置いてください: {src}")
    if not path.is_file():
        raise StillError(f"絵の HTML がありません: {src}")
    return path


def name_errors(names: list[str], texts: dict[str, str]) -> list[str]:
    """HTML が求めた名前の過不足。"""
    errors = []
    for n in dict.fromkeys(names):
        if n == "answer":
            errors.append('data-point="answer": 答えは問いの絵に出せません（見た人が続きを見る理由がなくなるため）')
        elif n not in texts:
            errors.append(f'data-point="{n}": 要点シートに無い名前です（使えるのは {"・".join(texts)}）')
    for n in texts:
        if n not in names and n != "tagline":   # 一言は、形によって省いてよい
            errors.append(f'「{texts[n]}」（{n}）を出す所が HTML にありません（data-point="{n}" を付ける）')
    return errors


def layout_errors(measured: list[dict[str, Any]], texts: dict[str, str], width: int, height: int) -> list[str]:
    """文が見えていて、絵の中に収まっているか。"""
    errors = []
    shown = {m["name"] for m in measured if m["shown"]}
    for n, text in texts.items():
        if n not in shown and n != "tagline":
            errors.append(f"「{text}」（{n}）が見えていません")
    for m in measured:
        if not m["shown"]:
            continue
        x0, y0, x1, y1 = m["box"]
        over = [f"{side} {round(v)}px" for side, v in
                (("左", -x0), ("上", -y0), ("右", x1 - width), ("下", y1 - height)) if v > 1]
        if over:
            errors.append(f"「{texts.get(m['name'], m['name'])}」（{m['name']}）が絵からはみ出しています（{'・'.join(over)}）")
    return errors


# ---------------------------------------------------------------- 描く

@functools.lru_cache(maxsize=1)
def font_css() -> str:
    """同梱の書体を、どのフォルダの HTML からも同じ名前で使えるようにする CSS。"""
    rules = []
    for weight, name in ((400, "NotoSansJP-Regular.otf"), (700, "NotoSansJP-Bold.otf")):
        data = base64.b64encode((FONT_DIR / name).read_bytes()).decode("ascii")
        rules.append(f"@font-face{{font-family:'{FONT_FAMILY}';font-weight:{weight};"
                     f"src:url(data:font/otf;base64,{data}) format('opentype')}}")
    return "".join(rules)


def out_name(reel_id: str, still_id: str, shape: str, fmt: str) -> str:
    return f"{reel_id}_{still_id}_{shape}{FORMATS[fmt]}"


def run_still(
    points_path: Path,
    out_root: Path | None = None,
    only: list[str] | None = None,
    shapes: list[str] | None = None,
    scale: int = 2,
    fmt: str = "png",
    channel: str | None = None,
    executable: str | None = None,
    log: Callable[[str], None] = print,
    strict: bool = False,
) -> dict[str, Any]:
    """問いの絵を書き出して結果 dict を返す（結果 JSON も保存する）。始められない不備は StillError。

    ``strict`` なら、絵の確認の記録がそろっていない絵があるとき、描く前に NotReviewed で止める。
    """
    points_path = Path(points_path)
    points = load_points(points_path)
    folder = points_path.resolve().parent
    check_public(points, folder)
    unknown = [o for o in only or [] if o not in points["stills"]]
    if unknown:
        raise StillError(f"--only の {'・'.join(unknown)} は要点シートの stills にありません")
    jobs = []
    for sid, spec in points["stills"].items():
        if only and sid not in only:
            continue
        src = source_path(folder, spec["src"])
        for shape in SHAPES:
            if shape in spec.get("shapes", SHAPES) and (not shapes or shape in shapes):
                jobs.append((sid, src, shape, still_texts(points, spec)))
    if not jobs:
        raise StillError("書き出す絵がありません（--shape が、要点シートの shapes に無い形です）")
    reviews = {sid: reality.review(src) for sid, src in {sid: src for sid, src, *_ in jobs}.items()}
    if strict and any(r["problems"] for r in reviews.values()):
        raise NotReviewed("\n".join(f"  {sid}: {t}" for sid, r in reviews.items() for t in r["problems"]))
    out_root = Path(out_root) if out_root else folder / "output"
    out_root.mkdir(parents=True, exist_ok=True)

    started = datetime.now(timezone.utc)
    t_all = time.perf_counter()
    results: list[dict[str, Any]] = []
    version = ""
    with br.sync_playwright() as pw:
        try:
            browser = br.launch(pw, channel, executable)
        except br.BrowserError as e:
            raise StillError(str(e)) from e
        try:
            for sid, src, shape, texts in jobs:
                results.append(_draw(browser, points["id"], sid, src, shape, texts, out_root, scale, fmt, log))
        finally:
            version = br.close(browser)
    summary = {
        "tool": "erkit still",
        "id": points["id"],
        "confidentiality": points["confidentiality"],
        "points": str(points_path.resolve()),
        "out_root": str(out_root.resolve()),
        "network": "blocked",
        "started_at": started.isoformat(timespec="seconds"),
        "elapsed_sec": round(time.perf_counter() - t_all, 2),
        "browser": version,
        "ok": sum(r["status"] == "ok" for r in results),
        "failed": sum(r["status"] == "failed" for r in results),
        "stills": results,
        "reality": reviews,
    }
    (out_root / RESULT_NAME).write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def _draw(browser, reel_id: str, sid: str, src: Path, shape: str, texts: dict[str, str], out_root: Path,
          scale: int, fmt: str, log) -> dict[str, Any]:
    width, height, _ = SHAPES[shape]
    dest = out_root / out_name(reel_id, sid, shape, fmt)
    bad = dest.with_name(f"{dest.stem}_NG{dest.suffix}")   # 不備のある絵は、完成品と間違えない名前で残す
    rec: dict[str, Any] = {"id": sid, "shape": shape, "status": "ok"}
    t0 = time.perf_counter()
    for stale in (dest, bad):   # 前回の絵を残さない（今回の文と食い違うため）
        stale.unlink(missing_ok=True)
    try:
        with br.offline_page(browser, width, height, scale) as (page, blocked):
            page.goto(src.as_uri(), wait_until="load")
            page.add_style_tag(content=font_css())
            names = page.evaluate(FILL_JS, [shape, texts])
            loaded = page.evaluate(
                "([f, s]) => Promise.all([400, 700].map(w => document.fonts.load(`${w} 40px '${f}'`, s)))"
                ".then(r => document.fonts.ready.then(() => r.every(x => x.length > 0)))", [FONT_FAMILY, "".join(texts.values())])
            page.wait_for_timeout(SETTLE_MS)
            problems = name_errors(names, texts)
            if not loaded:
                problems.append("同梱の書体を読み込めません")
            problems += layout_errors(page.evaluate(MEASURE_JS), texts, width, height) if not problems else []
            path = bad if problems else dest
            kw: dict[str, Any] = {"type": "jpeg", "quality": JPEG_QUALITY} if fmt == "jpeg" else {"type": "png"}
            page.screenshot(path=str(path), full_page=False, animations="disabled", caret="hide", **kw)
            if blocked:   # 開くとき・描いている間に読もうとしたもの
                raise br.BlockedURLs(blocked)
        rec.update({"path": str(path), "width": width * scale, "height": height * scale, "bytes": path.stat().st_size})
        if problems:
            rec.update(status="failed", error=" / ".join(problems))
    except br.BlockedURLs as e:
        for p in (dest, bad):
            p.unlink(missing_ok=True)
        rec.update(status="failed", error=e.message("問いの絵"), blocked=e.urls)
    except Exception as e:  # 1 枚ごとに記録して続ける
        first = str(e).splitlines()[0] if str(e) else ""
        rec.update(status="failed", error=f"{type(e).__name__}: {first}")
    rec["elapsed_sec"] = round(time.perf_counter() - t0, 2)
    if rec["status"] == "ok":
        log(f"OK   {sid} {shape} {rec['width']}x{rec['height']} {rec['bytes'] / 1e6:.1f}MB {dest.name}")
    else:
        log(f"FAIL {sid} {shape} {rec['error']}")
    return rec


# ---------------------------------------------------------------- 見比べ

def build_overview(summary: dict[str, Any], out: Path) -> list[str]:
    """書き出した絵を 1 枚に並べる。上は大きく、下はスマホの一覧で見る大きさの目安（幅 320px）。"""
    from PIL import Image, ImageDraw, ImageFont

    items = [r for r in summary["stills"] if r.get("path") and Path(r["path"]).is_file()]
    if not items:
        raise ValueError("書き出した絵がありません")
    pad, big_h, small_w, head = 40, 640, 320, 56
    font = ImageFont.truetype(str(FONT_DIR / "NotoSansJP-Bold.otf"), 28)
    tiles = []
    for r in items:
        with Image.open(r["path"]) as im:
            im = im.convert("RGB")
            big = im.resize((round(im.width * big_h / im.height), big_h), Image.LANCZOS)
            small = im.resize((small_w, round(im.height * small_w / im.width)), Image.LANCZOS)
        ng = "" if r["status"] == "ok" else "（不備あり）"
        tiles.append((f"{r['id']} {SHAPES[r['shape']][2]}{ng}", big, small))
    col = [max(b.width, s.width) for _, b, s in tiles]
    y_small = pad + head + big_h + pad + head
    sheet = Image.new("RGB", (pad + sum(w + pad for w in col), y_small + max(s.height for *_, s in tiles) + pad), "#ffffff")
    d = ImageDraw.Draw(sheet)
    d.text((pad, y_small - head), "スマホで見る大きさの目安（幅 320px）", font=font, fill="#1f2a44")
    x = pad
    for (title, big, small), w in zip(tiles, col):
        d.text((x, pad), title, font=font, fill="#1f2a44")
        sheet.paste(big, (x, pad + head))
        sheet.paste(small, (x, y_small))
        x += w + pad
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    return [Path(r["path"]).name for r in items]


# ---------------------------------------------------------------- コマンド

def register(sub) -> None:
    p = sub.add_parser("still", help="問いの絵（サムネイル・投稿の絵）を 3 つの形で書き出す",
                       description="要点シートの文を HTML に差し込み、横長・4:5・縦長の静止画を書き出す（区分が general の題材だけ）")
    p.add_argument("points", type=Path, metavar="要点シート", help=f"<id>{SUFFIX}")
    p.add_argument("--out", type=Path, help="出力先（既定: 要点シートのフォルダの output/）")
    p.add_argument("--only", nargs="+", metavar="ID", help="この絵だけ書き出す（stills に書いた id）")
    p.add_argument("--shape", nargs="+", choices=list(SHAPES), metavar="形",
                   help="この形だけ書き出す（" + " / ".join(f"{k} = {v[2]}" for k, v in SHAPES.items()) + "）")
    p.add_argument("--scale", type=int, choices=SCALES, default=2, help="大きさの倍率（既定 2 ＝ 横長で 3840×2160）")
    p.add_argument("--format", choices=list(FORMATS), default="png", help="画像の形式（既定 png。軽くしたいときは jpeg）")
    p.add_argument("--overview", type=Path, metavar="PNG", help="書き出した絵を並べた確認画像も書く")
    p.add_argument("--strict", action="store_true",
                   help="仕上げ用: 絵の確認の記録（<絵>.reality.yaml）がそろっていなければ、描かずに終了コード 1")
    p.add_argument("--channel", help="インストール済みのブラウザを使う（msedge / chrome）")
    p.add_argument("--executable", help="ブラウザの実行ファイルのパス")
    p.set_defaults(func=_cmd)


def _cmd(args) -> int:
    import sys

    try:
        res = run_still(args.points, args.out, args.only, args.shape, args.scale, args.format, args.channel, args.executable,
                        strict=args.strict)
    except NotReviewed as e:
        print(f"ERROR 絵の確認の記録がそろっていないので、描いていません（--strict）\n{e}", file=sys.stderr)
        return 1
    except StillError as e:
        print(f"ERROR {e}", file=sys.stderr)
        return 2
    print(f"問いの絵 {res['ok']} 枚 / 失敗 {res['failed']} 枚 → {Path(res['out_root']) / RESULT_NAME}")
    for sid, rev in res["reality"].items():
        for text in rev["problems"] + rev["notes"]:
            print(f"注意: [絵の確認] {sid}: {text}", file=sys.stderr)
        if rev["problems"]:
            print(f"注意: [絵の確認] {sid}: いまの HTML の印（html_sha256）は {rev['html_sha256']}", file=sys.stderr)
    if args.overview:
        try:
            build_overview(res, args.overview)
            print(f"確認画像: {args.overview}")
        except ValueError as e:
            print(f"WARN 確認画像を作れません: {e}", file=sys.stderr)
    return 0 if res["failed"] == 0 else 1

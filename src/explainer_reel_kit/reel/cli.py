"""``erkit make <台本>``: 台本から MP4 までの通し生成。

終了コード: 0 できた（slides では Windows 以外なら .pptx まで作り、書き出しの手順を表示して 0。
interactive は PowerPoint を使わずにどの OS でも MP4 まで。検証が要確認でも 0 で、run.json と表示に残す） /
1 前提が足りない・社外秘の確かめで止めた・段が失敗した / 2 引数・台本・scenes.yaml の誤り /
130 人が Ctrl+C で止めた（run.json に interrupted と、続きから作るコマンドを残す）
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .. import config as kit_config
from ..interactive import RENDER_MODES
from ..interrupt import EXIT_INTERRUPTED, MESSAGE, exit_interrupted
from ..narration.cli import speaker_arg
from .make import ALL_STAGES, STAGE_TITLES, STAGES, Hooks, MakeError, MakeInterrupted, MakeOptions, make

HELP = "台本から MP4 までを通しで作る（撮影 → 説明図 → ナレーション → スライド → 書き出し → 音声の合成）"


def configure(p: argparse.ArgumentParser) -> argparse.ArgumentParser:
    p.add_argument("storyboard", type=Path, metavar="台本", help=".storyboard.md / .json")
    p.add_argument("--from", dest="from_stage", choices=ALL_STAGES, metavar="段",
                   help="この段から再開する（" + " / ".join(STAGES) + "。interactive は verify も）。前回の出力フォルダを使う。"
                        "clips は動画クリップを重ね直す")
    p.add_argument("--render-mode", choices=RENDER_MODES, metavar="作り方",
                   help="映像の作り方（" + " / ".join(RENDER_MODES) + "）。台本の reel.render_mode より優先。"
                        "interactive は PowerPoint を使わずにコード描画で MP4 まで作る（字幕・SRT・検証つき）")
    p.add_argument("--reuse-run", type=Path, metavar="前の出力",
                   help="前の出力フォルダの work/narration の WAV を使い回し、変わった段落だけ合成する")
    p.add_argument("--dry-run", action="store_true", help="何もせず、段の順番・入力・出力を表示する")
    p.add_argument("--offline", action="store_true", help="この PC の外へ出る設定があれば何もせずに止める（社外秘の台本は常に確かめる）")
    p.add_argument("--label", help="出力フォルダ名の最後に付ける一言（例: 試作）")
    p.add_argument("--allow-placeholders", action="store_true",
                   help="画像の無いシーン・位置の決まらない注釈があっても作る（灰色の枠・既定の位置。試作用）")
    p.add_argument("--force", action="store_true", help="内容が変わったナレーションの WAV を上書きする")
    p.add_argument("--config", type=Path, help="設定ファイル（既定: config/kit.yaml を探す）")
    g = p.add_argument_group("場所")
    g.add_argument("--output-root", type=Path, help="出力先のルート（既定: 設定、無ければユーザーのフォルダの ExplainerReelKit/output）")
    g.add_argument("--out-dir", type=Path, help="出力フォルダそのもの（--from では再開するフォルダ）")
    g.add_argument("--captures-root", type=Path, help="撮影素材のルート（既定: 設定、無ければユーザーのフォルダの ExplainerReelKit/captures）")
    g.add_argument("--assets-root", type=Path, help="画像をすべてこのフォルダから使う（撮影は省略）")
    c = p.add_argument_group("撮影・説明図")
    c.add_argument("--no-capture", action="store_true", help="撮影せず、撮影素材のフォルダにある画像を使う（撮影済みのとき）")
    c.add_argument("--actions", type=Path, help="操作定義（既定: 台本と同じフォルダの <reel id>.actions.yaml）")
    c.add_argument("--serve", type=Path, metavar="フォルダ", help="このフォルダをこの PC で配信して撮る（台本の localhost / 127.0.0.1 の URL を置き換える）")
    c.add_argument("--url-map", action="append", default=[], metavar="旧=新", help="撮影の URL の先頭を置き換える")
    c.add_argument("--channel", help="ブラウザ（msedge / chrome）。既定は Playwright の Chromium")
    c.add_argument("--executable", help="ブラウザの実行ファイルのパス")
    v = p.add_argument_group("ナレーション")
    v.add_argument("--silent", action="store_true",
                   help="音なしで作る（音声合成エンジンを使わない。ナレーションの文は字幕と場面の長さにだけ使う）。台本の silent: true と同じ")
    v.add_argument("--engine", help="声の方法（aivisspeech / google-vids。既定: 台本・設定・aivisspeech）")
    v.add_argument("--engine-url", help="エンジンの URL（既定: 設定、無ければ http://127.0.0.1:10101）")
    v.add_argument("--speaker", type=speaker_arg,
                   help="声（AivisSpeech は style id の数字、google-vids は Kori などの名前）。台本・設定より優先する")
    v.add_argument("--vids-dir", type=Path, metavar="フォルダ",
                   help="Google Vids の声を取り込んだフォルダ（既定: <出力先のルート>/vids/<台本の id>/<声>）")
    v.add_argument("--dictionary", action="append", default=None, metavar="名前|パス", help="読み辞書（既定: 設定の voice.dictionaries）")
    p.set_defaults(func=run)
    return p


def register(sub) -> None:
    configure(sub.add_parser("make", help=HELP, description=HELP))
    configure_clips(sub.add_parser("clips", help=CLIPS_HELP, description=CLIPS_HELP))


# ---------------------------------------------------------------- erkit clips

CLIPS_HELP = "動画クリップ（clips/<reel id>.yaml）の 1 コマの画像を作る（erkit make が動画を重ねるシーンの画像）"


def configure_clips(p: argparse.ArgumentParser) -> argparse.ArgumentParser:
    sub = p.add_subparsers(dest="clips_command", metavar="コマンド")
    sub.required = True
    q = sub.add_parser("poster", help="動画の 1 コマを、台本のそのシーンの image.ref に PNG で書く",
                       description="動画の 1 コマを、台本のそのシーンの image.ref に PNG で書く。動画の sha256 も表示する。"
                                   "終了コード: 0 できた / 1 ffmpeg が無い・取り出せない / 2 台本・定義の誤り")
    q.add_argument("storyboard", type=Path, metavar="台本", help=".storyboard.md / .json")
    q.add_argument("--scene", required=True, metavar="id", help="シーンの id（clips/<reel id>.yaml に書いたもの）")
    q.add_argument("--at", type=float, metavar="秒", help="動画の中の秒（既定: 定義の start）")
    q.add_argument("--force", action="store_true", help="画像が既にあっても上書きする")
    q.add_argument("--ffmpeg", default="ffmpeg", help=argparse.SUPPRESS)
    q.add_argument("--ffprobe", default="ffprobe", help=argparse.SUPPRESS)
    q.set_defaults(func=run_poster)
    return p


def run_poster(args) -> int:
    from .. import storyboard as sb
    from . import clips as cl

    try:
        doc = sb.load_storyboard(args.storyboard)
    except Exception as e:  # 読めない台本
        print(f"エラー: 台本を読めません: {args.storyboard}: {e}", file=sys.stderr)
        return 2
    defn = cl.definition_path(args.storyboard, doc["reel"]["id"])
    if not defn.is_file():
        print(f"エラー: 動画クリップの定義がありません: {defn}", file=sys.stderr)
        return 2
    try:
        specs = [c for c in cl.load_definition(defn) if c.scene == args.scene]
        if not specs:
            raise cl.ClipsError(f"{defn.name} に scenes.{args.scene} がありません")
        cl.check_definition(specs, doc, confidential=sb.confidentiality(doc) != sb.GENERAL)
        sc = next(s for s in doc["scenes"] if s["id"] == args.scene)
        cl.check_media(specs, args.ffprobe)
    except cl.ClipsError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return e.exit_code
    c = specs[0]
    at = c.start if args.at is None else args.at
    if not (0 <= at < (c.duration or 0)):
        print(f"エラー: --at（{at} 秒）が動画の長さ（{c.duration} 秒）の外です", file=sys.stderr)
        return 2
    out = Path(args.storyboard).resolve().parent / sc["image"]["ref"]
    if out.exists() and not args.force:
        print(f"エラー: 画像が既にあります（上書きするなら --force）: {out}", file=sys.stderr)
        return 2
    if out.suffix.lower() != ".png":
        print(f"エラー: image.ref は .png にしてください: {sc['image']['ref']}", file=sys.stderr)
        return 2
    try:
        cl.extract_poster(c.path, at, out, ffmpeg=args.ffmpeg)
    except (cl.ClipsError, OSError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    print(f"1 コマ（{at:g} 秒）: {out}")
    print(f"動画: {c.path}（{c.duration:g} 秒、{c.width}×{c.height}）")
    print(f"sha256: {cl.sha256_of(c.path)}（定義の scenes.{c.scene}.sha256 に書くと、差し替えに気づけます）")
    print(f"区分の表示: {sc['image'].get('label')}（実際に撮った動画は 実キャプチャ、CG などは 説明用再構成図）")
    return 0


def options_from_args(args) -> MakeOptions:
    from ..capture.web.capture import CaptureError, parse_url_map

    try:
        url_map = parse_url_map(args.url_map)
    except CaptureError as e:
        raise MakeError(str(e)) from e
    if args.serve is not None and not args.serve.is_dir():
        raise MakeError(f"--serve のフォルダがありません: {args.serve}")
    return MakeOptions(
        storyboard=args.storyboard, config=args.config, label=args.label, output_root=args.output_root, out_dir=args.out_dir,
        captures_root=args.captures_root, assets_root=args.assets_root, actions=args.actions, serve=args.serve,
        url_map=url_map, channel=args.channel, executable=args.executable, engine=args.engine,
        engine_url=args.engine_url, speaker=args.speaker, dictionaries=args.dictionary,
        allow_placeholders=args.allow_placeholders, no_capture=args.no_capture, from_stage=args.from_stage, dry_run=args.dry_run,
        offline=args.offline, force=args.force, reuse_run=args.reuse_run, render_mode=args.render_mode,
        silent=args.silent, vids_dir=args.vids_dir)


def run(args, *, hooks: Hooks | None = None, platform: str | None = None) -> int:
    try:
        cfg = kit_config.load_config(args.config)
        opts = options_from_args(args)
        if platform is not None:
            opts.platform = platform
        make(opts, cfg, hooks)
    except kit_config.ConfigError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 2
    except MakeError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return e.exit_code
    except MakeInterrupted:   # 止めた段と、続きから作るコマンドは表示してある
        return exit_interrupted()
    except KeyboardInterrupt:   # 前提の確かめの途中など（出力フォルダを作る前）
        exit_interrupted()
        print(MESSAGE, file=sys.stderr)
        return EXIT_INTERRUPTED
    return 0


def main(argv: list[str] | None = None, **kw) -> int:
    parser = configure(argparse.ArgumentParser(prog="erkit make", description=HELP))
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        return int(e.code or 0)
    return run(args, **kw)


__all__ = ["ALL_STAGES", "CLIPS_HELP", "STAGES", "STAGE_TITLES", "configure", "configure_clips", "main", "register",
           "run", "run_poster"]

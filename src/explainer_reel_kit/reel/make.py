"""通し生成（``erkit make``）: 台本 → 撮影 → 説明図 → 素材 → ナレーション → スライド → 書き出し → 音声の合成。

映像の作り方（render_mode）: ``--render-mode`` ＞ 台本の ``reel.render_mode`` ＞ slides。
slides は書き出しの段で PowerPoint を使う。interactive は書き出しの段（段の名前は同じ ``export``）をコード描画に
差し替え、PowerPoint を使わない。interactive だけ、音声の合成の後に検証の段（``verify``）がある。
scenes.yaml は出力フォルダを作る前（合成の前）に確かめ、誤りは終了コード 2。

出力::

    <出力先のルート>/<YYYYMMDD>_<reel id>[_<一言>]/       同じ名前があれば -2, -3 …
        <output_name>.mp4        完成した動画
        <output_name>.pptx       直すための PowerPoint
        run.json                 実行の記録（区分・段ごとの結果・再開のコマンド）
        work/
            diagram/             この実行で描いた説明図（<image.ref> と marks.json）
            assets/              この実行で使った画像の複製
            narration-input.json
            narration/           <id>.wav と durations.json
            <output_name>.silent.mp4
            check/overlay.png    確認用の一覧画像（赤枠・矢印を画像に描いたもの）
        interactive のときは、さらに:
        <output_name>.srt        字幕（焼き込みと同じデータから）
        checks/                  検証結果.md・verify.json・resync.md など
        work/render-timeline.json・work/pauses.json・work/interactive/build/
    <撮影素材のルート>/web/<reel id>/   Web の撮影（日付なし。撮り直すと上書き）

実行の前に、残りの段に要るもの（ブラウザ・操作定義・音声合成エンジンと声・PowerPoint・ffmpeg）を一度に確かめ、
足りなければ何も作らずに止める。社外秘の台本（未記入も）と ``--offline`` では、ネットワークの外へ出る設定
（音声合成エンジン・撮影の URL・LLM）がこの PC だけかを先に確かめ、違えば何も作らずに止める。
"""
from __future__ import annotations

import hashlib
import dataclasses
import json
import re
import shlex
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Sequence

from .. import __version__
from .. import config as kit_config
from .. import storyboard as sb
from ..capture.web.serve import is_local_url
from ..deck import marks as deck_marks
from ..deck.builder import BuildError, build_deck
from ..export import Exporter, ExportError, is_windows, manual_command, powershell_exporter
from ..interactive.pipeline import InteractiveError, resolve_render_mode
from ..interrupt import from_interrupt, hold_interrupt
from ..narration.adapter import AdapterError, slide_ids, storyboard_to_narration_input
from ..narration.dictionaries import load_dictionaries
from ..narration import vids
from ..narration.errors import NarrationError
from ..narration.fit import fit_slots, slot_seconds
from ..narration.synth import parse_input, run_synth
from ..narration.textproc import PronunciationDictionary
from ..narration.tts import SILENT_ENGINE, TTSEngine, get_engine
from .assets import AssetsError, resolve_assets, stage_assets
from .mux import MuxError, mux

RUN_FORMAT = "explainer-reel-kit/run@1"
STAGES = ("capture", "diagram", "assets", "voice", "deck", "export", "clips", "mux")  # slides の段
INTERACTIVE_STAGES = STAGES + ("verify",)  # interactive の段（書き出しの段の中身が違い、検証の段がある）
ALL_STAGES = INTERACTIVE_STAGES  # --from に書ける段の名前
STAGE_TITLES = {
    "capture": "Web 画面の撮影",
    "diagram": "説明図を描く",
    "assets": "素材をまとめる",
    "voice": "ナレーション",
    "deck": "スライド",
    "export": "書き出し（PowerPoint）",
    "clips": "動画クリップを重ねる",
    "mux": "音声の合成",
    "verify": "検証",
}
SILENT_VOICE_TITLE = "音なし（音声合成エンジンを使わず、文の時刻だけを決める）"
INTERACTIVE_TITLES = {"export": "書き出し（コード描画。PowerPoint を使わない）", "verify": "検証（interactive）"}
JST = timezone(timedelta(hours=9))


class MakeError(Exception):
    """引数・台本の誤りで始められない（終了コード 2）。"""

    exit_code = 2


class MakeStop(MakeError):
    """前提が足りない・社外秘の確かめで止めた・段が失敗した（終了コード 1）。"""

    exit_code = 1


class MakeInterrupted(KeyboardInterrupt):
    """人が Ctrl+C で止めた（終了コード 130）。run.json に記録し、続きから作るコマンドを表示した後に起こす。"""


class StageFailed(Exception):
    def __init__(self, stage: str, message: str, exit_code: int = 1):
        super().__init__(message)
        self.stage = stage
        self.exit_code = exit_code  # 2: scenes.yaml などの誤り（段の途中で見つけたとき）


def _flag(name: str | None, default: Any = None, *, resume: bool = True, **kw: Any) -> Any:
    """MakeOptions の項目。name は ``erkit make`` の引数の名前で、続きのコマンド（``Maker.command``）はここから作る。

    name=None は、続きのコマンドに書かないもの。resume=False は、``--from`` のときは書かないもの（出力フォルダで決まる）。
    """
    if "default_factory" not in kw:
        kw["default"] = default
    return field(metadata={"flag": name, "resume": resume}, **kw)


@dataclass
class MakeOptions:
    """``erkit make`` の指定。項目を足すときは ``_flag`` で引数の名前を書く（続きのコマンドから漏れないように）。"""

    storyboard: Path = field(metadata={"flag": None})   # 位置の引数（続きのコマンドのはじめに書く）
    serve: Path | None = _flag("--serve")
    label: str | None = _flag("--label", resume=False)
    output_root: Path | None = _flag("--output-root", resume=False)
    out_dir: Path | None = _flag("--out-dir", resume=False)  # 新しく作る出力フォルダ、または --from で再開するフォルダ
    config: Path | None = _flag("--config")   # 設定ファイルを引数で選んだとき（中身は KitConfig で渡す）
    captures_root: Path | None = _flag("--captures-root")
    assets_root: Path | None = _flag("--assets-root")
    actions: Path | None = _flag("--actions")
    url_map: list[tuple[str, str]] = _flag("--url-map", default_factory=list)
    channel: str | None = _flag("--channel")
    executable: str | None = _flag("--executable")
    silent: bool = _flag("--silent", False)   # 音なし（音声合成エンジンを使わない）。台本の reel.silent でも
    engine: str | None = _flag("--engine")
    engine_url: str | None = _flag("--engine-url")
    speaker: int | str | None = _flag("--speaker")   # style id、Google Vids の声は名前
    vids_dir: Path | None = _flag("--vids-dir")   # Google Vids の声を取り込んだフォルダ（None なら <出力先のルート>/vids/<id>/<声>）
    dictionaries: list[str] | None = _flag("--dictionary")  # None なら設定の voice.dictionaries
    reuse_run: Path | None = _flag("--reuse-run")  # 前の出力フォルダ。その work/narration の WAV を使い回し、変わった段落だけ合成する
    render_mode: str | None = _flag("--render-mode")  # slides / interactive。台本の reel.render_mode より優先（None なら台本・既定）
    allow_placeholders: bool = _flag("--allow-placeholders", False)
    no_capture: bool = _flag("--no-capture", False)  # 撮影せず、撮影素材のフォルダにある画像を使う
    offline: bool = _flag("--offline", False)
    force: bool = _flag("--force", False)
    from_stage: str | None = _flag(None)   # 続きのコマンドの --from は、止まった段から決める
    dry_run: bool = _flag(None, False)
    ffmpeg: str = _flag(None, "ffmpeg")    # この 3 つは引数に無い（テスト用）
    ffprobe: str = _flag(None, "ffprobe")
    platform: str | None = _flag(None)


def quote_arg(text: str, platform: str | None = None) -> str:
    """表示するコマンドの引数を、そのまま貼れる形に囲む（Windows は PowerShell、ほかは sh）。

    PowerShell では、ふつうは "…" で囲む（コマンド プロンプトでも同じ意味になる）。"…" の中で働く文字（$・`・引用符）が
    あるときだけ '…' にして、中の引用符を 2 つ重ねる（PowerShell は ‘ ’ なども引用符とみなす）。
    """
    if not is_windows(platform):
        return shlex.quote(text)
    if re.fullmatch(r"--?[A-Za-z-]+|[A-Za-z0-9_.:=/\\+][A-Za-z0-9_.:=/\\+-]*", text):
        return text   # - で始まり . や : を含むものは、囲まないと PowerShell が 2 つに分けることがある
    if re.search(r'[$`"“”„]', text):
        return "'" + re.sub(r"(['‘’‚‛])", r"\1\1", text) + "'"
    return f'"{text}"'


@dataclass
class Hooks:
    """外の仕組みを差し替える口（テスト用。既定は本物）。"""

    capture: Callable[..., dict[str, Any]] | None = None
    diagram: Callable[..., dict[str, Any]] | None = None
    engine: TTSEngine | None = None
    transport: Any = None
    exporter: Exporter | None = None
    checks: Callable[["Maker", list[str]], list[tuple[str, str | None]]] | None = None
    now: Callable[[], datetime] | None = None


@dataclass
class MakeResult:
    status: str  # done / needs_export / dry_run（interactive の検証が要確認でも done。run.json の stages.verify を見る）
    out_dir: Path | None
    run: dict[str, Any] = field(default_factory=dict)
    next_steps: list[str] = field(default_factory=list)


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _folder_part(text: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", text).strip()
    return re.sub(r"\s+", "-", s)


def unique_dir(root: Path, name: str) -> Path:
    p = root / name
    n = 2
    while p.exists():
        p = root / f"{name}-{n}"
        n += 1
    return p


def web_scenes(doc: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for s in doc["scenes"] if (s.get("image") or {}).get("source") == "web"]


def diagram_scenes(doc: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for s in doc["scenes"] if (s.get("image") or {}).get("source") == "generated"
            and (s.get("capture") or {}).get("tool") == "html"]


class Maker:
    def __init__(self, opts: MakeOptions, cfg: kit_config.KitConfig | None = None, hooks: Hooks | None = None,
                 log: Callable[[str], None] = print):
        if opts.out_dir is not None:   # 相対パスの --out-dir でも、絶対パスと同じ結果にする
            opts = dataclasses.replace(opts, out_dir=Path(opts.out_dir).resolve())
        self.o = opts
        self.cfg = cfg or kit_config.KitConfig()
        self.h = hooks or Hooks()
        self.log = log
        self.storyboard = Path(opts.storyboard)
        if opts.from_stage is not None and opts.from_stage not in ALL_STAGES:
            raise MakeError(f"--from には {' / '.join(ALL_STAGES)} のどれかを指定してください")
        if not self.storyboard.is_file():
            raise MakeError(f"台本がありません: {self.storyboard}")
        try:
            self.doc = sb.load_storyboard(self.storyboard)
        except (sb.ConversionError, OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
            raise MakeError(f"台本を読めません: {self.storyboard}: {e}") from e
        rep = sb.validate_storyboard(self.doc, base_dir=self.storyboard.parent)
        errors = [e for e in rep.errors if not e.startswith("[image]")]  # manual の画像は素材の段で確かめる
        if errors:
            raise MakeError("台本が検証を通りません（erkit check で確かめてください）:\n  " + "\n  ".join(errors))
        try:
            self.render_mode, self.render_mode_source = resolve_render_mode(opts.render_mode, self.doc)
        except InteractiveError as e:
            raise MakeError(str(e)) from e
        if sb.is_vertical(self.doc) and self.render_mode != "interactive":
            raise MakeError('縦長（aspect: "9:16"）は --render-mode slides では作れません（PowerPoint のスライドは横長のため）。'
                            "--render-mode を外すか interactive にしてください")
        self.reel = self.doc["reel"]
        self.reel_id = self.reel["id"]
        self.stem = self.reel["output_name"]
        self.confidentiality = sb.confidentiality(self.doc)
        self.output_root = kit_config.output_root(self.cfg, opts.output_root)
        if opts.from_stage is not None:
            self._resume_render_mode()
        if opts.from_stage is not None and opts.from_stage not in self.stages:
            raise MakeError(f"--from {opts.from_stage} は interactive のときだけ使えます"
                            f"（slides の段: {' / '.join(STAGES)}）")
        self.captures_root = kit_config.captures_root(self.cfg, opts.captures_root)
        self.captures_dir = self.captures_root / "web" / _folder_part(self.reel_id)
        self.actions_path = Path(opts.actions) if opts.actions else \
            self.storyboard.resolve().parent / f"{self.reel_id}.actions.yaml"
        try:
            self.narration_input = storyboard_to_narration_input(
                self.doc, default_speaker=self.cfg.voice_speaker, default_engine=self.cfg.voice_engine, engine=opts.engine)
        except AdapterError as e:
            raise MakeError(str(e)) from e
        self.silent, self.silent_source = self._resolve_silent()
        self.engine_name = opts.engine or self.narration_input.get("engine") or self.cfg.voice_engine
        self.vids: vids.VidsSettings | None = None   # Google Vids の声で作るときの、声と速さ
        if not self.silent:
            self._resolve_voice()
        self.speaker: int | str | None = self.narration_input["speaker"]
        self.credit = self.cfg.credit_for(self.speaker) if self.vids is None else None
        if self.silent:   # 声が無いので、声・エンジン・クレジットは記録に書かない
            self.speaker, self.engine_name, self.credit = None, SILENT_ENGINE, None
        if opts.reuse_run is not None and not (Path(opts.reuse_run) / "work" / "narration" / "durations.json").is_file():
            raise MakeError(f"--reuse-run のフォルダに work/narration/durations.json がありません: {opts.reuse_run}")
        self.out_dir: Path | None = None
        self.run: dict[str, Any] = {}
        self._engine: TTSEngine | None = self.h.engine
        from . import clips as clips_mod

        self.clips_path = clips_mod.definition_path(self.storyboard, self.reel_id)
        self.clip_specs: list[Any] | None = None   # 合成の前に確かめた動画クリップ（定義が無ければ None）

    def _resolve_voice(self) -> None:
        """声の方法ごとの、声と速さ。Google Vids とほかの声では、声の書き方と使える引数が違う。"""
        o = self.o
        if self.engine_name != vids.VIDS_ENGINE:
            if o.vids_dir is not None:
                raise MakeError("--vids-dir は声の方法が google-vids のときだけ使えます（台本の voice.engine か --engine）")
            if o.speaker is not None:
                if not isinstance(o.speaker, int):
                    raise MakeError(f"--speaker '{o.speaker}' は声の名前です。{self.engine_name} の声は style id（数字）で指定してください"
                                    "（erkit voice list で一覧）。Google Vids の声なら --engine google-vids を付けます")
                self.narration_input["speaker"] = o.speaker
            return
        given = [flag for flag, v in (("--engine-url", o.engine_url), ("--dictionary", o.dictionaries)) if v is not None]
        if given:
            raise MakeError(f"{'・'.join(given)} は Google Vids の声では使いません（取り込んだ音から作るため。"
                            "読み辞書は erkit voice vids-export で当てます）")
        voice = self.reel.get("voice") or {}
        if o.engine and (voice.get("engine") or self.cfg.voice_engine) != vids.VIDS_ENGINE:
            voice = {}   # 台本の声と速さは、台本に書いた別の方法のもの
        try:
            self.vids = vids.resolve_settings(voice, self.cfg, o.speaker)
        except NarrationError as e:
            raise MakeError(str(e)) from e
        self.narration_input.update(speaker=self.vids.speaker, speed=self.vids.speed)

    @property
    def vids_dir(self) -> Path:
        assert self.vids is not None
        return Path(self.o.vids_dir) if self.o.vids_dir else vids.voice_dir(self.output_root, self.reel_id, self.vids.speaker)

    # ------------------------------------------------------------ 名前・段

    def now(self) -> datetime:
        return (self.h.now or (lambda: datetime.now(JST)))()

    def iso(self) -> str:
        return self.now().isoformat(timespec="seconds")

    def new_dir_name(self) -> str:
        parts = [self.now().strftime("%Y%m%d"), _folder_part(self.reel_id)]
        if self.o.label:
            parts.append(_folder_part(self.o.label))
        return "_".join(p for p in parts if p)

    @property
    def interactive(self) -> bool:
        return self.render_mode == "interactive"

    @property
    def stages(self) -> tuple[str, ...]:
        """この映像の作り方の段（slides: STAGES、interactive: 検証の段まで）。"""
        return INTERACTIVE_STAGES if self.interactive else STAGES

    def title(self, name: str) -> str:
        if name == "voice" and self.silent:
            return SILENT_VOICE_TITLE
        return (INTERACTIVE_TITLES.get(name) if self.interactive else None) or STAGE_TITLES[name]

    def stage_needed(self, name: str) -> tuple[bool, str]:
        """(実行するか, しない理由)。"""
        if name == "capture" and not web_scenes(self.doc):
            return False, "Web の撮影をするシーンがない"
        if name == "capture" and self.o.assets_root is not None:
            return False, "--assets-root の画像を使う"
        if name == "capture" and self.o.no_capture:
            return False, f"--no-capture（{self.captures_dir} にある画像を使う）"
        if name == "diagram" and not diagram_scenes(self.doc):
            return False, "HTML の説明図のシーンがない"
        if name in ("export", "clips", "mux") and not self.interactive and self.h.exporter is None \
                and not is_windows(self.o.platform):
            return False, "Windows 以外（書き出しは PowerPoint のデスクトップ版で行う）"
        if name == "clips" and not self.clips_path.is_file():
            return False, f"動画クリップの定義が無い（{self.clips_path.parent.name}/{self.clips_path.name}）"
        return True, ""

    def stages_to_run(self) -> list[str]:
        start = self.stages.index(self.o.from_stage) if self.o.from_stage else 0
        return list(self.stages[start:])

    def command(self, from_stage: str | None = None) -> str:
        """同じ指定で作るコマンド。from_stage を渡すと、この出力フォルダの続きから作るコマンド。

        結果に関わる指定（MakeOptions の、引数のある項目）はすべて書く。書き忘れると、続きだけ別の声や別の画像になるため。
        """
        parts = ["erkit", "make", str(self.storyboard)]
        resuming = bool(from_stage) and self.out_dir is not None
        if from_stage:
            parts += ["--from", from_stage]
        if resuming:
            parts += ["--out-dir", str(self.out_dir)]
        for f in dataclasses.fields(self.o):
            flag, value = f.metadata["flag"], getattr(self.o, f.name)
            if flag is None or value is None or value is False or (resuming and not f.metadata["resume"]):
                continue
            if value is True:
                parts.append(flag)
                continue
            for v in value if isinstance(value, list) else [value]:
                text = "=".join(v) if isinstance(v, tuple) else str(v)   # --url-map は 旧=新
                parts += [f"{flag}={text}"] if text.startswith("-") else [flag, text]
        return " ".join(quote_arg(p) for p in parts)

    # ------------------------------------------------------------ ネットワークの確かめ

    def engine_url(self) -> str:
        url = self.o.engine_url or self.narration_input.get("engine_url") or self.cfg.voice_url
        if url:
            return url
        from ..narration.tts import default_url

        return default_url(self.engine_name) or ""

    def capture_urls(self) -> dict[str, str]:
        """撮影する URL（--url-map と --serve で置き換えた後）。"""
        from ..capture.web.capture import map_url

        base = "http://127.0.0.1:1/" if self.o.serve is not None else None
        out = {}
        for sc in web_scenes(self.doc):
            url = (sc.get("capture") or {}).get("url")
            if isinstance(url, str):
                out[sc["id"]] = map_url(url, self.o.url_map, base)
        return out

    def network_checks(self, stages: Sequence[str]) -> list[dict[str, Any]]:
        checks: list[dict[str, Any]] = []
        if "voice" in stages and self.silent:
            checks.append({"item": "音声", "value": "なし（音声合成エンジンを使わない）", "ok": True})
        elif "voice" in stages and self.vids is not None:
            # 取り込んだ音を読むだけで、ここでは何も送らない。ただし原稿は Google に渡っているので、社外秘の台本では使わない
            ok = self.confidentiality == sb.GENERAL
            checks.append({"item": f"声（{self.engine_name}）", "ok": ok, "value": "取り込んだ音（この PC のファイル）" if ok
                           else "原稿を Google に渡す方法"})
        elif "voice" in stages:
            url = self.engine_url()
            checks.append({"item": f"音声合成エンジン（{self.engine_name}）", "value": url, "ok": is_local_url(url)})
        run_capture = "capture" in stages and self.stage_needed("capture")[0]
        if run_capture:
            for sid, url in self.capture_urls().items():
                checks.append({"item": f"撮影の URL（{sid}）", "value": url, "ok": is_local_url(url)})
        if "diagram" in stages and self.stage_needed("diagram")[0]:
            checks.append({"item": "説明図", "value": "ネットワークを止めて描く", "ok": True})
        if self.interactive and ("export" in stages or "verify" in stages):
            checks.append({"item": "コード描画（interactive）",
                           "value": "ネットワークを使わない（静止画は台本のフォルダと出力フォルダの中だけ）", "ok": True})
        if "clips" in stages and self.clips_path.is_file():
            from . import clips as clips_mod

            try:
                refs = [c.ref for c in clips_mod.load_definition(self.clips_path)]
            except clips_mod.ClipsError:
                refs = []   # 形の誤りは合成の前の確かめ（precheck）で止める
            outside = [r for r in refs if clips_mod.is_outside_pc(r)]
            checks.append({"item": "動画クリップ", "value": ", ".join(outside) if outside else "この PC のファイル",
                           "ok": not outside})
        checks.append({"item": "LLM", "value": "使わない（erkit make は台本を読むだけ）", "ok": True})
        return checks

    @property
    def network_reasons(self) -> list[str]:
        return (["--offline"] if self.o.offline else []) + \
            (["社外秘（confidential）の台本"] if self.confidentiality != sb.GENERAL else [])

    def guard_network(self, stages: Sequence[str]) -> list[dict[str, Any]] | None:
        """社外秘・--offline の確かめ。外へ出る設定があれば理由を表示して MakeStop。"""
        if not self.network_reasons:
            return None
        checks = self.network_checks(stages)
        bad = [c for c in checks if not c["ok"]]
        why = "・".join(self.network_reasons)
        if bad:
            self.log(f"[make] {why}のため、この PC の外へ出る設定では作りません（何も作っていません）:")
            for c in bad:
                self.log(f"  - {c['item']}: {c['value']}")
            self.log("  音声合成エンジンはこの PC で動かし（127.0.0.1）、撮影する Web ツールはこの PC で配信してください"
                     "（--serve か、capture.url を 127.0.0.1 に）。")
            if self.confidentiality != sb.GENERAL:
                self.log("  公開済みの情報・一般的な知識だけの台本なら、台本の reel.confidentiality を general にしてください")
            raise MakeStop(f"{why}: この PC の外へ出る設定があります: " + ", ".join(f"{c['item']}={c['value']}" for c in bad))
        self.log(f"[make] {why}: " + "、".join(f"{c['item']}={c['value']}" for c in checks) + " — ok")
        return checks

    # ------------------------------------------------------------ 前提の確かめ

    def engine(self) -> TTSEngine:
        if self._engine is None:
            kwargs: dict[str, Any] = {}
            if self.h.transport is not None:
                kwargs["transport"] = self.h.transport
            self._engine = get_engine(self.engine_name, self.engine_url(), **kwargs)
        return self._engine

    def default_checks(self, stages: list[str]) -> list[tuple[str, str | None]]:
        from .. import doctor

        out: list[tuple[str, str | None]] = []
        browser = ("capture" in stages and self.stage_needed("capture")[0]) or \
                  ("diagram" in stages and self.stage_needed("diagram")[0])
        if browser and (self.h.capture is None or self.h.diagram is None):
            r = doctor.check_browser(self.o.channel, self.o.executable)
            out.append((r.name, None if r.ok else f"{r.detail}。{r.hint}"))
        if "capture" in stages and self.stage_needed("capture")[0]:
            out.append(("Web の操作定義", None if self.actions_path.is_file() else
                        f"{self.actions_path} がありません（erkit record で作るか、--actions で指定）"))
        if "voice" in stages and self.vids is not None:
            try:
                vids.ready_voice(self.vids_dir, vids.storyboard_sentences(self.doc), self.vids.speaker, self.storyboard)
                msg = None
            except NarrationError as e:
                msg = str(e)
            out.append((f"取り込んだ Google Vids の声（{self.vids.speaker}）", msg))
        elif "voice" in stages and not self.silent:
            try:
                eng = self.engine()
                eng.check()
                voices = eng.voices()
                msg = None if any(v.style_id == self.speaker for v in voices) else (
                    f"声 {self.speaker} がエンジンにありません（erkit voice list で確かめ、--speaker か config/kit.yaml の voice.speaker で指定）")
            except NarrationError as e:
                msg = f"{e}。{doctor.HINTS['engine']}"
            out.append((f"音声合成エンジン（{self.engine_url()}）と声 {self.speaker}", msg))
        if "export" in stages and self.interactive:   # PowerPoint は確かめない（使わない）
            r = doctor.check_interactive()
            out.append((r.name, None if r.status == doctor.OK else f"{r.detail}。{r.hint}"))
        elif "export" in stages and self.stage_needed("export")[0] and self.h.exporter is None:
            r = doctor.check_powerpoint(self.o.platform)
            out.append((r.name, None if r.ok else f"{r.detail}。{r.hint}"))
        if ("mux" in stages and self.stage_needed("mux")[0]) or (self.interactive and "export" in stages) \
                or ("clips" in stages and self.stage_needed("clips")[0]) or ("voice" in stages and self.vids is not None):
            r = doctor.check_ffmpeg(self.o.ffmpeg, self.o.ffprobe)
            out.append((r.name, None if r.ok else f"{r.detail}。{r.hint}"))
        return out

    def checks(self, stages: list[str]) -> list[tuple[str, str | None]]:
        return (self.h.checks or Maker.default_checks)(self, stages)

    # ------------------------------------------------------------ 計画（--dry-run）

    def plan_lines(self, stages: list[str]) -> list[str]:
        out = self.o.out_dir or (self.output_root / "<日付>_" f"{self.reel_id}")
        work = Path(out) / "work"
        io = {
            "capture": (str(self.actions_path), str(self.captures_dir)),
            "diagram": (", ".join((s.get("capture") or {}).get("src", "") for s in diagram_scenes(self.doc)), str(work / "diagram")),
            "assets": ("撮影・説明図・台本のフォルダ", str(work / "assets")),
            "voice": ("台本（音なし）" if self.silent else f"取り込んだ音 {self.vids_dir}・声 {self.speaker}" if self.vids is not None
                      else f"{self.engine_name} {self.engine_url()}・声 {self.speaker}",
                      str(work / "narration" / "durations.json")),
            "deck": ("台本・素材・durations.json", str(Path(out) / f"{self.stem}.pptx")),
            "export": ("PowerPoint（COM）", str(work / f"{self.stem}.silent.mp4")),
            "clips": (f"{work / (self.stem + '.silent.mp4')}・{self.clips_path}",
                      f"{work / (self.stem + '.clips.mp4')}・{work / 'clips.json'}"),
            "mux": ("ffmpeg", str(Path(out) / f"{self.stem}.mp4")),
        }
        if self.interactive:
            sdir = self.scenes_dir()
            io["export"] = (f"台本・.pptx のスライドの時刻・durations.json・場面の指定（{sdir or '無し。すべて既定の場面'}）",
                            f"{work / (self.stem + '.silent.mp4')}・{Path(out) / (self.stem + '.srt')}")
            io["verify"] = (str(Path(out) / f"{self.stem}.mp4"), str(Path(out) / "checks" / "検証結果.md"))
        lines = [f"  映像の作り方: {self.render_mode}（{self.mode_source_text()}）"]
        for i, name in enumerate(stages, 1):
            need, why = self.stage_needed(name)
            lines.append(f"  {i}. {name}（{self.title(name)}）" + ("" if need else f" — 省略: {why}"))
            if need:
                lines.append(f"       入力: {io[name][0]}")
                lines.append(f"       出力: {io[name][1]}")
        return lines

    # ------------------------------------------------------------ 記録

    def write_run(self) -> None:
        assert self.out_dir is not None
        (self.out_dir / "run.json").write_text(json.dumps(self.run, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def stage_record(self, name: str, **info: Any) -> None:
        self.run["stages"][name] = {"title": self.title(name), **info}
        self.write_run()

    # 0.5.1 より前の記録（warnings_added が無い）で、段の警告を見分ける文の始まり
    LEGACY_WARNING_PREFIX = {"verify": "検証が要確認です（"}

    def drop_old_warnings(self, name: str, n_warn: int) -> None:
        """--from でやり直した段が終わったら、その段の前回の警告を warnings から外す（1 つずつ。ほかの段の警告は残す）。"""
        pending = self.run.get("pending_warnings")
        if not isinstance(pending, dict):
            return
        prev = pending.pop(name, None)
        if not pending:
            self.run.pop("pending_warnings", None)
        if not isinstance(prev, list):
            return
        warns = self.run["warnings"]
        head, keep_tail = list(warns[:n_warn]), warns[n_warn:]   # 今回の段が足した分（n_warn から後）は残す
        for w in prev:
            if w in head:
                head.remove(w)
        self.run["warnings"] = head + keep_tail

    def _resolve_silent(self) -> tuple[bool, str]:
        """音なしで作るか: ``--silent`` か台本の ``reel.silent: true`` のときだけ。声の指定と一緒なら止める。

        ``--from`` は前回と同じにする（声ありの続きを音なしで、音なしの続きを声ありで作らない）。
        """
        source = "command" if self.o.silent else "storyboard" if sb.is_silent(self.doc) else "default"
        silent = source != "default"
        if silent:
            given = [flag for flag, v in (("--engine", self.o.engine), ("--engine-url", self.o.engine_url),
                                          ("--speaker", self.o.speaker), ("--dictionary", self.o.dictionaries),
                                          ("--vids-dir", self.o.vids_dir),
                                          ("--reuse-run", self.o.reuse_run)) if v is not None]
            if given:
                raise MakeError(f"音なし（{'--silent' if self.o.silent else '台本の silent: true'}）と {'・'.join(given)} は"
                                "一緒に指定できません（声を使わないため）。どちらかを外してください")
        if self.o.from_stage is None:
            return silent, source
        try:
            d = self._previous_run()
        except MakeError:
            return silent, source   # 前回の実行が無い。記録を作る所で同じ理由で止まる
        try:
            prev = bool((json.loads((d / "run.json").read_text(encoding="utf-8")).get("silent") or {}).get("value"))
        except (OSError, json.JSONDecodeError) as e:
            raise MakeError(f"前回の実行の記録を読めません: {d / 'run.json'}: {e}") from e
        if prev != silent:
            raise MakeError(f"前回の実行（{d}）は{'音なし' if prev else '声あり'}で、今回の指定は{'音なし' if silent else '声あり'}です。"
                            + ("前回と同じに作るなら --silent を付けてください。" if prev else "")
                            + f"変えるなら、--from を付けずに新しい出力フォルダで作り直してください（{d} は書き換えていません）")
        return silent, source

    def silent_source_text(self) -> str:
        return {"command": "--silent", "storyboard": "台本の silent: true"}.get(self.silent_source, "既定")

    def voice_text(self) -> str:
        """表示に使う、声の説明。"""
        if self.silent:
            return f"なし（{self.silent_source_text()}。音声合成エンジンを使わない）"
        if self.vids is not None:
            return f"{self.speaker}（{self.engine_name}、{self.vids.speed:g} 倍。取り込んだ音: {self.vids_dir}）"
        return f"{self.speaker}（{self.engine_name} {self.engine_url()}）" + (f"　クレジット: {self.credit}" if self.credit else "")

    def _resume_render_mode(self) -> None:
        """--from: 作り方は前回の run.json の render_mode を使う。--render-mode が前回と違えば止める（何も書き換えない）。"""
        try:
            d = self._previous_run()
        except MakeError:
            return   # 前回の実行が無い（--dry-run など）。再開するときは、記録を作る所で同じ理由で止まる
        try:
            prev = (json.loads((d / "run.json").read_text(encoding="utf-8")).get("render_mode") or {}).get("mode")
        except (OSError, json.JSONDecodeError) as e:
            raise MakeError(f"前回の実行の記録を読めません: {d / 'run.json'}: {e}") from e
        if prev not in ("slides", "interactive"):
            return   # 0.3.0 より前の記録（作り方が書かれていない）は、今までどおり
        if self.o.render_mode is None:
            self.render_mode, self.render_mode_source = prev, "previous"
        elif self.o.render_mode != prev:
            raise MakeError(f"前回の実行（{d}）は {prev} で作っています。--render-mode {self.o.render_mode} で作るなら、"
                            f"--from を付けずに、新しい出力フォルダで作り直してください（{d} は書き換えていません）")

    def _previous_run(self) -> Path:
        """--from: 再開する出力フォルダ（--out-dir、無ければ出力先のルートで、この台本の最後の実行）。"""
        if self.o.out_dir is not None:
            d = Path(self.o.out_dir)
            if not (d / "run.json").is_file():
                raise MakeError(f"再開する実行の記録がありません: {d / 'run.json'}")
            return d
        hits = []
        if self.output_root.is_dir():
            for rj in self.output_root.glob(f"*_{_folder_part(self.reel_id)}*/run.json"):
                try:
                    data = json.loads(rj.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if data.get("format") == RUN_FORMAT and data.get("reel_id") == self.reel_id:
                    hits.append((data.get("started_at") or "", rj.parent))
        if not hits:
            raise MakeError(f"再開できる前回の実行がありません（{self.output_root} に {self.reel_id} の run.json が無い）。"
                            "--from を付けずに実行するか、--out-dir で前回の出力フォルダを指定してください")
        return sorted(hits)[-1][1]

    def _start_record(self, stages: list[str], network: list[dict[str, Any]] | None,
                      prereq: dict[str, str]) -> None:
        if self.o.from_stage:
            self.out_dir = self._previous_run()
            self.run = json.loads((self.out_dir / "run.json").read_text(encoding="utf-8"))
            if self.run.get("reel_id") != self.reel_id:
                raise MakeError(f"{self.out_dir} は別の台本（{self.run.get('reel_id')}）の実行です")
            done = self.run.get("stages", {})
            before = self.stages[:self.stages.index(self.o.from_stage)]
            for name in before:
                if name == "clips" and name not in done and not self.clips_path.is_file():
                    continue   # 0.5.0 より前の実行（動画クリップの段が無い）。定義が無ければ要らない
                if (done.get(name) or {}).get("status") not in ("ok", "skipped"):
                    raise MakeError(f"前回の実行で {name} が終わっていないため、--from {self.o.from_stage} からは再開できません"
                                    f"（--from {name} を使ってください）")
            # やり直す段の、前回の警告（成功したら run.json の warnings から外す。ほかの段の警告は残す）
            # やり直す段の、まだ外していない前回の警告（pending_warnings）。段が成功するまで run.json に持ち続ける
            # （途中の段で失敗しても、次の --from で見分けられる）。前の回から持ち越した分があれば、そちらを使う
            pending = self.run.get("pending_warnings") if isinstance(self.run.get("pending_warnings"), dict) else {}
            keep: dict[str, list[str]] = {}
            for k, v in done.items():
                if k in before:
                    continue
                if isinstance(pending.get(k), list):
                    keep[k] = list(pending[k])
                elif isinstance(v, dict) and isinstance(v.get("warnings_added"), list):
                    keep[k] = list(v["warnings_added"])
                elif k in self.LEGACY_WARNING_PREFIX:   # 0.5.1 より前の記録: 段の警告を文の始まりで見分ける
                    keep[k] = [w for w in self.run.get("warnings") or []
                               if w.startswith(self.LEGACY_WARNING_PREFIX[k])]
            for k, v in pending.items():   # 前の回で、まだ段まで届いていない分
                if k not in keep and isinstance(v, list):
                    keep[k] = list(v)
            keep = {k: v for k, v in keep.items() if v}
            if keep:
                self.run["pending_warnings"] = keep
            else:
                self.run.pop("pending_warnings", None)
            self.run["stages"] = {k: v for k, v in done.items() if k in before}
            self.run.setdefault("resumed", []).append({"from": self.o.from_stage, "at": self.iso()})
            self.run.update(status="running", finished_at=None, error=None, resume=None)
        else:
            root = Path(self.o.out_dir) if self.o.out_dir else unique_dir(self.output_root, self.new_dir_name())
            if root.exists() and any(root.iterdir()):
                raise MakeError(f"--out-dir のフォルダが空ではありません: {root}（再開なら --from を付ける）")
            self.out_dir = root
            self.out_dir.mkdir(parents=True, exist_ok=True)
            self.run = {
                "format": RUN_FORMAT, "erkit": __version__,
                "reel_id": self.reel_id, "title": self.reel["title"], "kind": self.reel["kind"],
                "label": self.o.label,
                "storyboard": {"path": str(self.storyboard.resolve()), "sha256": _sha256(self.storyboard)},
                "output_dir": str(self.out_dir.resolve()),
                "captures_dir": str(self.captures_dir),
                "started_at": self.iso(), "finished_at": None, "status": "running", "error": None, "resume": None,
                "stages": {}, "files": {}, "warnings": [],
            }
        self.run.update(
            confidentiality=self.confidentiality,
            offline=self.o.offline,
            network_checks=network,
            silent={"value": self.silent, "source": self.silent_source},
            engine=None if self.silent else {"name": self.engine_name, "url": self.engine_url()} if self.vids is None else
            {"name": self.engine_name, "url": None, "dir": str(self.vids_dir), "speed": self.vids.speed},
            render_mode={"mode": self.render_mode, "source": self.render_mode_source},
            speaker=self.speaker, credit=self.credit,
            prereq=prereq, command=self.command(),
        )
        (self.out_dir / "work").mkdir(parents=True, exist_ok=True)
        self.write_run()

    # ------------------------------------------------------------ 実行

    def execute(self) -> MakeResult:
        stages = self.stages_to_run()
        self.log(f"[make] {self.storyboard}（{self.reel_id}、区分: {self.confidentiality}）")
        network = self.guard_network(stages)
        self.log(f"[make] 映像の作り方: {self.render_mode}（{self.mode_source_text()}）")
        if self.silent:
            self.log(f"[make] 音声: なし（{self.silent_source_text()}）。ナレーションの文は、字幕と場面の長さにだけ使います")
        scenes_check = self.precheck(stages)
        self.precheck_clips(stages)

        if self.o.dry_run:
            self.log("[dry-run] 何も実行しません")
            self.log(f"  出力先のルート: {self.output_root}　撮影素材: {self.captures_dir}")
            self.log(f"  声: {self.voice_text()}")
            names = [label for label, _ in self.checks(stages)] if self.h.checks else None
            self.log("  実行の前に確かめるもの: " + ("、".join(names) if names else
                     ("ブラウザ・操作定義・音声合成エンジンと声・コード描画（Pillow・書体）・ffmpeg のうち、残りの段に要るもの"
                      "（PowerPoint は使わない）" if self.interactive else
                      "ブラウザ・操作定義・音声合成エンジンと声・PowerPoint・ffmpeg のうち、残りの段に要るもの")))
            for line in self.plan_lines(stages):
                self.log(line)
            from ..storyboard.duration import estimate
            guess = estimate(self.doc)
            if guess is not None:   # 見込みだけ。合否には入れない
                self.log(f"  {guess.line()}")
            return MakeResult("dry_run", None)

        missing, prereq = [], {}
        for label, msg in self.checks(stages):
            prereq[label] = "ok" if msg is None else msg
            if msg is not None:
                missing.append(f"{label}: {msg}")
        if missing:
            self.log("[make] 足りないものがあるため、何も作らずに止めました:")
            for m in missing:
                self.log(f"  - {m}")
            self.log("  そろえたら、もう一度: " + self.command(self.o.from_stage))
            self.log("  まとめて確かめる: erkit doctor")
            raise MakeStop("前提が足りません: " + " / ".join(missing))
        if prereq:
            self.log("[make] 前提: " + "、".join(prereq) + " — ok")

        self.take_captures_lock(stages)   # 別の erkit が同じ撮影素材を使っていれば、ここで止める（何も作らない）
        try:
            self._start_record(stages, network, prereq)
        except BaseException:
            self.release_captures_lock()
            raise
        steps: list[str] = []
        try:
            if getattr(self, "_lock_warnings", None):
                self.run["warnings"] += self._lock_warnings   # 持ち主のいないロックを引き継いだ
                self.write_run()
            if scenes_check is not None:
                self.run["scenes_check"] = scenes_check
                self.write_run()
            assert self.out_dir is not None
            self.log(f"[make] 出力: {self.out_dir}")
            for name in stages:
                need, why = self.stage_needed(name)
                if not need:
                    self.stage_record(name, status="skipped", reason=why)
                    self.log(f"[{name}] 省略: {why}")
                    continue
                self.log(f"[{name}] {self.title(name)}")
                self.run["stages"][name] = {"title": self.title(name), "status": "running", "started_at": self.iso()}
                self.write_run()
                n_warn = len(self.run["warnings"])   # この段が足した警告の始まり
                try:
                    info = getattr(self, f"_stage_{name}")() or {}
                except StageFailed:
                    raise
                except (AssetsError, BuildError, NarrationError, ExportError, MuxError) as e:
                    raise StageFailed(name, str(e)) from e
                except InteractiveError as e:
                    raise StageFailed(name, str(e), e.exit_code) from e
                status = info.pop("stage_status", "ok")
                added = self.run["warnings"][n_warn:]
                self.drop_old_warnings(name, n_warn)
                self.stage_record(name, status=status, started_at=self.run["stages"][name]["started_at"],
                                  finished_at=self.iso(), warnings_added=added, **info)
                if name == "assets":
                    self.release_captures_lock()   # 撮影素材を使うのはここまで
            if self.stage_needed("export")[0]:
                self.run["status"] = "done"
                self.log(f"[make] できました: {self.out_dir / (self.stem + '.mp4')}")
                for line in self.done_lines():
                    self.log("  " + line)
            else:
                self.run["status"] = "needs_export"
                steps = self.manual_steps()
                self.run["next_steps"] = steps
                self.log("[make] .pptx まで作りました。Windows で次を実行すると MP4 になります:")
                for s in steps:
                    self.log("  " + s)
            return MakeResult(self.run["status"], self.out_dir, self.run, steps)
        except (KeyboardInterrupt, Exception) as e:
            if from_interrupt(e):   # 止めた後の片付けで起きた別の例外も、失敗ではなく中断として扱う
                self._interrupted(e)
                raise MakeInterrupted(self.run["error"]) from None
            if not isinstance(e, StageFailed):   # 想定外の失敗も記録してから上へ
                self.run.update(status="failed", error=f"{type(e).__name__}: {e}",
                                traceback=traceback.format_exc(limit=5))
                raise
            self.run["stages"][e.stage].update(status="failed", error=str(e), finished_at=self.iso())
            self.run.update(status="failed", error=f"{e.stage}: {e}", resume=self.command(e.stage))
            self.log(f"[make] 失敗した段: {e.stage}（{self.title(e.stage)}）")
            self.log(f"  理由: {e}")
            self.log(f"  直したら、そこから: {self.run['resume']}")
            if e.exit_code == 2:
                raise MakeError(f"{e.stage}: {e}") from e
            raise MakeStop(f"{e.stage}: {e}") from e
        finally:
            with hold_interrupt(drop=True):   # ここで Ctrl+C をもう一度押されても、記録は書く
                self.release_captures_lock()   # 失敗・中断でも外す
                self.run["finished_at"] = self.iso()
                self.write_run()

    def _interrupted(self, e: BaseException) -> None:
        """Ctrl+C で止めた段を記録し、続きから作るコマンドを表示する。"""
        with hold_interrupt(drop=True):
            stages, done = self.stages_to_run(), ("ok", "skipped", "needs_review")
            name = next((n for n in stages if self.run["stages"].get(n, {}).get("status") not in done), stages[-1])
            if self.run["stages"].get(name, {}).get("status") == "running":
                self.run["stages"][name].update(status="interrupted", finished_at=self.iso())
            self.run.update(status="interrupted", error=f"{name}: Ctrl+C で止めました", resume=self.command(name))
            self.write_run()
            self.log(f"[make] Ctrl+C で止めました: {name}（{self.title(name)}）")
            if name == "capture" and str(e):
                self.log(f"  {e}")
            self.log(f"  続きから作る: {self.run['resume']}")
            self.log({"capture": "  撮影は、はじめから撮り直します",
                      "voice": "  合成の終わったナレーションは、そのまま使います"}.get(name, "  この段は、はじめからやり直します"))

    # ------------------------------------------------------------ 撮影素材のロック

    def take_captures_lock(self, stages: Sequence[str]) -> None:
        """撮影・素材の段（撮影素材のフォルダを使う段）を実行するなら、そのフォルダにロックを置く。"""
        from ..capture import lock as lk

        self._captures_lock = None
        self._lock_warnings: list[str] = []
        if not any(n in stages and self.stage_needed(n)[0] for n in ("capture", "assets")):
            return
        try:
            self._captures_lock = lk.acquire(self.captures_dir, self.command(self.o.from_stage),
                                             warn=self._lock_warnings.append)
        except lk.CapturesBusy as e:
            self.log(f"[make] 何も作らずに止めました: {e}")
            raise MakeError(str(e)) from e
        for m in self._lock_warnings:
            self.log(f"[make] 注意: {m}")

    def release_captures_lock(self) -> None:
        lock = getattr(self, "_captures_lock", None)
        if lock is not None:
            def warn(m: str) -> None:
                self.log(f"[make] 注意: {m}")
                self.run.setdefault("warnings", []).append(m)
            lock.warn = warn
            lock.release()
            self._captures_lock = None

    def done_lines(self) -> list[str]:
        """できたときに表示する出力の一覧。"""
        files = self.run.get("files") or {}
        names = [("mp4", "動画"), ("pptx", "直すための PowerPoint"), ("srt", "字幕（SRT）")]
        out = [f"{label}: {files[key]}" for key, label in names if files.get(key)]
        if self.silent and files.get("mp4"):
            out.append(f"音声: なし（{self.silent_source_text()}）")
        ver = (self.run.get("stages") or {}).get("verify") or {}
        if ver.get("report") or ver.get("error"):
            state = "ok" if ver.get("ok") else ("要確認: " + "・".join(ver.get("failed") or []) if ver.get("failed")
                                                else "要確認")
            out.append(f"検証（{state}）: {ver.get('report') or ver.get('error')}")
        return out

    # ------------------------------------------------------------ interactive

    def mode_source_text(self) -> str:
        return {"command": "--render-mode", "storyboard": "台本の reel.render_mode", "default": "既定",
                "previous": "前回の実行（run.json）"}[self.render_mode_source]

    def scenes_dir(self) -> Path | None:
        from ..interactive.pipeline import scenes_dir_for

        try:
            return scenes_dir_for(self.storyboard, self.doc)
        except InteractiveError:
            return None

    def precheck(self, stages: Sequence[str]) -> dict[str, Any] | None:
        """interactive: scenes.yaml を出力フォルダを作る前（合成の前）に確かめる。誤りは MakeError（終了コード 2）。"""
        if not self.interactive or "export" not in stages:
            return None
        from ..interactive.pipeline import precheck_scenes

        try:
            return precheck_scenes(self.storyboard, self.doc, log=self.log)
        except InteractiveError as e:
            self.log(f"[make] 何も作っていません: {e}")
            if e.exit_code == 2:
                raise MakeError(str(e)) from e
            raise MakeStop(str(e)) from e

    def precheck_clips(self, stages: Sequence[str]) -> None:
        """動画クリップの定義と素材を、合成の前に確かめる（誤りは MakeError、終了コード 2）。定義が無ければ何もしない。"""
        if "clips" not in stages or not self.clips_path.is_file():
            return
        from . import clips as clips_mod

        custom: list[str] = []
        if self.interactive:
            custom = self.custom_scene_ids()
        try:
            res = clips_mod.validate(self.storyboard, self.doc, confidential=self.confidentiality != sb.GENERAL,
                                     custom_scenes=custom, ffprobe=self.o.ffprobe)
        except clips_mod.ClipsError as e:
            self.log(f"[make] 何も作っていません: {e}")
            if e.exit_code == 1:
                raise MakeStop(str(e)) from e
            raise MakeError(str(e)) from e
        assert res is not None
        self.clip_specs = res[1]
        self.log("[make] 動画クリップ: " + "、".join(
            f"{c.scene}（{c.path.name} の {c.start:g}〜{c.end:g} 秒）" for c in self.clip_specs) + " — ok")

    def custom_scene_ids(self) -> list[str]:
        """interactive で、場面の指定（scenes.yaml の場面・場面コード）があるシーンの id。"""
        sdir = self.scenes_dir()
        if sdir is None:
            return []
        out = {p.stem for p in Path(sdir).glob("*.py")}
        spec = Path(sdir) / "scenes.yaml"
        if spec.is_file():
            try:
                import yaml

                data = yaml.safe_load(spec.read_text(encoding="utf-8")) or {}
                out |= set((data.get("scenes") or {}).keys()) if isinstance(data.get("scenes"), dict) else set()
            except (OSError, ValueError):
                pass
        return sorted(str(x) for x in out)

    def manual_steps(self) -> list[str]:
        assert self.out_dir is not None
        pptx, silent = self.out_dir / f"{self.stem}.pptx", self.out_dir / "work" / f"{self.stem}.silent.mp4"
        return [f"# 1) PowerPoint で無音の MP4 に書き出す\n{manual_command(pptx, silent)}",
                f"# 2) 続きを作る（書き出しから）\n{self.command('export')}"]

    # ------------------------------------------------------------ 段

    @property
    def work(self) -> Path:
        assert self.out_dir is not None
        return self.out_dir / "work"

    def _stage_capture(self) -> dict[str, Any]:
        from ..capture.web import capture as wc

        fn = self.h.capture or wc.run_capture
        try:
            res = fn(self.storyboard, self.captures_dir, self.actions_path, None, self.o.url_map,
                     self.o.channel, self.o.executable, False, serve=self.o.serve, log=self.log)
        except wc.CaptureError as e:
            raise StageFailed("capture", str(e)) from e
        if res.get("failed"):
            bad = [f"{s.get('id')}: {s.get('error')}" for s in res.get("scenes", []) if s.get("status") == "failed"]
            raise StageFailed("capture", f"撮影に失敗したシーンが {res['failed']} 件あります: " + " / ".join(bad))
        return {"ok": res.get("ok"), "out": str(self.captures_dir)}

    def _stage_diagram(self) -> dict[str, Any]:
        from .. import diagram as dg

        fn = self.h.diagram or dg.run_diagram
        out = self.work / "diagram"
        try:
            res = fn(self.storyboard, out, None, self.o.channel, self.o.executable, log=self.log)
        except dg.DiagramError as e:
            raise StageFailed("diagram", str(e)) from e
        if res.get("failed"):
            bad = [f"{s.get('id')}: {s.get('error')}" for s in res.get("scenes", []) if s.get("status") == "failed"]
            raise StageFailed("diagram", f"描けなかった説明図が {res['failed']} 件あります: " + " / ".join(bad))
        return {"ok": res.get("ok"), "out": str(out)}

    def _stage_assets(self) -> dict[str, Any]:
        diagram_dir = self.work / "diagram"
        plan = resolve_assets(self.doc, self.storyboard.parent, captures_dir=self.captures_dir,
                              diagram_dir=diagram_dir if diagram_dir.is_dir() else None,
                              assets_root=self.o.assets_root)
        if plan.missing_manual:
            raise StageFailed("assets", "manual の画像が見つかりません: "
                              + ", ".join(f"{i.id}: {i.ref}（探した場所: {', '.join(i.searched)}）" for i in plan.missing_manual))
        if plan.placeholders and not self.o.allow_placeholders:
            raise StageFailed("assets", f"画像の無いシーンが {len(plan.placeholders)} 件あります: {plan.placeholder_text()}。"
                              "撮影・説明図の段を確かめるか、試作なら --allow-placeholders（灰色の枠で作る）")
        image_of = {e.id: e.path for e in plan.images}
        unresolved = []
        for sc in self.doc["scenes"]:
            unresolved += deck_marks.resolve_scene(sc, image_of.get(sc["id"])).unresolved
        if unresolved and not self.o.allow_placeholders:
            raise StageFailed("assets", f"位置の決まらない注釈が {len(unresolved)} 件あります: "
                              + ", ".join(u.text() for u in unresolved)
                              + "。撮影・説明図で marks.json を出すか、試作なら --allow-placeholders（既定の位置に置く）")
        warns = []
        if plan.placeholders:
            warns.append(f"画像の無いシーン（灰色の枠）: {plan.placeholder_text()}")
        if unresolved:
            warns.append(f"位置の決まらない注釈（既定の位置）: {', '.join(u.text() for u in unresolved)}")
        self.run["warnings"] += warns
        for w in warns:
            self.log(f"[assets] 注意: {w}")
        stage_assets(plan, self.work / "assets")
        self.run["assets"] = plan.record()
        self.log(f"[assets] 画像 {len(plan.found)} 件 → {self.work / 'assets'}")
        return {"found": len(plan.found), "placeholders": len(plan.placeholders), "unresolved_marks": len(unresolved)}

    def _dictionary(self) -> tuple[PronunciationDictionary, list[str]]:
        specs = self.o.dictionaries if self.o.dictionaries is not None else self.cfg.dictionaries
        if not specs:
            return PronunciationDictionary.empty(), []
        d, paths = load_dictionaries(specs)
        return d, [str(p) for p in paths]

    def _stage_voice(self) -> dict[str, Any]:
        path = self.work / "narration-input.json"
        path.write_text(json.dumps(self.narration_input, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if self.silent:
            return self._silent_voice()
        if self.vids is not None:
            return self._vids_voice()
        dictionary, dict_paths = self._dictionary()
        narration = parse_input(self.narration_input)
        out = self.work / "narration"
        reuse_from = Path(self.o.reuse_run) / "work" / "narration" if self.o.reuse_run is not None else None
        durations = run_synth(narration, out, self.engine(), dictionary=dictionary, force=self.o.force,
                              reuse_from=reuse_from, log=lambda m: self.log(f"[voice] {m}"))
        synthesized = {i["id"]: i["synthesized_paragraphs"] for i in durations["items"] if i.get("synthesized_paragraphs")}
        info: dict[str, Any] = {"durations": str(out / "durations.json"), "dictionaries": dict_paths,
                                "reuse_from": str(reuse_from) if reuse_from is not None else None,
                                "synthesized": synthesized}
        slots = slot_seconds(self.doc)  # 固定尺の枠: 表示秒を枠にし、超えるなら無音を詰める。収まらなければ止める
        if slots:
            info["slots"] = fit_slots(out, slots, speed=narration.speed, log=lambda m: self.log(f"[voice] {m}"))
            durations = json.loads((out / "durations.json").read_text(encoding="utf-8"))
        info["slides_sec"] = round(sum(i["slide_sec"] for i in durations["items"]), 2)
        return info

    def _silent_voice(self) -> dict[str, Any]:
        """音なし: 文の時刻だけを決める（無音の WAV と durations.json）。音声合成エンジンにはつながない。"""
        from ..narration.silent import make_silent

        out = self.work / "narration"
        slots = slot_seconds(self.doc)
        durations = make_silent(parse_input(self.narration_input), out, slots=slots, log=lambda m: self.log(f"[voice] {m}"))
        info: dict[str, Any] = {"silent": True, "durations": str(out / "durations.json")}
        if slots:   # 枠いっぱいに作ってあるので、詰めない。スライドの秒を枠にする
            info["slots"] = fit_slots(out, slots, log=lambda m: self.log(f"[voice] {m}"))
            durations = json.loads((out / "durations.json").read_text(encoding="utf-8"))
        info["slides_sec"] = round(sum(i["slide_sec"] for i in durations["items"]), 2)
        return info

    def _vids_voice(self) -> dict[str, Any]:
        """Google Vids の声: 取り込んだ音から、場面ごとの WAV と durations.json を作る。エンジンにはつながない。"""
        assert self.vids is not None
        out = self.work / "narration"
        durations = vids.make_vids(vids.vids_narration(self.narration_input, self.vids), out, self.vids_dir, self.storyboard,
                                   force=self.o.force, ffmpeg=self.o.ffmpeg, log=lambda m: self.log(f"[voice] {m}"))
        info: dict[str, Any] = {"durations": str(out / "durations.json"), "vids_dir": str(self.vids_dir),
                                "speaker": self.vids.speaker, "speed": self.vids.speed}
        slots = slot_seconds(self.doc)
        if slots:
            info["slots"] = fit_slots(out, slots, speed=self.vids.speed, max_speed=vids.VIDS_MAX_SPEED,
                                      log=lambda m: self.log(f"[voice] {m}"))
            durations = json.loads((out / "durations.json").read_text(encoding="utf-8"))
        info["slides_sec"] = round(sum(i["slide_sec"] for i in durations["items"]), 2)
        return info

    def _stage_deck(self) -> dict[str, Any]:
        assert self.out_dir is not None
        pptx = self.out_dir / f"{self.stem}.pptx"
        res = build_deck(self.storyboard, pptx, durations=self.work / "narration" / "durations.json",
                         assets_root=self.work / "assets", credit=self.credit,
                         overlay=self.work / "check" / "overlay.png")
        self.run["warnings"] += res.warnings
        self.run["files"]["pptx"] = str(pptx)
        if not self.interactive:   # PowerPoint で書き出すときだけ（コード描画は自分で折り返す）
            for n in res.notes:
                self.log(f"[deck] 注意: {n}")
        secs = f"、{res.video_sec:.2f} 秒" if res.video_sec is not None else ""
        self.log(f"[deck] {pptx}（{res.slide_count} 枚{secs}）"
                 + (f"、クレジット: {self.credit}" if self.credit else ""))
        return {"slides": res.slide_count, "video_sec": res.video_sec, "credit": self.credit,
                "image_rects": res.image_rects, "notes": [] if self.interactive else res.notes,
                "overlay": str(res.overlay) if res.overlay else None, "slide_ids": res.slide_ids,
                "unresolved_marks": len(res.unresolved),
                # zoom: per_mark で 1 シーンを複数のスライドに分けた数と、その中身
                "split_slides": {sid: len(parts) for sid, parts in res.split.items()}, "split": res.split}

    def _stage_export(self) -> dict[str, Any]:
        assert self.out_dir is not None
        if self.interactive:
            return self._render_interactive()
        exporter = self.h.exporter or powershell_exporter()
        silent = self.work / f"{self.stem}.silent.mp4"
        info = exporter(self.out_dir / f"{self.stem}.pptx", silent, True)
        self.log(f"[export] {silent} {info.get('status', '')}")
        return {"silent_mp4": str(silent), "result": info}

    def _render_interactive(self) -> dict[str, Any]:
        """書き出しの段（interactive）: コード描画で無音 MP4・字幕（SRT）・中間データを作る。PowerPoint を使わない。"""
        from ..interactive.pipeline import render_storyboard

        assert self.out_dir is not None
        info = render_storyboard(self.storyboard, self.doc, self.out_dir, self.stem, credit=self.credit,
                                 reuse_run=self.o.reuse_run, ffmpeg=self.o.ffmpeg, ffprobe=self.o.ffprobe,
                                 force=True, log=self.log)
        self.run["warnings"] += list(info.get("warnings") or [])
        self.run["files"]["srt"] = info["srt"]
        self.log(f"[export] {info['silent_mp4']}（コード描画）、字幕 {info['srt']}")
        return {"how": "interactive", **info}

    def _stage_verify(self) -> dict[str, Any]:
        """検証の段（interactive）: 出来上がった MP4 を確かめる。要確認でも止めない（MP4 は残す）。"""
        from ..interactive.pipeline import verify_storyboard

        assert self.out_dir is not None
        clips = (self.run.get("stages") or {}).get("clips") or {}
        res = verify_storyboard(self.out_dir, self.stem, self.scenes_dir(), storyboard=self.storyboard,
                                ffmpeg=self.o.ffmpeg, ffprobe=self.o.ffprobe, log=self.log,
                                clips=clips.get("scenes") if clips.get("status") == "ok" else None)
        if res.get("report"):
            self.run["files"]["verify_report"] = res["report"]
        if not res.get("ok"):
            what = "・".join(res.get("failed") or []) or res.get("error") or "要確認"
            w = f"検証が要確認です（{what}）: {res.get('report') or res.get('error')}"
            self.run["warnings"].append(w)
            self.log(f"[verify] 注意: {w}")
        else:
            self.log(f"[verify] ok: {res['report']}")
        out = dict(res)
        out["result_status"] = out.pop("status", None)   # ok / needs_review / failed（段の status とは別に残す）
        out["stage_status"] = "ok" if res.get("ok") else "needs_review"
        return out

    def _stage_clips(self) -> dict[str, Any]:
        """動画クリップの段: 書き出した無音 MP4 の、動画のシーンの区間の画像の枠の中だけを動画で上書きする。"""
        from . import clips as clips_mod

        assert self.out_dir is not None
        if self.clip_specs is None:   # --from clips / mux より後から再開したときなど
            self.precheck_clips(["clips"])
        specs = self.clip_specs or []
        base = self.work / f"{self.stem}.silent.mp4"
        out = self.work / f"{self.stem}.clips.mp4"
        if not base.is_file():
            raise StageFailed("clips", f"無音 MP4 がありません: {base}（--from export で書き出しから）")
        deck = (self.run.get("stages") or {}).get("deck") or {}
        pptx = self.out_dir / f"{self.stem}.pptx"

        def frames(video_sec, fps, size):
            if self.interactive:
                return clips_mod.interactive_layout(self.work / "render-timeline.json", size)
            return (clips_mod.slides_frames(pptx, slide_ids(self.doc), video_sec, fps),
                    clips_mod.slides_rects(deck.get("image_rects") or {}, size))

        try:
            res = clips_mod.run_clips(base, out, specs, frames=frames, ffmpeg=self.o.ffmpeg,
                                      ffprobe=self.o.ffprobe, record=self.work / "clips.json")
        except clips_mod.ClipsError as e:
            raise StageFailed("clips", str(e), e.exit_code) from e
        except (MuxError, OSError, ValueError, KeyError) as e:
            raise StageFailed("clips", f"動画クリップを重ねられません: {e}") from e
        self.run["warnings"] += res.warnings
        for w_ in res.warnings:
            self.log(f"[clips] 注意: {w_}")
        for line in res.info:
            self.log(f"[clips] {line}")
        self.log(f"[clips] {out}（動画のシーン {len(res.plans)}）")
        return {"video": str(out), "record": str(self.work / "clips.json"), "definition": str(self.clips_path),
                "fps": res.fps, "size": list(res.size), "scenes": [p.record(res.fps) for p in res.plans],
                "warnings": res.warnings, "info": res.info}

    def mux_video(self) -> Path:
        """音声を入れる映像: 動画クリップの段ができていれば、重ねた映像。無ければ書き出した無音 MP4。"""
        clips = (self.run.get("stages") or {}).get("clips") or {}
        if clips.get("status") == "ok" and clips.get("video"):
            return Path(clips["video"])
        return self.work / f"{self.stem}.silent.mp4"

    def _stage_mux(self) -> dict[str, Any]:
        assert self.out_dir is not None
        final = self.out_dir / f"{self.stem}.mp4"
        res = mux(self.mux_video(), self.out_dir / f"{self.stem}.pptx", slide_ids(self.doc),
                  self.work / "narration" / "durations.json", final, ffmpeg=self.o.ffmpeg, ffprobe=self.o.ffprobe,
                  overwrite=True, morph_correction=not self.interactive)
        self.run["warnings"] += res.warnings
        for line in res.info:
            self.log(f"[mux] {line}")
        spoken = any(str(i.get("text") or "").strip() for i in self.narration_input.get("items") or [])
        if not self.silent and spoken and (res.loudness or {}).get("skipped"):   # 声が入るはずなのに無音
            msg = ("声ありで作りましたが、ナレーションのトラックが無音です。音声合成エンジンと声を確かめてください"
                   "（音なしで作るなら --silent か、台本に silent: true）")
            self.run["warnings"].append(msg)
            self.log(f"[mux] 注意: {msg}")
        self.run["files"]["mp4"] = str(final)
        return {"mp4": str(final), "expected_sec": res.expected_sec, "video_sec": res.output_video_sec,
                "audio_sec": res.output_audio_sec, "morph_count": res.morph_count,
                "morph_extra_sec": res.morph_extra_sec, "drift_corrected": res.drift_corrected,
                "silent_video_sec": res.video_sec, "info": res.info, "loudness": res.loudness}


def make(opts: MakeOptions, cfg: kit_config.KitConfig | None = None, hooks: Hooks | None = None,
         log: Callable[[str], None] = print) -> MakeResult:
    return Maker(opts, cfg, hooks, log).execute()

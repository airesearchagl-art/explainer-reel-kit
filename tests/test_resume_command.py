"""「続きから作る」のコマンド: 作り始めた時の指定がすべて入り、貼るとそのまま同じ指定で動く。"""
from __future__ import annotations

import argparse
import dataclasses
from pathlib import Path

import pytest

from conftest import EXAMPLE
from shell_helpers import pasted_args

from explainer_reel_kit.reel import cli as make_cli
from explainer_reel_kit.reel.make import MakeOptions, Maker, quote_arg

SPACED = "場所 1/案A's $HOME `x` & (案)"    # 空白・日本語・シェルで働く文字
# erkit make の引数のうち、続きのコマンドで別に決めるもの
DECIDED = {"--from", "--dry-run", "--help"}
# MakeOptions の項目のうち、引数に無いもの・続きのコマンドで別に決めるもの
NO_FLAG = {"storyboard", "from_stage", "dry_run", "ffmpeg", "ffprobe", "platform"}


def _parser() -> argparse.ArgumentParser:
    return make_cli.configure(argparse.ArgumentParser())


def _options() -> dict[str, argparse.Action]:
    return {a.option_strings[-1]: a for a in _parser()._actions if a.option_strings}


def _parse(argv) -> MakeOptions:
    return make_cli.options_from_args(_parser().parse_args([str(a) for a in argv]))


#: 音なし（--silent）と一緒に指定できない、声の引数
VOICE_FLAGS = {"--engine", "--engine-url", "--speaker", "--dictionary", "--reuse-run", "--vids-dir"}
#: Google Vids の声だけの引数（ほかの声の引数とは一緒に使えない。tests/test_vids_voice.py で確かめる）
VIDS_FLAGS = {"--vids-dir"}


def _all_options(tmp_path: Path, silent: bool = False) -> list[str]:
    """erkit make の引数をすべて指定した形（引数が増えると、ここにも自動で入る）。声の引数か --silent のどちらかだけ。"""
    base = tmp_path / SPACED
    special = {"--serve": [str(base)], "--reuse-run": [str(base / "前")],
               "--url-map": ["http://localhost:3000/=http://127.0.0.1:8000/a b/?x=1&y=2", "http://a.test/=http://127.0.0.1/"],
               "--speaker": ["777"], "--dictionary": ["読み 1.json", "-x.y"], "--engine-url": ["http://127.0.0.1:10101/?a=1&b=2"]}
    for d in (base, base / "前" / "work" / "narration"):
        d.mkdir(parents=True, exist_ok=True)
    (base / "前" / "work" / "narration" / "durations.json").write_text("{}", encoding="utf-8")
    argv: list[str] = []
    for flag, action in _options().items():
        if flag in DECIDED or flag in VIDS_FLAGS or flag in (VOICE_FLAGS if silent else {"--silent"}):
            continue
        if action.nargs == 0:
            argv.append(flag)
        elif flag in special:
            argv += [f"{flag}={v}" for v in special[flag]]
        else:
            value = action.choices[0] if action.choices else "777" if action.type is int else str(base / flag.strip("-"))
            argv += [flag, value]
    return argv


# ------------------------------------------------------------------ 漏れ

def test_every_option_of_erkit_make_is_carried():
    """引数や項目を足して、続きのコマンドに書き忘れると、ここで分かる。"""
    fields = {f.name: f.metadata.get("flag") for f in dataclasses.fields(MakeOptions)}
    assert {n for n, flag in fields.items() if flag is None} == NO_FLAG
    assert {flag for flag in fields.values() if flag} == set(_options()) - DECIDED


@pytest.mark.parametrize("silent", [False, True])
@pytest.mark.parametrize("from_stage", [None, "voice"])
def test_pasted_command_has_the_same_options(tmp_path, from_stage, silent):
    opts = _parse([EXAMPLE, *_all_options(tmp_path, silent)])
    assert opts.silent is silent
    m = Maker(opts)
    m.out_dir = tmp_path / "出力 1" if from_stage else None
    argv = pasted_args(m.command(from_stage), tmp_path)
    assert argv[0] == "make"
    again = _parse(argv[1:])
    expected = dataclasses.replace(opts, storyboard=again.storyboard, from_stage=from_stage)
    if from_stage:     # 出力フォルダが決まっているので、名前の付け方の指定は要らない
        expected = dataclasses.replace(expected, out_dir=m.out_dir, label=None, output_root=None)
    assert again == expected
    assert again.storyboard.resolve() == EXAMPLE.resolve()


# ------------------------------------------------------------------ 囲み方

@pytest.mark.parametrize("text", ["a b", "場所", "it's", "$HOME", "`x`", "a&b;c|d", "(1)", "50%", "@x", "#x", "a,b", "~/x",
                                  "‘’“”", "-x.y", "--dictionary=-x.y", "x\\a b\\c.json", "\\\\nas\\共有 1\\a.json", "{x}", "*"])
def test_quoted_values_survive_a_real_shell(text, tmp_path):
    assert pasted_args(f"erkit {quote_arg(text)} end", tmp_path) == [text, "end"]


@pytest.mark.parametrize("text,windows", [
    ("voice", "voice"), ("--from", "--from"), ("x\\a\\b.json", "x\\a\\b.json"), ("http://127.0.0.1:10101", "http://127.0.0.1:10101"),
    ("x\\a b\\c", '"x\\a b\\c"'), ("場所", '"場所"'), ("it's", '"it\'s"'), ("$x's", "'$x''s'"), ("-x.y", '"-x.y"'), ("", '""')])
def test_quoting_for_powershell(text, windows):
    assert quote_arg(text, "win32") == windows

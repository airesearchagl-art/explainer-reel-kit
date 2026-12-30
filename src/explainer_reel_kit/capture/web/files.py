"""撮影の操作 ``set_files``: ページの ``<input type="file">`` に、操作定義のフォルダの中のファイルを渡す。

- 読めるのは操作定義（.actions.yaml）のフォルダの中だけ。絶対パス・``..``・フォルダの外を指すリンクは渡さない
- 社外秘（confidential）の台本では、渡す直前に開いているページがこの PC の中の URL でなければ渡さない
- エラーの文・結果にはファイルの名前だけを出し、フォルダのパスは出さない

書き方は ``docs/design/capture-web.md`` の「ファイルを選ぶ（set_files）」。
"""
from __future__ import annotations

import mimetypes
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Callable
from urllib.parse import urlsplit

from .serve import is_local_url


class SetFilesError(Exception):
    """ファイルを渡せない（ファイルの場所・部品・開いているページのどれかが合わない）。"""


# ---------------------------------------------------------------- 操作定義の側（ブラウザ不要）

def file_list(value: Any) -> list[str]:
    """``files``（文字列 1 つか、文字列の並び）を並びにする。形が違えば SetFilesError。"""
    items = [value] if isinstance(value, str) else value
    if not isinstance(items, list) or not items or not all(isinstance(x, str) and x.strip() for x in items):
        raise SetFilesError("文字列か、文字列の並び（1 つ以上）で書いてください")
    return items


def resolve_file(base: Path, name: str) -> Path:
    """操作定義のフォルダからの相対パスを、そのフォルダの中の実際のファイルにする。中でなければ SetFilesError。"""
    if "\\" in name:
        raise SetFilesError("フォルダの区切りは / で書いてください")
    win = PureWindowsPath(name)
    if win.drive or win.root:
        raise SetFilesError("絶対パスは使えません（操作定義のフォルダからの相対パスで書いてください）")
    if ".." in PurePosixPath(name).parts:
        raise SetFilesError(".. は使えません（読めるのは操作定義のフォルダの中だけです）")
    try:
        root = Path(base).resolve()
        path = (root / name).resolve()      # リンクをたどった先で確かめる
        if not path.is_relative_to(root):
            raise SetFilesError("操作定義のフォルダの外を指しています（リンクの先も中にあるものだけです）")
        if path.is_dir():
            raise SetFilesError("フォルダです（ファイルを書いてください）")
        if not path.is_file():
            raise SetFilesError("ファイルがありません")
    except (OSError, ValueError, RuntimeError) as e:    # 名前に使えない文字・互いを指し合うリンクなど（元の文にはパスが入る）
        raise SetFilesError(f"ファイルを読めません（{type(e).__name__}）") from e
    return path


def check_files(value: Any, base: Path | None) -> list[str]:
    """``--check`` の検証。base（操作定義のフォルダ）が無ければ、書き方だけを確かめる。"""
    try:
        names = file_list(value)
    except SetFilesError as e:
        return [str(e)]
    errors = []
    for name in names if base is not None else []:
        try:
            resolve_file(base, name)
        except SetFilesError as e:
            errors.append(f"「{name}」: {e}")
    return errors


# ---------------------------------------------------------------- ページの側

_PROBE_JS = """el => {
  const input = el.localName === 'input' && el.type === 'file';
  if (!input) return {input};
  return {input, disabled: el.matches(':disabled'), multiple: el.multiple, directory: !!el.webkitdirectory,
          accept: el.accept || '', current: Array.from(el.files || [], f => [f.name, f.size])};
}"""


def accepts(accept: str, name: str) -> bool:
    """ファイルの名前が ``accept`` に合うか。種類を名前から決められなければ、合うものとして扱う。"""
    tokens = [t.strip().lower() for t in accept.split(",") if t.strip()]
    if not tokens or any(name.lower().endswith(t) for t in tokens if t.startswith(".")):
        return True
    mimes = [t for t in tokens if "/" in t]
    # PC の設定（Windows のレジストリなど）で結果が変わらないよう、Python に入っている表だけを使う
    kind = mimetypes.MimeTypes().guess_type(name)[0]
    if mimes and kind is None:
        return True
    return any(t in ("*/*", kind) or (t.endswith("/*") and kind.startswith(t[:-1])) for t in mimes)


def _place(url: str) -> str:
    """表示用の行き先（クエリなどは出さない）。"""
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.hostname}" if parts.hostname else f"{parts.scheme}:"


def _resolve(op: dict[str, Any], base: Path) -> list[tuple[Path, int]]:
    """渡すファイルの（実際の場所, 大きさ）。エラーの文にはファイルの名前だけを出す。"""
    out = []
    for item in file_list(op["files"]):
        try:
            path = resolve_file(base, item)
            out.append((path, path.stat().st_size))
        except (SetFilesError, OSError) as e:
            why = e if isinstance(e, SetFilesError) else f"ファイルを読めません（{type(e).__name__}）"
            raise SetFilesError(f"「{PurePosixPath(item).name}」: {why}") from e
    return out


def set_files(page, op: dict[str, Any], base: Path, timeout: int, *, confidential: bool,
              log: Callable[[str], None] = print) -> tuple[list[str], list[str]]:
    """ファイルを渡す。戻り値は（渡したファイルの名前, 警告）。渡せなければ SetFilesError。"""
    label = "、".join(p.name for p, _ in _resolve(op, base))      # 検証の後に変わっていれば、ページに触る前に止める

    # 先に部品を決めてから URL を見る。この後にページが移っても、部品は元のページのものなので、移った先へは渡らない
    handle = page.locator(op["selector"]).first.element_handle(timeout=timeout)
    frame = handle.owner_frame()
    outside = [u for u in dict.fromkeys([page.url, frame.url if frame else page.url]) if not is_local_url(u)]
    if outside and confidential:
        raise SetFilesError(f"社外秘（confidential）の台本では、この PC の外のページ（{_place(outside[0])}）に"
                            f"ファイルを渡しません: {label}")

    info = handle.evaluate(_PROBE_JS)
    if not info["input"]:
        raise SetFilesError(f'ファイルを選ぶ部品（<input type="file">）ではありません: {op["selector"]}')
    if info["disabled"]:
        raise SetFilesError(f"ファイルを選ぶ部品が使えない状態（disabled）です: {op['selector']}")
    if info["directory"]:
        raise SetFilesError(f"フォルダを選ぶ部品には使えません: {op['selector']}")
    if len(file_list(op["files"])) > 1 and not info["multiple"]:
        raise SetFilesError(f"1 つしか選べない部品に {len(file_list(op['files']))} つのファイルを書いています: {op['selector']}")

    # 部品を待つ間にファイルやリンクが差し替わることがあるので、渡す直前にもう一度確かめて、その場所を渡す
    files = _resolve(op, base)
    names = [p.name for p, _ in files]      # ページに見える名前（リンクなら、たどった先の名前）
    label = "、".join(names)
    warnings = [f"{n} は、この部品が受け付ける種類（{info['accept']}）に合いません" for n in names
                if not accepts(info["accept"], n)]
    if info["current"] == [[p.name, size] for p, size in files]:
        warnings.append(f"同じファイルがすでに選ばれています（{label}）。ページに変化が届かないことがあります"
                        "（開き直すなら reset: true）")
    if outside:
        log(f"[capture] この PC の外のページ（{_place(outside[0])}）でファイルを選びます: {label}")
    try:
        handle.set_input_files([str(p) for p, _ in files], timeout=timeout)
    except Exception as e:      # 元の文には PC の中のパスが入ることがあるので、種類だけを残す
        raise SetFilesError(f"ファイルを渡せませんでした（{type(e).__name__}）: {label}") from e
    return names, warnings

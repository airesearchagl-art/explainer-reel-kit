"""Playwright のブラウザを起動する（撮影と説明図の段が共通で使う）。

使う順: ``--executable``（実行ファイル）＞ ``--channel``（msedge / chrome、インストール済みのもの）＞
Playwright の Chromium（``python -m playwright install chromium`` で入れたもの）。
"""
from __future__ import annotations

import sys
from contextlib import contextmanager
from typing import Any, Iterator

from .interrupt import from_interrupt

#: ネットワークを止めて描くとき（説明図・問いの絵）に読める URL
OFFLINE_SCHEMES = ("file:", "data:", "about:", "blob:")
OFFLINE_TIMEOUT_MS = 15000

INSTALL_HINT = ("Playwright のブラウザを起動できません。`python -m playwright install chromium` で入れるか、"
                "`--channel msedge`（Windows 標準の Edge）を付けてください")


class BrowserError(RuntimeError):
    """ブラウザを起動できない。"""


def launch(pw, channel: str | None = None, executable: str | None = None, headed: bool = False):
    # Ctrl+C のとき、Playwright のドライバーが先にブラウザごと終わらないようにする（閉じるのはキットの側）
    kw: dict[str, Any] = {"headless": not headed, "handle_sigint": False}
    if executable:
        kw["executable_path"] = executable
    elif channel:
        kw["channel"] = channel
    try:
        return pw.chromium.launch(**kw)
    except Exception as e:  # 入っていない・起動できない
        first = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
        raise BrowserError(f"{INSTALL_HINT}（{first}）") from e


class BlockedURLs(Exception):
    """ネットワークを止めたページが、外の URL を読もうとした。"""

    def __init__(self, urls: list[str]):
        super().__init__("blocked")
        self.urls = list(dict.fromkeys(urls))

    def message(self, what: str) -> str:
        more = f" ほか {len(self.urls) - 5} 件" if len(self.urls) > 5 else ""
        return f"外の URL を読もうとしたため止めました（{what}は HTML の中だけで描く）: " + ", ".join(self.urls[:5]) + more


@contextmanager
def offline_page(browser, width: int, height: int, scale: float = 1) -> Iterator[tuple[Any, list[str]]]:
    """ネットワークを止めたページを開き、(page, 止めた URL の並び) を渡す。終わったら閉じる。

    止めた URL の並びは、読もうとするたびに増える。呼ぶ側は、開いた後と撮った後に見て ``BlockedURLs`` にする。
    """
    blocked: list[str] = []

    def guard(route) -> None:
        url = route.request.url
        if url.startswith(OFFLINE_SCHEMES):
            route.continue_()
        else:
            blocked.append(url)
            route.abort("blockedbyclient")

    ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=scale,
                              locale="ja-JP", offline=True, service_workers="block")
    try:
        ctx.route("**/*", guard)
        page = ctx.new_page()
        page.set_default_timeout(OFFLINE_TIMEOUT_MS)
        page.on("websocket", lambda ws: blocked.append(ws.url))
        yield page, blocked
    finally:
        ctx.close()


def close(browser) -> str:
    """ブラウザを閉じ、その版を返す（``finally`` で呼ぶ）。

    Ctrl+C で止める途中なら、閉じられなくても例外にしない（ブラウザにも Ctrl+C が届いて先に終わっていることがあり、
    その例外で、止めた理由が隠れるため）。
    """
    stopping = from_interrupt(sys.exc_info()[1])
    try:
        version = browser.version
        browser.close()
        return version
    except Exception:
        if stopping:
            return ""
        raise


def sync_playwright():
    """playwright を import する（無ければ分かる言葉で止める）。"""
    try:
        from playwright.sync_api import sync_playwright as sp
    except ImportError as e:  # pragma: no cover - 依存に入っているので通常は起きない
        raise BrowserError("Playwright が入っていません。`pip install -e .` をやり直してください") from e
    return sp()

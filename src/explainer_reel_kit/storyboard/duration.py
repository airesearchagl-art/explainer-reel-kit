"""尺の見込み（合成の前に、ナレーションの字数から動画の長さを見積もる）。

**見込みであって、合否には使わない。** 実際の長さは、声の合成（erkit voice synth / erkit make の voice の段）で
決まる。読みの速さは声・辞書・句読点で変わる。

見積もり方（スライドの時刻の決め方と同じ組み立て。deck/builder.py）:

- 各スライド（intro・各シーン・outro）= ナレーションの字数 × SEC_PER_CHAR ＋ 前後の余白（0.3 秒＋0.5 秒）
- ナレーションの無いスライドは、台本の duration_sec（無ければ既定の 5 秒）
- 変形の切替（morph_transition）のシーンは、切替の 1.0 秒を足す
- 字数は空白・改行を除いた文字の数（漢字は 1 字。辞書で読みがカナに変わる語も原文の字数で数える）

SEC_PER_CHAR は利用者の試用からの実績（既定の声）で決めた:
約 1,200 字の台本が 200.6 秒、サンプル u-value（758 字・7 枚）が約 121 秒。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

SEC_PER_CHAR = 0.155       # 既定の声で 1 字あたりの秒数（句読点の間も含めた平均）
PRE_PAUSE_SEC = 0.3        # ナレーションの前の余白（narration/synth.py の既定）
POST_PAUSE_SEC = 0.5       # ナレーションの後の余白（同上）
DEFAULT_SLIDE_SEC = 5.0    # ナレーションの無いスライド（deck の既定の秒数）
MORPH_SEC = 1.0            # 変形の切替（deck/timing.py の MORPH_MS）


@dataclass(frozen=True)
class SlideEstimate:
    id: str
    chars: int
    sec: float


@dataclass(frozen=True)
class DurationEstimate:
    total_sec: float
    chars: int
    slides: list[SlideEstimate]

    def text(self) -> str:
        """「約 2 分 05 秒」（5 秒単位に丸める。見込みなので細かく出さない）。"""
        return format_duration(self.total_sec)

    def line(self) -> str:
        return (f"尺の見込み: 約 {self.text()}（合成の前の目安。ナレーション {self.chars} 字・{len(self.slides)} 枚、"
                f"1 字 {SEC_PER_CHAR} 秒で数えた値。実際の長さは声の合成で決まる。合否には入れない）")


def count_chars(text: str) -> int:
    return sum(1 for ch in text if not ch.isspace())


def format_duration(sec: float) -> str:
    rounded = int(5 * round(max(sec, 0.0) / 5))
    minutes, seconds = divmod(rounded, 60)
    return f"{minutes} 分 {seconds:02d} 秒" if minutes else f"{seconds} 秒"


def _slide(node: Any, sid: str, *, morph: bool = False) -> SlideEstimate:
    node = node if isinstance(node, dict) else {}
    narration = node.get("narration") if isinstance(node.get("narration"), str) else ""
    chars = count_chars(narration)
    if chars:
        sec = chars * SEC_PER_CHAR + PRE_PAUSE_SEC + POST_PAUSE_SEC
    else:
        fallback = node.get("duration_sec")
        sec = float(fallback) if isinstance(fallback, (int, float)) and not isinstance(fallback, bool) and fallback > 0 \
            else DEFAULT_SLIDE_SEC
    if morph:
        sec += MORPH_SEC
    return SlideEstimate(sid, chars, sec)


def estimate(doc: dict[str, Any]) -> DurationEstimate | None:
    """台本（読み込んだ辞書）から見込みを出す。scenes が読めない台本は None（check のエラーが先に出る）。"""
    if not isinstance(doc, dict) or not isinstance(doc.get("scenes"), list):
        return None
    slides = [_slide(doc.get("intro"), "intro")]
    for index, scene in enumerate(doc["scenes"]):
        sid = scene.get("id") if isinstance(scene, dict) else None
        morph = isinstance(scene, dict) and scene.get("recipe") == "morph_transition"
        slides.append(_slide(scene, sid if isinstance(sid, str) else f"scenes[{index}]", morph=morph))
    slides.append(_slide(doc.get("outro"), "outro"))
    total = math.fsum(s.sec for s in slides)
    return DurationEstimate(total, sum(s.chars for s in slides), slides)

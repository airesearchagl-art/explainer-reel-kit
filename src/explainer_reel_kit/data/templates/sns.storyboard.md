---
# ===== SNS 版（縦長・約 30 秒）=====
id: my-explainer-sns           # 本編の id に -sns を付ける
title: ○○は、なぜ△△？          # 最初に大きく出る問い。答えは書かない
schema_version: kit-1.3.0      # 縦長は kit-1.3.0 から
audience: A                    # 本編を知らない人が見る
kind: explainer                # 本編と同じ種別にする（tool_intro / work_manual / explainer）
confidentiality: general       # 社外に出す動画なので、公開済みの情報・一般的な知識だけの題材で作る
render_mode: interactive       # 縦長は interactive だけ
aspect: "9:16"                 # 縦長（1080×1920）。必ず引用符で囲む
output_name: my_explainer_sns
# silent: true                 # 音なしで作るなら行頭の # を外す（音声合成エンジンを使わない）
# voice: {engine: google-vids, speaker: Kori}   # 関西弁風の声で作るなら行頭の # を外す（原稿が Google に渡る。docs/guide/kansai-voice.md）
---

<!--
SNS 版のひな形。本編を短く切ったものではなく、問いから答えまでを 1 つだけ話す。

構成の決まり（約 30 秒、ナレーションは全部で 150〜200 字）
  intro 問い（3〜5 秒）→ s01 変化（何が起きているか）→ s02 答え → s03 使い方 → outro 本編への案内
- 音を出さずに見る人が多い。見出しだけを順に読んで話が通るようにする（見出しは 20 字まで。2 行で大きく出る）
- 1 シーンに 1 つのこと。1 文を短く（字幕は 1 行に 15 字ほど、2 行まで）
- 絵は枠 640×580 に収まる縦横比で描くと大きく見える（横長の画像も使えるが、小さくなる）
- 画面の下の 2 割は、投稿のアプリのボタンや説明が重なるので空いている。そこに文字を置かない
- 部品（scenes.yaml）・場面コードの座標は 720×1280 の目盛り（docs/design/interactive.md の「縦長」）
- 例: samples/window-condensation/window-condensation-sns.storyboard.md
-->

## intro
```yaml
summary: 見る人の身近な場面を一言で
```
身近な場面を一言。
問いを一つ投げかける。

## s01: 何が起きているかを見る
```yaml
where: 説明図
image:
  source: generated
  ref: assets/s01_change.png
  label: 説明用再構成図
recipe: fade_sequence
capture:
  tool: html
  src: diagrams/s01_change.html
  prompt: 変わる前と後、または見えていないものが分かる図
```
ふだん見えていないこと、変わる瞬間を話す。

## s02: 答えを知る
```yaml
where: 説明図
image:
  source: generated
  ref: assets/s02_answer.png
  label: 説明用再構成図
recipe: fade_sequence
capture:
  tool: html
  src: diagrams/s02_answer.html
  prompt: 答えが一目で分かる図
```
問いの答えを一文で言い切る。

## s03: 今日から使う
```yaml
where: 説明図
image:
  source: generated
  ref: assets/s03_use.png
  label: 説明用再構成図
recipe: fade_sequence
capture:
  tool: html
  src: diagrams/s03_use.html
  prompt: 使い方・減らし方を 1〜3 個
```
見る人ができることを、一つから三つ。

## outro
```yaml
summary: 答えを一言でくり返す
next: 本編で、くわしく
```
答えをもう一度。
くわしくは、本編で。

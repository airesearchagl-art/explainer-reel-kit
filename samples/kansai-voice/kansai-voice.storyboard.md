---
id: kansai-voice
title: この声、どないして作ってる？
schema_version: kit-1.3.0      # 声の方法 google-vids は kit-1.3.0 から
audience: A
kind: explainer
confidentiality: general       # google-vids は、原稿が Google に渡るので general だけ（人が決める）
render_mode: interactive
aspect: "9:16"
output_name: kansai_voice
voice:
  engine: google-vids          # 関西弁風の声。それ以外は aivisspeech（省略と同じ）
  speaker: Kori                # 物・つくりの話は Kori、人・暮らしの話は Romy
  speed: 1.15                  # 1.0〜1.25。省略は 1.15
---

<!--
関西弁風の声（Google Vids）の見本。作り方は docs/guide/kansai-voice.md。
原稿はそのまま Google Vids に貼るので、読み違えやすい語はかなで書き、字幕は subtitle で元の書き方にする。
-->

## intro
```yaml
summary: 声の作り方を、2 つから選べます。
```
この動画の声、どないして作ってると思う？

## s01: 声の作り方を選ぶ
```yaml
where: 台本の voice
image:
  source: generated
  ref: assets/s01.png
  label: 説明用再構成図
recipe: fade_sequence
recipe_params:
  card: {title: 声は 2 通り, text: "AivisSpeech ／ Google Vids"}
```
ひとつは、このパソコンの中で作る声。

もうひとつは、グーグルのビッズで作る声。
<!-- subtitle: もうひとつは、Google Vids で作る声。 -->

## s02: 関西弁風は Vids で作る
```yaml
where: 台本の voice.engine
image:
  source: generated
  ref: assets/s02.png
  label: 説明用再構成図
recipe: fade_sequence
recipe_params:
  card: {title: google-vids, text: 関西弁風の声。それ以外は aivisspeech}
```
関西弁っぽくしゃべってほしいときは、ビッズのほう。
<!-- subtitle: 関西弁っぽくしゃべってほしいときは、Vids のほう。 -->

それ以外は、いつもの声でいくで。

## s03: 社外秘は PC の中で作る
```yaml
where: 台本の confidentiality
image:
  source: generated
  ref: assets/s03.png
  label: 説明用再構成図
recipe: fade_sequence
recipe_params:
  card: {title: aivisspeech, text: 原稿を PC の外へ出さない}
```
ひとつだけ、約束があるねん。
外に出したらあかん話は、パソコンの中の声で作ること。

## outro
```yaml
summary: 声は、題材と区分で選びます。
checks:
  - 関西弁風なら google-vids
  - 社外秘なら aivisspeech
```
ほな、ええ声で、ええ動画を作ってな。

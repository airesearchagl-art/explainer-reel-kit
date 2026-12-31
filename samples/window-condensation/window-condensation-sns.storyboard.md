---
id: window-condensation-sns
title: この水滴、どこから来た？
schema_version: kit-1.3.0
audience: A
kind: explainer
confidentiality: general
render_mode: interactive       # 縦長は interactive だけ
aspect: "9:16"                 # 縦長（1080×1920）。必ず引用符で囲む
output_name: window_condensation_sns
---

<!--
SNS 版（縦長・約 30 秒）の見本。本編は window-condensation.storyboard.md。
音が無くても伝わるように、見出しだけを順に読んでも話が通る形にする:
  問い → 見えていないもの → 変わる瞬間 → できること → 答えと本編への案内
絵は scenes/window-condensation-sns/ の場面コード（index.py）と部品の指定（scenes.yaml）で描く。
各シーンの recipe_params.card は、画像の代わりに .pptx に入る文（場面コードのある動画には出ない）。
数値は言わない（根拠は本編の SOURCES.md）。
-->

## intro
```yaml
summary: 冬の朝、窓に水滴が付いています。
```
冬の朝、窓にびっしり水滴が。
この水、どこから来たのでしょう。

## s01: 空気の中に水がひそむ
```yaml
where: 部屋の空気
image:
  source: generated
  ref: assets/sns_s01.png
  label: 説明用再構成図
recipe: fade_sequence
recipe_params:
  card: {title: 見えない水が、空気の中に}      # 絵は場面コードで描く（画像は使わない）
```
外から入った水では、ありません。
部屋の空気には、目に見えない水が混じっています。

## s02: 冷えた窓で水にもどる
```yaml
where: 窓のそば
image:
  source: generated
  ref: assets/sns_s02.png
  label: 説明用再構成図
recipe: fade_sequence
recipe_params:
  card: {title: 冷えると、水にもどる}      # 絵は場面コードで描く（画像は使わない）
```
暖かい空気が、冷たい窓に触れて冷えると、抱えきれない水が、水滴になります。

## s03: 今日から 2 つで減らす
```yaml
where: 部屋
image:
  source: generated
  ref: assets/sns_s03.png
  label: 説明用再構成図
recipe: fade_sequence
recipe_params:
  card: {title: 換気する・窓を冷やさない}      # 絵は場面コードで描く（画像は使わない）
```
減らすこつは、二つ。
換気で、湿気を外へ出すこと。
窓を、冷やさないこと。

## outro
```yaml
summary: 水滴は、部屋の空気にひそんでいた水です。
checks:
  - 朝の窓を見て、換気の合図にする
next: 本編で、しくみと選び方をくわしく
```
答えは、部屋の空気の中から。
くわしいしくみは、本編で。

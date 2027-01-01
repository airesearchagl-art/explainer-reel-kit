# サンプル題材: 冬の窓の結露のしくみと減らし方（解説）

一般の解説（台本の `kind: explainer`）のサンプルです。全シーンを説明図の部品で描き、撮影はありません（`confidentiality: general`）。
解説の型の決まりは [docs/guide/03-outline.md](../../docs/guide/03-outline.md)（構成）と [docs/guide/05-visuals.md](../../docs/guide/05-visuals.md)（部品の選び方）にあります。

| シーン | 構成の段 | 部品（見本） | 注釈 |
|---|---|---|---|
| s01 身近な場面で考える | 問い | たとえ（`analogy.html`） | 身近なもの → 本題 |
| s02 水滴ができる順にたどる | しくみ | フロー（`flow.html`） | 4 段を順に |
| s03 結露の二つの条件を知る | 条件 | カード（`cards.html`） | ① 温度差・② 湿度 |
| s04 湿度を上げるものを知る | 条件（② の中身） | カード（`cards.html`） | 3 枚を順に |
| s05 条件ごとに結露を減らす | 減らし方 | カード（`cards.html`） | ① 温度差には・② 湿度には（s03 と同じ番号・色） |

条件（s03）と減らし方（s05）は**対**です。同じ番号・同じ順・同じ色で並べ、減らし方の側でも条件の番号で言います（[03-outline.md](../../docs/guide/03-outline.md) の「対になるものの決まり」）。

## ファイル

| ファイル | 内容 |
|---|---|
| `window-condensation.storyboard.md` | 台本（intro・5 シーン・outro）。解説のひな形から作った |
| `diagrams/s01_question.html`・`s02_flow.html`・`s03_conditions.html`・`s04_moisture.html`・`s05_reduce.html` | 説明図。[部品の見本](../_parts/README.md)を写して書き換え、共通の CSS（`../../_shared/diagram.css`）を読む |
| `window-condensation.points.yaml`・`stills/question.html` | 要点シートと、[問いの絵](../../docs/design/still.md)（サムネイル・投稿の絵）の HTML。共通の CSS（`../../_shared/still.css`）を読む |
| `stills/question.reality.yaml` | 問いの絵の[確認の記録](../../docs/design/reality.md)（実物の大きさ・前後・光・重さと、描いた後に見た結果）。`question.html` を変えたら、見直して書き直す |
| `SOURCES.md` | 使った数値・事実と根拠（資料名・URL・確かめた日）。確かめた資料に無い数値（ガラスの種類ごとの性能など）は使っていない |

## 作り方の順番

キットのフォルダで、仮想環境を有効にしてから:

```bash
erkit check --strict samples/window-condensation/window-condensation.storyboard.md
erkit diagram samples/window-condensation/window-condensation.storyboard.md --out output/window-condensation --overlay output/window-condensation/check-diagram.png
erkit still samples/window-condensation/window-condensation.points.yaml --out output/window-condensation --overview output/window-condensation/check-still.png
erkit make samples/window-condensation/window-condensation.storyboard.md --dry-run
erkit make samples/window-condensation/window-condensation.storyboard.md
```

撮影のシーンが無いので `--serve` は要りません。最後の `erkit make` は MP4 まで作ります（Windows ＋ PowerPoint、AivisSpeech を起動しておく）。

## SNS 版（縦長・約 30 秒）

`window-condensation-sns.storyboard.md` は、同じ題材を縦長（1080×1920）の短い動画にした例です。問い → 見えていないもの → 変わる瞬間 → できること → 答えと本編への案内。
絵は、Python の場面コード（`scenes/window-condensation-sns/index.py`。窓・水滴・断面を図形で描く）と部品の指定（`scenes.yaml`。カード 2 枚）で描き、画像ファイルは使いません。

```bash
erkit make samples/window-condensation/window-condensation-sns.storyboard.md
```

PowerPoint もブラウザも要りません（AivisSpeech と ffmpeg は要る。`--silent` を付けると音なしになり、AivisSpeech も要らない）。配置の決まりは [docs/design/interactive.md](../../docs/design/interactive.md) の「縦長」。

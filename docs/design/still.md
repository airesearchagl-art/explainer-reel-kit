# 問いの絵（erkit still）

サムネイルや投稿に使う静止画です。動画の 1 コマではなく、**問いかけて、続きを見たくなる絵**を専用に描きます。
1 つの HTML から、横長・4:5・縦長の 3 つの形を書き出します。

```text
<id>.points.yaml（要点シート: 名前・問い・答え） ＋ stills/question.html（絵）
        ↓  erkit still <id>.points.yaml
output/<id>_question_wide.png      3840×2160（16:9。動画のサムネイル）
output/<id>_question_portrait.png  2160×2700（4:5。投稿の絵）
output/<id>_question_vertical.png  2160×3840（9:16。縦長の動画の表紙）
```

例: [window-condensation.points.yaml](../../samples/window-condensation/window-condensation.points.yaml) と [question.html](../../samples/window-condensation/stills/question.html)。

## 描く前に

建築や暮らしのしくみを扱う絵なので、物理や自然に反した絵にしないよう、**実物の大きさ・前後・光・重さを書き出してから**描き、描いた後に同じ項目を見ます。表と記録の書き方は [絵の確認](reality.md)。

## 決まり

| 決まり | 理由 |
|---|---|
| **答えは絵に出さない** | 答えが見えると、続きを見る理由がなくなる。HTML が `data-point="answer"` を使うと失敗にする。HTML に直接書いた文までは見つけられないので、人が確かめる |
| **区分が `general` の題材だけ** | 社外に出すための絵なので。要点シートと、同じフォルダにある同じ `id` の台本の両方が `general` でなければ、描く前に止める |
| 来歴の表示（`label`）を必ず出す | 実際の画面や図面に見えることがあるため。既定は「説明用のイメージ」 |
| 外の URL を読まない | 説明図と同じ。読もうとした絵は失敗にし、画像も残さない |
| 書体は同梱の Noto Sans JP | キットが `ERKit Noto Sans JP` の名前で HTML に渡す。PC の書体の差で絵が変わらない |

## 要点シート

台本と同じフォルダに `<id>.points.yaml` を置きます。形の正本は [points.schema.json](../../src/explainer_reel_kit/data/schema/points.schema.json)。

```yaml
format: explainer-reel-kit/points@1
id: window-condensation            # 台本の reel.id と同じ
confidentiality: general
name: 冬の窓の結露
tagline: しくみと、家でできる減らし方    # 任意
question:
  video: 窓の水滴は、どこから来る？      # 任意。動画の始まりの問い（動画の中で答える）
  still:                           # 問いの絵に出す問い。1 項目が 1 行、4 行まで
    - この水滴、
    - どこから来た？
answer: 部屋の空気の水蒸気が、冷えた窓で水滴になる
stills:
  question:                        # 絵の id（ファイル名に入る）
    src: stills/question.html      # 要点シートからの相対パス。同じフォルダの下
    label: 説明用のイメージ          # 任意
    shapes: [wide, portrait, vertical]   # 任意。省略は 3 つとも
```

- 問いは 2 つに分けます。動画の問いはすぐ答えるので具体的に、絵の問いは答えを見せないので続きが気になる言い方にします
- `video` と `answer` は、いまは書き留めておくだけです（`erkit still` は絵に出しません）

## 絵の HTML

```html
<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<link rel="stylesheet" href="../../_shared/still.css">
</head>
<body>
<svg class="art">絵</svg>
<div class="shade"></div>
<div class="question">
  <div data-point="still.1"></div>
  <div class="accent" data-point="still.2"></div>
</div>
<div class="brand">
  <div class="name" data-point="name"></div>
  <div class="tagline" data-point="tagline"></div>
</div>
<div class="label" data-point="label"></div>
</body>
</html>
```

- 文は書かず、`data-point` の空の要素を置きます。使える名前は `name`・`tagline`・`still.1`〜`still.4`・`label`。`tagline` のほかは、必ず出します
- キットが `<html>` に `data-shape="wide"`（`portrait`・`vertical`）を付けます。形ごとの違いは CSS で書きます: `html[data-shape="vertical"] .art { top: 420px; }`
- 画面の大きさは wide 1920×1080、portrait 1080×1350、vertical 1080×1920（CSS px）。画像はその 2 倍で書き出します
- 絵は部品に分けて描きます（SVG、または部品ごとの画像）。1 枚に固めた画像は、縦長に並べ直せません
- 来歴の表示（`label`）は、明るい絵の上でも読めるように暗い帯に載せます（共通の CSS の `.label`）。薄くしたり、帯を外したりしません
- 縦長は、上と下を空けます（共通の CSS では、問いを上から 170px、名前を下から 330px）。アプリの表示が重なることがあるためで、重なる範囲はアプリごとに違います。投稿の前に実際の画面で確かめます
- 共通の CSS は [samples/_shared/still.css](../../samples/_shared/still.css)。キットの外に置くときは、CSS を写して参照を直します

## コマンド

```bash
erkit still samples/window-condensation/window-condensation.points.yaml --out output/window-condensation --overview output/window-condensation/check-still.png
erkit still samples/window-condensation/window-condensation.points.yaml --shape wide --format jpeg
```

| 引数 | 内容 |
|---|---|
| `--out` | 出力先（既定は要点シートのフォルダの `output/`） |
| `--only` | この絵だけ（`stills` に書いた id） |
| `--shape` | この形だけ（`wide`・`portrait`・`vertical`） |
| `--scale` | 倍率 1 か 2（既定 2） |
| `--format` | `png`（既定）か `jpeg`。投稿先に画像の容量の上限があるときは `jpeg` か `--scale 1` |
| `--overview` | 書き出した絵を並べた確認画像。下の段は、スマホの一覧で見る大きさ（幅 320px）の目安 |
| `--strict` | 仕上げ用。[絵の確認の記録](reality.md)がそろっていなければ、描かずに終了コード 1 |
| `--channel`・`--executable` | ブラウザの指定（説明図と同じ） |

- 文が絵からはみ出した・見えていない・`data-point` の過不足があるときは失敗です。その絵は `…_NG.png` の名前で残すので、見て直せます
- 結果は `<出力先>/still-result.json`（形ごとの状態・理由・大きさ・容量）。画像も結果も commit しません
- 絵の確認の記録が無い・古いときは `注意: [絵の確認]` が出ます（絵は描かれ、終了コードは変わりません）
- 終了コード: 0 すべて描けた / 1 失敗した絵がある（`--strict` では、絵の確認の記録がそろっていないときも） / 2 要点シート・HTML・区分の不備で始められない（ブラウザが起動できないときも 2） / 130 人が Ctrl+C で止めた

## 目で確かめること

`--overview` の画像で、人が見ます。

1. 下の段の大きさでも、問いと名前が読めるか
2. 絵の大事な所が、文字や幕に隠れていないか
3. 答えが見えていないか
4. 来歴の表示（「説明用のイメージ」など）が、3 つの形とも読めるか
5. 物理や自然に反していないか（[絵の確認](reality.md)の項目を 1 つずつ。描いた担当とは別の人か AI にも見てもらう）

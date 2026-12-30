# 説明図の書き方（erkit diagram）

説明図は **HTML で描きます**。`erkit diagram <台本>` が、ネットワークを止めたブラウザ（Playwright）で HTML を開いて PNG にし、
赤枠・矢印で指したい部品の位置を `<画像名>.marks.json` に書きます。台本には座標を書かず、部品の**名前**で指します。

```text
diagrams/s01.html（data-mark="名前" を付ける）
        ↓  erkit diagram <台本>
assets/s01.png（2420×1000） ＋ assets/s01.marks.json（explainer-reel/marks@1、source: generated）
        ↓  台本の recipe_params: {mark: 名前}
スライドで赤枠（highlight_box）・矢印（arrow_move）がその部品に出る
```

## 台本の書き方

```yaml
## s01: 台本を書く
image:
  source: generated
  ref: assets/s01_storyboard.png     # 書き出す先（台本ファイルからの相対）
  label: 説明用再構成図              # 説明図は必ずこれ（画面を捏造しない）
recipe: highlight_box
recipe_params:
  mark: scene_block                  # HTML の data-mark="scene_block"
capture:
  tool: html
  src: diagrams/s01_storyboard.html  # 1 シーン 1 ファイル
  prompt: 台本の構成（冒頭・シーン・まとめ）を示す説明図
```

- 対象は `image.source: generated` かつ `capture.tool: html` のシーンだけ。`prompt` だけのシーン（人が描く図など）は描きません
- `image.label` が `説明用再構成図` でなければ、描く前に止めます
- 矢印は `recipe_params: {to: {mark: 名前}, from_side: left}`。複数の枠は `mark: [名前, 名前]`（ナレーションの段落ごとに切り替わる）

## HTML の書き方

```html
<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<link rel="stylesheet" href="../../samples/_shared/diagram.css">  <!-- 共通の CSS（相対パス） -->
</head>
<body>
<div class="wrap">
  <div class="row">
    <div class="card" data-mark="input_card">
      <div class="tag blue">入力</div>
      <div class="t">条件を入れる</div>
      <div class="s">幅・高さ・用途</div>
    </div>
    <div class="arrow">→</div>
    <div class="card" data-mark="result_card">
      <div class="tag teal">結果</div>
      <div class="t">数値を比べる</div>
      <div class="s">3 つの案を並べる</div>
    </div>
  </div>
  <div class="card center"><div class="s">一言でまとめる（<span class="strong">強調</span>）</div></div>
</div>
</body>
</html>
```

| 決まり | 理由 |
|---|---|
| 図の大きさは **2420×1000 px**（共通の CSS が `html, body` に指定） | スライドの画像枠（12.333in × 5.1in ≒ 2.42:1）に合わせる。はみ出した部分は写らない（結果に注記が出る） |
| `data-mark="名前"` は英小文字・数字・`_`、**1 つの図で同じ名前は 1 回** | 台本の `mark:` と突き合わせる。重複・書き間違いはそのシーンを失敗にする |
| 指す要素は見えていて、8px 以上 | 非表示・小さすぎる・図の外（面積の 95% 未満しか中にない）は失敗。既定の位置で出さない |
| **外の URL を読まない**（Web フォント・CDN・外の画像・`fetch`） | ネットワークを止めて描く。読もうとしたらそのシーンを失敗にし、画像も書かない。だから社外秘の台本でも使える |
| 画像を使うなら、台本のフォルダの中のファイルを相対パスで | `file://` と `data:` だけ読める |
| JavaScript は使ってよい（読み込みの後、フォントを待ってから撮る） | 図を組み立てる程度に。アニメーションは止めて撮る |

## 共通の CSS（`samples/_shared/diagram.css`）

元の試作（紹介動画の説明図を Python の文字列で描いていたもの）で読みやすかった大きさと並べ方を、クラスにしたものです。

| クラス | 使いどころ | 大きさの目安 |
|---|---|---|
| `.wrap` | 全体の枠。上下 50px・左右 70px の余白の中で縦に並べ、中央に寄せる（間 34px） | — |
| `.row`（`.row.tight`） | カードを横に並べる（間 40px＝`--mark-gap`、tight は 32px）。幅は `style="flex:1.2"` の比で分ける | — |
| `.card`（`.center` `.accent` `.warn`） | 白いカード（角丸 22px・枠 3px）。1 枚に「タグ → 見出し → 本文」まで | 中は 3〜5 行 |
| `.t`（`.t.sm`） | カードの見出し | 62px（sm 50px） |
| `.s`（`.s.sm`） | 本文 | 46px（sm 36px） |
| `.tag.blue` / `.teal` / `.amber` / `.gray` | カードの種類のラベル（入力・結果・注意・その他） | 36px |
| `.arrow` | カードの間の流れ（文字の →） | 80px（tight の中は 48px） |
| `.code`（`.hl`） | コード・ファイルの並び（`.hl` は強調の背景） | 42px |
| `.term` | 端末の画面の**説明図**（実際の画面の撮影ではない） | — |

- 動画では横 1920px 前後に縮むので、**文字は 32px 未満にしない**
- カードは横に 2〜4 枚、縦に 2 段まで。6 段の流れは `.row.tight` に小さめのカード（見出し 44px・本文 32px）を並べる
- 色は意味で使う（青＝操作・入力、緑＝結果・安全、黄＝注意・止める、灰＝その他）。赤は注釈（赤枠）とぶつかるので使わない
- 指したいもの（赤枠の対象）は、カード 1 枚か、`.hl` を付けた 1 かたまりにする（文字 1 つを指すと枠が小さすぎる）
- 赤枠で指す部品の間は `--mark-gap`（40px）より狭くしない（次の節）
- 文字の折り返しは、共通の CSS が**文節で切り、最後の行が 1〜2 文字だけにならないよう**整える（`word-break: auto-phrase` と `text-wrap: pretty`。下の「文字の折り返し」）

## 文字の折り返し

共通の CSS は `body` に `word-break: auto-phrase`（日本語を文節で切る）と `text-wrap: pretty`（最後の行が短くなりすぎないよう行を整える）を指定しています。
説明図の部品の文字（見出し・本文・注記・カード・フローの段・分岐の答え・表のセル）すべてに効き、「…入れ替 / わる」のように**最後の 1〜2 文字だけが次の行に落ちる**のが減ります。
図の大きさ・行の数は、ほとんどの場合変わりません（変わるのは、落ちていた文字が前の行に入るか、文節の区切りで切り直す所だけ）。

効かない・気を付ける所:

| 場合 | どうなるか | 書き方 |
|---|---|---|
| `<html lang="ja">` が無い | 文節で切らない（`auto-phrase` は日本語の指定で働く） | 説明図の HTML は必ず `lang="ja"` |
| `white-space: pre` / `nowrap`（`.code` など） | 折り返さないので関係ない | — |
| 1 つの文節が 1 行より長い | 文節の途中で切れ、最後に 1〜2 文字が残ることがある（「…ようにな / った」） | 文を短くするか、枠の幅を広げる |
| 英字と漢字がつながった語（「Low-E 膜」） | 英字と漢字の間で分かれることがある | 切りたくない語を `<span class="nobr">Low-E 膜</span>` で包む |
| スライドの文字（見出し・字幕など） | この CSS はスライドには効かない（説明図の PNG の中だけ） | — |

- `erkit diagram` の確認画像で、最後の行が短すぎる所が無いかも見る
- キットのテスト `tests/test_diagram_line_wrap.py` が、部品の見本とサンプルの説明図で「最後の行が 2 文字以下」が増えないこと、注記のような長めの文で 1/3 以下に減ることを確かめている（Chromium と、入っていれば Edge）

## 赤枠が隣に重ならない間隔

スライドの赤枠（`highlight_box`）は、部品（`data-mark` の要素）の縁から**約 30px 外**まで出ます（図の 2420px 幅で）。

| 内訳 | 図の px |
|---|---|
| 余白（台本の `recipe_params.pad`、既定は画像の幅の 0.01） | 約 24px |
| 線（4.5pt）の外側半分 | 約 6px |

部品の間がこれより狭いと、赤枠が隣の部品の縁や、矢印・見出しの文字に重なります。共通の CSS は、並べる部品の間を
**`--mark-gap`（40px＝約 30px ＋ ゆとり 10px）**にしてあります（`.row`・`.flow`・`.cards`・`.branch` の分かれ道と条件・`.analogy`・断面図の室内と室外。
図の題 `.part-title` と部品の間も 40px）。自分で並べるときも、`gap: var(--mark-gap)` を使います。

- `.row.tight`（32px）は詰めた並びで、赤枠の外側がぎりぎり届かない間隔です。指すなら `pad: 0.005`（外側まで約 18px）にする
- 帯の外に出すラベル（範囲の `.narrow` の `<em>`）も、帯から `--mark-gap` 離す（自分の赤枠の線にかからない）

**作りとして隣と接している部品**は、間隔を広げられません。台本の `recipe_params.pad` で余白を狭くします。

| 部品 | 既定の余白で起きること | 台本の書き方 |
|---|---|---|
| 比較表の行（`row_*`） | 赤枠が上下の行に約 30px 入る（文字にはかからない。セルの上下の余白は 34px） | `pad: 0`（隣へは線の外側の約 6px だけ） |
| 断面図の層（`layer_*`） | 赤枠が左右の層に約 30px 入る（文字にはかからない。薄い層の幅は 230px） | `pad: 0` |
| 範囲の目安の線（`target`） | 線は帯を横切るので、赤枠も帯と帯の文字にかかる（`pad: 0` でも） | 赤枠でなく矢印で指す: `recipe: arrow_move`、`to: {mark: target}`、`from_side: top` |
| 分岐の問い（`question`） | 問いから下へ伸びる線（`.stem`）に赤枠がかかる（問いの一部なので、そのままでよい） | — |

```yaml
recipe: highlight_box
recipe_params:
  mark: row_coated
  pad: 0            # 隣と接する部品（比較表の行・断面図の層）は余白を 0 に
```

- `pad` は画像の幅に対する比（0〜0.2）。0 にしても線の太さ（約 12px）の半分は部品の外に出る
- 確かめ方: 全部品の一覧（`samples/_parts/README.md` のコマンド）で、`--overlay` の確認画像の枠が隣に届いていないかを見る。
  キットのテスト `tests/test_parts_mark_spacing.py` が、部品 7 種を既定の余白で描いて確かめている

## 共通の CSS の参照の仕方

共通の CSS の正本は **`samples/_shared/diagram.css`** の 1 つです（パッケージには入れません。キットのフォルダで使います）。
説明図の HTML から、**その HTML のある場所からの相対パス**で読みます（`erkit diagram` は `file://` を読めます）。

| HTML の置き場所 | `<link rel="stylesheet" href="…">` |
|---|---|
| `samples/<題材>/diagrams/` | `../../_shared/diagram.css` |
| `samples/_parts/`（部品の見本） | `../_shared/diagram.css` |
| `reels/<台本の id>/diagrams/`（`erkit draft` の出力の隣） | `../../../samples/_shared/diagram.css` |
| `examples/` の下 | `../../samples/_shared/diagram.css` |

- キットの外に台本を置くときは、`diagram.css` を台本のフォルダに写して `diagrams/` から `../diagram.css` で読む（写した CSS はキットを更新しても変わらない）
- 図だけの調整は、HTML の `<style>` に書く（共通の CSS は変えない）

## 解説の部品（kind: explainer）

一般の解説（[台本の kind: explainer](storyboard.md)）でよく使う図を、共通の CSS の部品にしました。
見本の HTML は [`samples/_parts/`](../../samples/_parts/README.md) に 1 部品 1 ファイルで置いてあり、**写して文字と数値を書き換えれば**使えます。
解説のひな形（`src/explainer_reel_kit/data/templates/explainer.storyboard.md`）の各シーンは、どの部品を使うかと、見本の mark の名前を書いてあります。

| 部品 | 見本 | 外側のクラス | 中の要素 | 見本の data-mark | 使うシーン |
|---|---|---|---|---|---|
| 断面図（層の重なり） | `section.html` | `.section` | `.side.in` / `.side.out`（室内・室外）、`.layer`（層。幅は `style="flex:…"`、`.thin` は薄い層）、`.section-caption` | `layer_glass_in` `layer_air` `layer_coat` | しくみ |
| 比較表 | `compare.html` | `table.compare` | `thead th`（観点）、`tbody th`（比べるもの）、`tr.best` / `td.best`（おすすめ）、`.good` / `.weak` | `row_single` `row_double` `row_coated`（行に付ける） | 比べる |
| 数値の範囲（帯と目安） | `range.html` | `.range` | `.lane`（1 行）＞ `.lane-label` と `.track` ＞ `.band`（`style="--l:…%;--w:…%"`＝範囲の始まりと幅、狭い帯は `.narrow` と `<em>`）、`.axis` ＞ `.tick`・`.unit`・`.target`（目安の線） | `band_single` `band_double` `band_coated` `target` | 条件 |
| フロー（矢印の流れ） | `flow.html` | `.flow` | `.step`（`.num`・`b`・`span`）、`.to`（矢印） | `step_1`〜`step_4` | しくみ |
| カード（2〜4 枚） | `cards.html` | `.cards` | `.card` に `.badge`（番号。カードの内側の左上）、`.tag`・`.t.sm`・`.s.sm` | `card_1`〜`card_3` | 減らし方・まとめ |
| 条件の分岐 | `branch.html` | `.branch` | `.q`（問い）、`.stem`、`.paths` ＞ `.path` ＞ `.cond`（条件）と `.leaf`（答え） | `question` `leaf_cold` `leaf_sun` `leaf_both` | 選び方 |
| たとえ（身近なもの） | `analogy.html` | `.analogy` と `.map` | `.side`（身近なもの・本題）、`.eq`（≒）、`.map` の `.l`・`.mid`・`.r`（対応） | `everyday` `topic` `mapping` | 問い |

決まり:

- **色は意味で 4 色まで**: `.c-blue`（断熱・冷たい・入力）、`.c-amber`（遮熱・日射・暖かい・注意）、`.c-teal`（結果・おすすめ・安全）、`.c-gray`（その他・比べる相手）。
  1 本の動画の中で同じ意味には同じ色を使う。赤は注釈の赤枠とぶつかるので使わない
- 文字は 32px 未満にしない（部品の既定は 34〜58px）。図の題は `.part-title`（54px）、注記は `.part-note`（36px）
- 数値の範囲の帯の位置は、目盛りに合わせて計算する（値 ÷ 目盛りの最大 × 100 %）。目で合わせない
- 数値の範囲の帯は**最小の幅**（`--band-min`、既定 73px＝図の幅の 3%）を持つ。範囲がそれより狭いときは、帯の中心を範囲の中心に置く（mark の枠はこの帯の大きさ）。目安の線（`.target`）は帯の後ろに描く
- 図の中の数値は、出典のあるものだけ（[台本の出典の決まり](storyboard.md)）。見本の値は説明のための例で、出典のある値ではない
- 断面図は模式で、実寸ではないと図の中に書く（`.part-title` か `.section-caption`）
- 指したい部品（赤枠）は、層・行・帯・段・カード・答えの単位で `data-mark` を付ける（8px 以上。線は `.target` のように幅のある箱で包む）

全部品の一覧（確認画像）を作るコマンドは [`samples/_parts/README.md`](../../samples/_parts/README.md) にあります。

## コマンド

```bash
erkit diagram examples/hello-kit.storyboard.md                       # 台本のフォルダに assets/… を書く
erkit diagram examples/hello-kit.storyboard.md --out OUT --overlay OUT/check.png
erkit diagram 台本 --only s02                                         # 一部だけ
```

| 結果 | 内容 |
|---|---|
| `<出力先>/<image.ref>` | 2420×1000 の PNG。描き直すたびに上書き（前回の画像と marks は先に消す） |
| `<画像名>.marks.json` | `explainer-reel/marks@1`、`source: generated`、`how: "data-mark: <div>"`（[注釈位置の仕様](marks.md)） |
| `<出力先>/diagram-result.json` | シーンごとの状態（ok / failed）・理由・注記、`network: blocked` |
| `--overlay` の PNG | 枠を描き込んだ確認画像（枠が指したい部品に重なっているかを目で確かめる） |

終了コード: 0 すべて描けた / 1 失敗したシーンがある / 2 台本・HTML の不備で始められない（ブラウザが起動できないときも 2） / 130 人が Ctrl+C で止めた。
ブラウザは Playwright の Chromium（`python -m playwright install chromium`）か、`--channel msedge`（Windows の Edge）。

生成した PNG・marks.json・結果は commit しません（`.gitignore`）。

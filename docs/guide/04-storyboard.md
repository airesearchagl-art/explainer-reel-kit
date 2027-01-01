# 4. 台本

構成の表を、台本（`.storyboard.md`）にします。台本は動画のすべての段が読む**唯一の約束事**です。
仕様は [docs/design/storyboard.md](../design/storyboard.md)、ひな形は [テンプレート](../../src/explainer_reel_kit/data/templates/storyboard.md)、書いた例は [samples/u-value/u-value.storyboard.md](../../samples/u-value/u-value.storyboard.md)。

## 自分の題材のフォルダを作る（人が打つコマンド）

サンプルを写して、名前を変えます（例: 題材の id を `glass-choice` にする）。

```powershell
New-Item -ItemType Directory reels -Force | Out-Null
if (-not (Test-Path reels\_shared)) { Copy-Item samples\_shared reels\_shared -Recurse }
Copy-Item samples\u-value reels\glass-choice -Recurse
Rename-Item reels\glass-choice\u-value.storyboard.md glass-choice.storyboard.md
Rename-Item reels\glass-choice\u-value.actions.yaml glass-choice.actions.yaml
```

- 説明図の共通の CSS（`samples\_shared`）も `reels\_shared` に写します。説明図の HTML（`reels\<id>\diagrams\…`）は CSS を `../../_shared/diagram.css` で読むので、サンプルと同じ書き方のまま使えます
- 台本の `id` と操作定義の `reel_id` を、新しい id（`glass-choice`）に書き換えます。操作定義のファイル名は `<id>.actions.yaml` です
- `reels\` は自分の作業のフォルダです。社外秘の台本を含むことがあるので、キットのリポジトリに commit しないでください

## 解説（explainer）のとき

種別が `explainer` なら、サンプルを写す代わりに**解説のひな形**から始めます。ひな形にはシーンの並び（構成の決まり）・各シーンで話すこと・使う部品と mark の名前・出典の一覧の置き場が書いてあります。
書いた例は [samples/window-condensation/](../../samples/window-condensation/README.md)。

人が打つコマンド（例: 題材の id を `cold-draft` にする）:

```powershell
New-Item -ItemType Directory reels -Force | Out-Null
if (-not (Test-Path reels\_shared)) { Copy-Item samples\_shared reels\_shared -Recurse }
New-Item -ItemType Directory reels\cold-draft\diagrams -Force | Out-Null
Copy-Item src\explainer_reel_kit\data\templates\explainer.storyboard.md reels\cold-draft\cold-draft.storyboard.md
Copy-Item samples\_parts\flow.html reels\cold-draft\diagrams\s03_flow.html
```

- 台本の先頭の `id`・`output_name`・`title` を書き換える（`schema_version: kit-1.1.0` と `kind: explainer` はそのまま）
- 説明図は、シーンのコメントにある部品の見本（`samples\_parts\…html`）を `diagrams\` に写して書き換える（上の最後の行がその例）。写したら CSS の参照を `../_shared/diagram.css` から **`../../_shared/diagram.css`** に直す（[05-visuals.md](05-visuals.md)）
- 使わないシーンは消してよい（5 シーン以上は残す。順番は入れ替えない）

### 出典の一覧（SOURCES.md）

解説では、台本の隣に `SOURCES.md` を置き、台本と一緒に直します。形はひな形の最後のコメントにあります（例 [samples/window-condensation/SOURCES.md](../../samples/window-condensation/SOURCES.md)）。

```markdown
# 数値・事実の根拠（題名）

## 使った数値
| 値 | 使った場所 | 根拠 |
|---|---|---|
| 20℃・湿度 60% の空気の露点は約 12℃ | s02 の説明図・ナレーション | [1] の「結露が発生する温度と湿度の関係」 |

## 使った事実
| 事実 | 使った場所 | 根拠 |
|---|---|---|

## 資料
1. 発行者「資料名」（版・年）頁・節 — URL（確かめた日 YYYY-MM-DD）

## 未確認
- （確かめられなかった数値・規格の番号。台本ではまだ言わない）
```

- 「確かめた日」は、そのセッションで資料を開いて読んだ日（下の「出典の決まり」）
- 確かめた資料に無い数値は使わない。言いたいときは「未確認」に書き、人に確かめてもらう

## 台本の形

```markdown
---
id: u-value
title: 窓の断熱性能（U 値）の見方
schema_version: kit-1.0.0
audience: A
kind: tool_intro
confidentiality: general
aspect: "16:9"
output_name: u_value
---

# 窓の断熱性能（U 値）の見方

## intro
（yaml ブロック: summary・prerequisites・duration_note）
ナレーション

## s01: 熱の逃げ方を知る
（yaml ブロック: where・image・recipe・recipe_params・capture）
ナレーション（段落ごとに空行）

## outro
（yaml ブロック: summary・checks・next）
ナレーション
```

| 書くところ | 決まり |
|---|---|
| 先頭の `---` の中（reel） | `id` は英小文字・数字・`-`・`_`。`confidentiality` は聞き取りで**人が決めた**値。`aspect` は必ず引用符で囲む |
| `## s01: 見出し` | シーン id（`s01`…）と、行動で終わる見出し。id は重複させない。`intro`・`outro` は使えない |
| yaml ブロック | 見出しのすぐ下に ```` ```yaml ```` で。`image.ref` は台本ファイルからの相対パス（`/` 区切り） |
| ナレーション | yaml ブロックの下の文章。**段落（空行で区切る）＝赤枠 1 つ**。`mark` を 3 つ並べたら段落も 3 つ |
| HTML コメント | `<!-- -->` の中は読まれない。数値の根拠や作り方のメモに使う |

## ナレーションの書き方

- 話し言葉で、1 文を短く（目安 40 字まで）。1 段落は 1〜3 文
- 画面に出す文字（`on_screen_text`）とナレーションは同じにしない。画面は要点、声は説明
- **読み間違いやすい語は、読みで書きます**: 英字（`U 値` → 「ユー値」、`Low-E` → 「ローイー」）、数字と単位（`1 m²` → 「一平方メートル」、`15℃` → 「十五度」）、記号
- 分野の用語の読みは、読み辞書でもそろえられます（[06-review.md](06-review.md)）
- **建築の台本では、例の辞書 `architecture` を選んでください**（`config\kit.yaml` の `voice.dictionaries: [architecture]`）。既定では使われないため、選ばないと「躯体」「端部」「A3用紙」などが誤って読まれます。辞書が置き換えるのは合成入力だけで、台本・字幕の表記は変わりません
- 数値は根拠のあるものだけ。製品で変わる値は「目安」「およそ」と言い、範囲で示します

## 声の方法を選ぶ

- **関西弁風にしたいときは Google Vids の声**（`voice.engine: google-vids`）、**それ以外は AivisSpeech**（書かなければこちら）
- Google Vids の声は、原稿が Google に渡ります。区分が `general` の台本だけで使えます
- 声の使い分け（Kori・Romy）、速さ、作る手順は [kansai-voice.md](kansai-voice.md)

## 動画クリップのシーン（画像の代わりに短い動画を見せる）

外観の 10 秒ほどの動画などを、1 シーンの画像の枠の中に流せます（slides・interactive の両方）。台本では**画像のシーンのまま**書き、どの動画を使うかは別のファイル `clips\<reel id>.yaml` に書きます。詳しい決まりは [clips.md](../design/clips.md)。

```yaml
## s03: 外観を見る
image:
  source: manual
  ref: media/s03_exterior.png       # 動画の最初のコマ（素材の段で作る: 05-visuals.md の「動画クリップ」）
  label: 実キャプチャ               # 実際に撮った動画は 実キャプチャ、CG のウォークスルーなどは 説明用再構成図
recipe: fade_sequence
capture:
  instructions: 外観の動画（clips/<reel id>.yaml）の最初のコマ
```

- **赤枠・矢印は付けません**（レシピ `highlight_box`・`arrow_move`・`morph_transition`、`recipe_params` の `mark`・`box`・`to`・`zoom`・`card` は書けない。書くと `erkit make` が合成の前に止まる）
- **動画の音は使いません**。説明はナレーションで書きます
- 動画がシーンより**長いと**シーンの終わりで切れ（切った秒数を警告に出す）、**短いと**最後のコマで止まります。ナレーションの長さに合う区間を、定義の `start`・`end` で選びます
- intro・outro には使えません。interactive では、動画のシーンに場面の指定（`scenes.yaml`）を書きません

## 対になるもの（原因と対策など）

構成で決めた対（[03-outline.md の「対になるものの決まり」](03-outline.md)）を、台本でも崩しません。

- 原因と対策は**同じ番号・同じ順**。対策のナレーションでも**原因の番号で言う**（「一つめの温度差には…」）
- **片方にしかないものを作らない**。書いているうちに対策が無い原因や、原因の無い対策ができたら、構成に戻って直す
- 説明図の番号（`.badge`）と色（`.c-blue` など）も、原因と対策でそろえる

## 出典の決まり

**規格の番号・出典・数値は、そのセッションで確かめたものだけを書きます。記憶で書きません。**

- 確かめる＝渡された資料で見つけた、またはそのセッションで原典（規格・公的な資料・メーカーの資料）を開いて読んだ
- 確かめていないものは、台本の HTML コメントに「未確認」と書き（例 `<!-- 未確認: 規格の番号 -->`）、最後の報告に挙げます。ナレーションでは番号を言わない・「〜の規格」のように一般的に言う、などで逃がします
- 確かめたものは、資料の名前と場所（頁・節・URL）をコメントか別のファイル（サンプルの `SOURCES.md` のように）に書きます
- AI が覚えている規格の番号・年版・数値は、正しく見えても「未確認」です

## 検証する（人が打つコマンド）

```powershell
erkit check samples\u-value\u-value.storyboard.md
erkit check --strict samples\u-value\u-value.storyboard.md
```

自分の台本なら `erkit check reels\glass-choice\glass-choice.storyboard.md` のようにパスを変えます。

| 表示 | 意味 |
|---|---|
| `OK …（区分: general、エラー 0、警告 0）` | 合格。区分が意図どおりかも見る |
| `NG …` と `[schema]` `[recipe]` `[id]` `[image]` など | 不合格。行の中身を読んで直す |
| `警告:` | 合格だが直した方がよい（シーン数・見出しの形・区分が未記入など）。`--strict` では不合格 |

**`erkit check` が通るまで直します**。エージェントは自分で実行して直し、チャットだけの AI には表示をそのまま貼って直してもらいます（[prompts/03-storyboard.md](../../prompts/03-storyboard.md) の最後）。

## AI に任せること

- 構成の表から台本を書く。区分は聞き取りで人が決めた値をそのまま書く（変えない）
- 出典の決まり（上）を守る。未確認の数値・事実は一覧にして人に渡す
- 種別が `explainer` なら解説のひな形から書き、`SOURCES.md` も一緒に書く
- 対になるもの（原因と対策など）は同じ番号・同じ順で、片方にしかないものを作らない
- 説明図のシーンは `capture.tool: html` と `capture.src`（次の段で書く HTML）まで書く
- チャットだけの AI: [prompts/03-storyboard.md](../../prompts/03-storyboard.md) を貼る

## 次へ

[05-visuals.md](05-visuals.md) で説明図を描き、画面を撮ります。

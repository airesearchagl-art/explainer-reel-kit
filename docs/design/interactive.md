# コード描画（render_mode: interactive）

ナレーションの時刻に合わせて、場面の指定（`scenes.yaml`）か Python の場面コードで 1 フレームずつ描き、ffmpeg で MP4 にする映像の作り方です。
**PowerPoint を使わない**ので、PowerPoint の無い PC（Linux・PowerPoint の入っていない Windows）でも、キットのコマンドだけで MP4 まで作れます。
使い方の手順は [05-visuals.md](../guide/05-visuals.md)（場面の指定）と [07-export.md](../guide/07-export.md)（書き出し）。実装の説明は [src/explainer_reel_kit/interactive/README.md](../../src/explainer_reel_kit/interactive/README.md)。

## 映像の作り方の切り替え

| モード | 映像 | 字幕 | 指定 |
|---|---|---|---|
| `slides`（既定） | PowerPoint で .pptx を書き出す | なし | 何も書かない |
| `interactive` | 場面の指定・場面コードで描く | 焼き込み ＋ SRT | 台本の `reel.render_mode: interactive`（kit-1.2.0）か `erkit make --render-mode interactive` |

優先順位: `--render-mode` ＞ 台本の `reel.render_mode` ＞ `slides`。`run.json` の `render_mode` に、使ったモードと決めた所（`command` / `storyboard` / `default`）を残します。

## erkit make の段

| 段 | slides | interactive |
|---|---|---|
| `capture`・`diagram`・`assets` | 同じ | 同じ（説明図・撮影画像は既定の場面で使う） |
| `voice` | ナレーションの WAV と durations.json | 同じ（`--reuse-run`・`slot_sec` も同じ） |
| `deck` | .pptx（python-pptx） | 同じ。.pptx のスライドの時刻が場面の境界と音声の位置の正本 |
| `export` | PowerPoint で無音 MP4 | **コード描画**で無音 MP4・中間データ・SRT |
| `clips` | 動画クリップを画像の枠に重ねる（deck が記録した画像の位置） | 同じ（画像の枠は既定の場面の `fit_box`。画像のフェードが終わってから重ねる）。場面の指定のあるシーンには入れられない（[clips.md](clips.md)） |
| `mux` | ナレーションを重ねる（音量そろえ・Morph の伸びの補正） | ナレーションを重ねる（音量そろえ。Morph の補正はしない） |
| `verify` | — | 出来上がった MP4 の検証（要確認でも止めない） |

- **合成の前の確かめ**: interactive で `export` を含む実行は、出力フォルダを作る前（ナレーションの合成の前）に、場面の指定を台本の原稿から仮に置いた時刻で組み立てて試し描きします。誤りは終了コード 2（`--dry-run` でも行う）。結果は `run.json` の `scenes_check`
- **前提の確かめ**: interactive は PowerPoint を確かめず、コード描画（Pillow・同梱の書体）と ffmpeg を確かめます
- `--from verify` は interactive だけ。`--from export` は描き直し（場面の指定を直したとき）
- 社外秘の台本でも、描画・書き出し・検証はこの PC の中だけ。ネットワークを使わず、静止画は台本のフォルダと出力フォルダの中のファイルだけを読みます（`run.json` の `network_checks` に「コード描画」の行）

## 場面の指定と場面コードの置き場

台本のフォルダの `scenes/<reel id>/`（無ければ、直下に `scenes.yaml` か `.py` がある `scenes/`）。どちらも無ければ、すべて既定の場面です。

- **キットは台本のフォルダの `scenes/` の下のコードだけを読み込んで実行します**（人から受け取ったコードを読み込む用途は想定しない）
- 優先順位: その場面の Python の場面コード（`<場面 id>.py`・`index.py`）＞ `scenes.yaml` ＞ 既定の場面
- **既定の場面**: 台本のシーンは slides と同じものを同じ順に出す。上から見出し（シーンの見出し）・画像（説明図の PNG・撮影画像。細い線は縮小の割合で太らせる）・画面テキスト（`on_screen_text`。`text_build` は 1 行ずつ）、画像の右下の外に**来歴ラベル**（`image.label` の `実キャプチャ`・`説明用再構成図` など）。来歴ラベルは**必ず出て、消す設定はありません**（撮影前の仮の枠は `撮影前（仮）`。文字だけのカード `recipe_params.card` は slides と同じく出さない）。字幕の帯（y 940 から）には重ねません（縦長の配置は下の「縦長」）
  - 配置（1920×1080。slides の 13.333×7.5 インチを 1 インチ ＝ 144 px で当てる。本家の interactive と同じ値）:

    | 出すもの | interactive | slides |
    |---|---|---|
    | 見出し | x 72、縦の中心 104、56px・太字。入らなければ 36px まで縮める（それでも入らなければ 2 行） | HEAD_BOX、28pt・太字 |
    | 画像 | 枠 (72, 180, 1776, 720) に縦横比を保って収める。image・compare 部品も画像の下に区分の表示の行（34px）を残す | IMAGE_BOX |
    | 区分の表示 | 右端 1848・上端 908（画像の枠の下端から 8px、字幕の帯まで 8px）、24px・TEXT2（#a9bccf）、右寄せ。部品でも画像の下端から 8px に同じ大きさ・色。撮影前は `撮影前（仮）` | LABEL_BOX、10pt |
    | 赤枠 | 線 9px（縁の中心）。フェード 0.4 秒 → 点滅 1 回 0.6 秒（前半は隠れる）。2 つ目からは前の枠を 0.3 秒で消してから | 4.5pt・同じ時間 |
    | 矢印 | 130 × 65px。出発点に 0.3 秒で現れ、到着点へ 1.2 秒で動く | 0.9 × 0.45in・同じ時間 |
    | 画面テキスト（on_screen_text） | **出さない**（slides の位置だと字幕の帯と重なるため）。注釈の出る時刻の計算には slides と同じく数える | TEXT_BOX |
  - **注釈は台本のとおり**: 赤枠・矢印の位置は slides と同じ `marks.json`（`recipe_params.mark`・`box`・`to`）、色は slides と同じ赤。出す時刻も slides と同じ決め方で、枠が複数でナレーションの段落の数と同じなら枠 k は段落 k の始まり（違えば均等に割る）、矢印は見出し・画像の後に現れて動く。`zoom` は slides と同じ範囲を切り出し、`zoom: per_mark` は段落の始まりで次の枠の範囲へ移る。効果がスライドの秒に収まらなければ slides と同じく同じ比率で縮める
  - 画像の無い場面（intro・outro）は見出しと文のカード。outro に画像があれば左に文、右に画像と来歴ラベル
- 静止画: 場面コードのフォルダの `assets/` と、その親の `assets/`
- 例: [samples/u-value/scenes/u-value/scenes.yaml](../../samples/u-value/scenes/u-value/scenes.yaml)

## 縦長（aspect: "9:16"）

台本に `aspect: "9:16"` と書くと、1080×1920 の縦長で作ります（`kit-1.3.0` から、interactive だけ）。SNS に出す約 30 秒の短い動画のためのものです。
段・きっかけ・字幕・検証は横長と同じで、変わるのは配置だけです。横長の絵は変わりません。
ひな形: [sns.storyboard.md](../../src/explainer_reel_kit/data/templates/sns.storyboard.md)。例: [window-condensation-sns](../../samples/window-condensation/window-condensation-sns.storyboard.md)。

- **座標は 720×1280 の目盛り**で書きます。描くときに 1.5 倍の 1080×1920 にします（文字の大きさ・線の太さも 1.5 倍）。横長と同じ数の文字が、スマートフォンでも読める大きさになります
- 配置（目盛り）。上から順に:

    | 出すもの | 場所 |
    |---|---|
    | 空ける所（上） | y 76 まで |
    | 見出し | 枠 (40, 116, 640, 164)。**2 行までに入る、いちばん大きい文字**（66〜36）。読点があればそこで折る。音を出さずに見ても伝わるように大きくする |
    | 画像・部品 | 枠 (40, 304, 640, 580) |
    | 来歴ラベル | 左端 40・左寄せ、画像の枠の下端から 8（部品では、それぞれの画像の左下） |
    | 字幕 | 帯 y 924〜1044。大きさ 36、1 行の幅 560（15 字ほど）、2 行まで |
    | 声のクレジット | 字幕の帯のすぐ下（最後の場面） |
    | 空ける所（下） | y 1044 から下の約 2 割。声のクレジットのほかは何も置かない |

- 右の端は 40（60px）しか空けていません。下寄りの右端にはアプリのボタンが重なりやすいので、必ず見せる来歴ラベルは左に寄せてあります。絵の右下の端に、大事なものを置かないでください
- 画像の注記（引き出し線の札・枠の文）は、枠の外へ出るときは内側へ寄せ、線も札に合わせます。幅に入らない長さなら、描く前に止まります
- 上下の空ける所は、投稿のアプリがボタンや説明を重ねる所です。範囲は投稿先・アプリの版・端末で変わるので、**投稿の前に、実際の画面で人が確かめます**（キットは確かめません）
- 画像の無い場面（intro・outro）は、題を大きく出し、その下に文。outro に画像があれば、上に文、下に画像
- `cards`・`number`・`flow`・`compare` は**縦に積みます**（`cards` は `columns` を書けば横にも並ぶ）。`table` は列の幅の合計が枠を超えると、描く前に止まります
- `box` の下端は y 924 まで。Python の場面コードも同じ目盛りで、画面の大きさは `canvas()`（`w`・`h`・`image_box`・`sub_top` など）で分かります。見出しは `draw_heading`、来歴は `draw_label`（どちらも `interactive.scenes`）
- `f.fn` の図（場面固有の絵・`model3d`）は、720×1280 の細かさで描いてから広げるので、少し甘くなります
- .pptx は横長のまま作ります（場面の時刻の正本。縦長の映像には出ません）

## scenes.yaml

形の正本は [scenes.schema.json](../../src/explainer_reel_kit/data/schema/scenes.schema.json)（`interactive/spec.py` の `json_schema()` から作る。部品を変えたら `python -m explainer_reel_kit.interactive schema`、同じか確かめるのは `schema --check`）。

```yaml
version: 1
scenes:
  s02:                                 # 場面 id（intro・シーンの id・outro）
    gap: 40                            # 任意。box の無い部品を上から積むときの間（px）
    parts:                             # 上から順に描く（後の部品が上に重なる）
      - type: header
        title: しくみをつかむ
      - type: cards
        box: [96, 250, 1728, 220]      # [x, y, 幅, 高さ]（横長は 1920×1080。字幕の帯 y 940 より上）
        items:
          - {title: ① 暖かい空気, body: 水蒸気を含む, sentence: 1}
          - {title: ② 窓で冷える, body: 空気が冷やされる, sentence: 3}
      - type: callout
        text: 室温 20℃・湿度 60％なら露点は約 12℃
        at: 露点は
```

### きっかけ

部品にも項目にも書けます。秒は書きません。

| 書き方 | 時刻 |
|---|---|
| 何も書かない | 場面の始まり（項目なら部品と一緒） |
| `sentence: 3` | その場面の 3 番目の文の始まり（文はその場面のナレーションを段落をまたいで上から数える。文の id は `<場面 id>-<番号>`） |
| `at: "露点は"` | その語句が読まれ始める時刻（文の中の文字の重みと、WAV の文中の無音から推定）。場面の 2 つ以上の文にある語句は `sentence` と一緒に |
| `delay: 0.5` | 上の時刻から何秒ずらすか（-5〜30） |
| `until: {sentence: 5}` | 部品: ここで消す。項目: ここで示すのをやめる |

項目の並び（cards・steps・table の rows・number・image・flow・compare の左右）:

- `show: each`（既定。項目は自分のきっかけで現れる）／ `show: all`（部品と一緒に現れ、項目のきっかけは示すだけ）
- 読んでいる間（自分のきっかけ → 次の項目のきっかけ・`until`・場面の終わり）は `emphasis` の動きで示す
- `dim`（読んでいない項目を沈める量。0 で沈めない）、`keep: true`（読み終えた項目を沈めない）、項目の `focus: false`（示さない）・`focus: {sentence: 4, until: {sentence: 5}}`

### 描く前に止まる誤り

知らない型・項目・動き、場面 id が台本に無い、語句がナレーションに無い・2 つの文にある、文が無い、表の知らない列、文字が枠に入らない（きっかけの直後・動きの終わり・場面の終わりで試し描きする）。
誤りは `scenes.yaml scenes.s02.parts[1]（cards）.items[0]: …` の形で場所を示します。

### 部品（12 種）

| 型 | 描くもの | 主な項目 | 動きの既定 |
|---|---|---|---|
| `header` | 画面の上の見出し（色の帯・題・罫線）、右上の進行表示と札、左下の注記 | `title`・`size`・`label`・`progress`・`foot` | `fade-in` |
| `heading` | 場面の中の見出し 1 行（番号の丸・続きの文・上の罫線） | `text`・`size`・`badge`・`sub`・`align`・`rule` | `fade-in` |
| `title` | 中央の題（大きさの違う行を縦に。行ごとにきっかけ） | `lines` | `fade-in` |
| `cards` | カードを読み上げ順に点灯（横・縦・格子、番号の丸・間の矢印・下の括弧） | `items`・`columns`・`numbered`・`arrows` | `stagger`・`emphasis: roomhighlight` |
| `steps` | 番号付きの手順（印 number・check・cross・dot・arrow、縦・横） | `items`・`marker`・`direction`・`boxed` | `stagger`・`roomhighlight` |
| `table` | 表の行・列の強調（**行・列は見出しの文字で指す**） | `columns`・`widths`・`rows`・`highlights`・`theme` | `stagger`・`roomhighlight` |
| `number` | 数値の強調（大きな数字・単位・説明、割合の帯） | `items`（`value`・`unit`・`caption`・`ratio`） | `counter` |
| `image` | 画像を並べる・重ねて切り替える、注釈（枠・丸・注目点・引き出し線）。画像ごとに来歴ラベルを右下の外に必ず出す（下の注） | `images`（`src`・`label` など）・`annotations` | `clipreveal`・`roomhighlight` |
| `compare` | 左右（縦長では上下）の比較（題・本文・要点・結論・画像） | `left`・`right` | `slidein`・`roomhighlight` |
| `callout` | 要点の囲み・帯・札・面、同じ場所で入れ替わる文、語句のマーカー | `text` か `texts`・`style`・`mark` | `stagger`・`switch: fadethrough` |
| `flow` | 札・箱・文字を横に（縦長では縦に）並べて矢印でつなぐ | `items`・`arrows` | `stagger`・`roomhighlight` |
| `model3d` | SketchUp などの GLB の建物。断面でひらく（`cut`）・階ごとに持ち上げる（`lift`）・組み上がる順に見せる（`assemble`）。来歴ラベルを必ず出す。任意の依存 `.[model3d]` | `src`・`moves`・`labels` | — |

**画像の来歴ラベル（`image`・`compare` の画像）**: 画像ごとに右下（縦長では左下）の外へ必ず出し、消す項目はありません。

- 台本の画像（中間データの場面の画像と同じファイル。中身が同じなら `scenes/assets/` に写したものも）: 台本の `image.label`。部品の `label` に違う値を書くと書き方の誤り（終了コード 2）
- それ以外の静止画（`scenes/assets/` などに置いたもの）: 部品の `label`（`実キャプチャ`・`途中成果`・`説明用再構成図`）。書かなければ `説明用再構成図`。キットはその画像の来歴を確かめられないので、実際の画面と名乗らない方に倒します。実際に撮った画面なら `label: 実キャプチャ` と書きます
- Python の場面コード（`f.img`）で画像を出すときは、来歴を `f.text` で自分で書きます（キットは止めません）

どの型にも `box`・きっかけ（`at`・`sentence`・`delay`）・`until`・`speed` が書けます。

#### 3D の建物（`model3d`）

0.6.0 から。`interactive/model3d/` に、GLB の読み込み（`glb`）・階と種類の決め方（`rules`）・切り口（`cut`）・描画（`view`、ModernGL）を分けて置きます。部品は `parts/model3d.py`。ModernGL・NumPy は使うときだけ読み込み、無ければ入れ方を添えて描く前に止まります。

| 点 | 決まり |
|---|---|
| 単位 | GLB はメートル。`depth`・`point` は mm で書く |
| 注意 | 大きさがおかしい・階や種類が分からない・線だけの図形があるときは、`[scenes] 注意:`（合成の前の確かめ）と `[interactive] 注意:`（書き出し・sheet・stills）に出し、`run.json` の `warnings` に残す。止めない |
| 止まる所 | 壊れた GLB・`.3d.yaml` の書き間違い・OpenGL 3.3 の使えない PC は、合成の前の確かめで、ファイルや項目の名前を添えて止まる |
| 描画の場 | モデルと大きさの組ごとに持ち、描く間だけ自分の場に切り替える（大きさの違う 3D を 1 本の動画に入れても混ざらない） |
| 階と種類 | グループの名前から（`2F_柱`）。種類の並びが組み上がりの順: 基礎・躯体・外装・屋根・設備・内装・外構 |
| 階の中の人 | 入っているグループ（家具など）と一緒に出す。人・樹木は断面で切らず、手前の物は薄くする |
| 切り口 | 部材ごとに線をつないで塗る。1 か所でも閉じない部材は塗らず、線だけにする |
| 来歴ラベル | 必ず描く。`説明用再構成図`（既定）か `途中成果` だけ |
| 絵のためおき | 同じ部品の前の絵を消してから次を描くので、1 枚だけ残る |
| GLB の置き場 | 場面のフォルダの `assets/` に限る。外に置くと、差し替えても古い区間を使い回すため。絶対パス・`..`・別の PC を指す名前は、開く前に止める |
| 読めないもの | 圧縮された GLB、外のファイルや URL を読む glTF（止まる） |

GLB の隣の `<名前>.3d.yaml`（無くてもよい）で、決め方を変えられます:

```yaml
scale: 0.001                                    # 単位が違うモデルの倍率
floors: {1F: [0, 4000], 2F: [4000, 8000]}       # 名前で決まらない部材の、階の高さの範囲（mm）
stages:                                         # 種類と、名前に含む語。並びが組み上がりの順
  - {name: 躯体, words: [柱, 梁, スラブ]}
  - {name: 外装, words: [外壁, 窓]}
hide: [作業用]                                   # 描かない部材
fixed: [樹木]                                    # 切らず、持ち上げない部材
```

色の名前: `text`・`text2`・`text3`・`teal`・`teal_d`・`amber`・`blue`・`green`・`coral`・`ink`・`line`。
部品の見本の静止画（ダミーの中身）は `python -m explainer_reel_kit.interactive gallery --out フォルダ`（PNG はリポジトリに入れない）。

### 動き

`motion`（現れ方）・`emphasis`（読んでいる所の示し方）・`switch`（入れ替え方）に名前を書きます。名前はモーション見本帳の見本の id にそろえ、長さの既定は説明動画向けに短くしてあります（見本帳の値は `interactive/motion.py` の `Motion.book`）。`speed` で長さを割ります（0 より大きく 4 まで。`speed: 2` で半分）。

| 値 | 役割 | 既定の長さ（秒） |
|---|---|---|
| `fade`・`fade-in`・`stagger`・`stagger-T03`・`slidein`・`clipreveal`・`wipe` | 現れ方 | 0.4 |
| `cut` | 現れ方 | 0 |
| `typewriter` | 現れ方（1 文字ずつ） | 1 文字 0.01 |
| `roomhighlight`・`fill`・`underline`・`marker` | 強調 | 0.3 |
| `callout` | 強調（点 → 引き出し線 → 注記） | 0.55 |
| `hotspot` | 強調（くり返し） | 周期 1.1 |
| `counter` | 数値 | 0.8 |
| `fadethrough` | 入れ替え | 0.09 ＋ 0.21 |
| `beforeafter` | 比べ方（左右の画像） | 2.2 |

`model3d` のほかは、ぼかし・拡大縮小・3D を描かず、位置と濃さだけを使います。

## Python の場面コード（部品で足りないとき）

- `scenes/<reel id>/<場面 id>.py` に `def scene(f, t, T)`、または `index.py` に `SCENES = {'<場面 id>': 関数}`（任意で `subtitle(f, frame, T)`＝字幕の描き方、`AT_WEIGHTS`＝`T.at` の推定の重み）
- `f`: 表示リスト（`f.text`・`f.text_box`・`f.rr`・`f.focus`・`f.veil`・`f.circ`・`f.path`・`f.img`・`f.tag`・`f.badge`）。文字が入らなければ `LayoutError` で止まる
- `t`: 秒（フレームの先頭）。状態を持たないので、どの秒の静止画もすぐ出せる
- `T`: 時刻の問い合わせ。`T.S(文)`・`T.E(文)`・`T.at(文, 語)`・`T.by_id[場面]`。**秒を直書きしない**
- 道具: `from explainer_reel_kit.interactive.engine import *`、`from explainer_reel_kit.interactive.parts import Table, card_text`
- 字幕の帯（y 940 より下）には描かない
- 例: [tests/fixtures/interactive/window-condensation-python/](../../tests/fixtures/interactive/window-condensation-python/)（同じ絵を scenes.yaml で書いた例は [window-condensation/](../../tests/fixtures/interactive/window-condensation/)）

## 中間データ（render timeline）と字幕

形の正本は [render-timeline.schema.json](../../src/explainer_reel_kit/data/schema/render-timeline.schema.json)（`format: explainer-reel/render-timeline@1`）。30 fps・1920×1080。

- 場面の境界は .pptx のスライドの開始。ナレーションの WAV は「スライドの開始 ＋ 切替効果 ＋ pre_pause_sec」に置かれる（mux と同じ）
- **文の時刻は WAV の実尺から測る**: 合成の分割の境目は durations.json の `chunk_frames` から、分割の中の文の境目は、読点と文末で区切った断片の並びを、WAV の無音で区切られた声に全体で当てて選ぶ（`interactive/align.py`。無音の長さ・声の長さ・読点の位置を合わせて見る。読点の間のほうが長い声でも取り違えない）（`timing: measured`）。無音が 1 つも無ければ文字の重みで按分する。`chunk_frames` の無い記録は文字の重みで推定（`timing: estimated`）。固定尺の枠で無音を詰めた記録は詰めた後の秒に直す
- **字幕** = 文ごと（文末の句点を落とす）。2 行に入らなければ読点の直後で分ける（英数字の途中・禁則では折らない。3 行は誤り）。字幕どうしは重ならない
- **行落ちを避ける**（0.5.2 から）: 見出し・本文・カード・字幕で、最後の行が 2 文字以下（句読点・閉じ括弧は数えない）になるときは、前の行の切れ目を前へずらして最後の行を長くする（`engine.balance_last_line`。英数字の途中・禁則では折らない）。行の数が増えるならずらさない。字幕は 2 行目が 2 文字以下になる切れ目を避ける
- 字幕の別表記（台本の `subtitles`、Markdown では `<!-- subtitle: … -->`）があれば、その段落の字幕は別表記の文。合成には使わない（[storyboard.md](storyboard.md)）
- **SRT と焼き込みは同じ cues から作る**（時刻は表示フレームの始まりをミリ秒に切り捨て）
- ナレーション音声のクレジットは、最後の場面の左下に出す

## 出力（slides の出力に加えて）

```text
<出力フォルダ>/
  <output_name>.srt              字幕
  checks/                        検証結果.md・verify.json・screen_text.json・cue_points.json・ffprobe.json
  checks/resync.md・resync.json  作り直したときの前後の比較（前の中間データがあるとき）
  work/render-timeline.json      中間データ
  work/pauses.json               文中の無音（T.at が使う）
  work/interactive/build/        600 フレームごとの区間（入力のハッシュが同じなら使い回す）
  work/<output_name>.silent.mp4  描いた無音 MP4
```

## 検証（verify）

| 手順 | 内容 |
|---|---|
| probe | 尺・解像度・fps・フレーム数を中間データと照合 |
| decode | 映像・音声を最後までデコードし、エラーの出力が無いこと |
| audio | 音声の正本と一致（正本を渡したときだけ。`erkit make` は省く） |
| subs | 全フレームの字幕の帯を調べ、字幕の表示フレームが cues と一致。MP4 の隣の SRT とも照合 |
| frames | 字幕・場面の切り替わりの前後のフレームを MP4 から取り出し、描画結果と画素で比べる |
| speech | MP4 の声から文の切れ目を測り直し、絵の動きと字幕に使った文の時刻と比べる（下の「声と文の時刻」） |
| text | 画面の文字を集め、`verify.yaml` の禁止語と照合 |

**声と文の時刻（speech）**: ほかの手順は、中間データの時刻どおりに描けたかを見ます。時刻そのものが声とずれていると、全部合格してしまいます。speech だけが、できた MP4 の声と比べます。次のどれかがあれば要確認です。

| `kind` | 意味 |
|---|---|
| `shift` | 声から測り直した切れ目と、文の始まりが 0.2 秒より離れている |
| `length` | 1 拍の長さが、動画の真ん中の値の 1.42 倍か 0.70 倍を外れ、文の長さで見込むばらつきも大きく超えている（文が 2 つ以上ある段落だけ） |
| `unclear` | 別の所で切っても、合い方がほとんど変わらない（読点の間と紛らわしい） |
| `no_gap` | 文の切れ目に、声の無音が無い（時刻は目安） |

- 声の無い動画（音なし）では省く
- 拍は文章からの目安（`interactive/moras.py`）。英字の語（SketchUp、BIM など）は、語として読む長さと 1 字ずつ読む長さの両方を試し、声に合うほうを使う
- **切れ目を取り違えていても、気づけないことがある。** 測り直しも同じ選び方をするので、選び方そのものが外れた所は「OK」になることがある。間の長さで見分けにくい声では、動画を聞いて確かめる
- 見つけられないもの: 文の中の語の時刻（`at:` の語。文の中は文字の重みの目安と読点の間で決める）、段落や場面の始まりのずれ（段落の境目は合成の記録から正確に決まるので、比べる基準に使っている）、0.2 秒以下のずれ

動画クリップを重ねたシーン（`run.json` の `stages.clips.scenes`）は、その区間について次のように扱います（[clips.md](clips.md)）:
- frames: 画像の枠の中は、描いた絵ではなく動画なので比べない（描いた絵の枠の中を MP4 の同じ所で置き換えてから比べる。枠の外の見出し・区分の表示・字幕は比べる）
- text: 場面の文字を数えない（動画の中の文字は確かめていない、と `検証結果.md` に書く）。字幕は数える

`verify.yaml` は場面コードのフォルダかその親に置きます（無くてもよい。書き方は `interactive/verify.py` の先頭）。題材の固有の語は公開のリポジトリに入れません。
`erkit make` は要確認でも止めず（終了コード 0）、`run.json` の `stages.verify`（`stage_status` は `needs_review`）と `warnings` に残します。

## 道具（python -m explainer_reel_kit.interactive）

`erkit make` の出力フォルダを使うときは、`--project <出力フォルダ> --timeline <出力フォルダ>/work/render-timeline.json --pauses <出力フォルダ>/work/pauses.json --scenes <場面のフォルダ>` を渡します。

| サブコマンド | 内容 |
|---|---|
| `sheet --cues [--scene ID]` | scenes.yaml の場面ごとに、きっかけの直前・直後・動きの終わりの 3 枚を並べた一覧画像（`checks/sheets/`） |
| `sheet 秒 秒 …` | 指定した秒のフレームを 2×2 に並べた一覧画像 |
| `stills 秒 …` | 指定した秒の静止画 |
| `render --out X.mp4` | 全編を描いて MP4 にする |
| `analyze-audio --audio 音声` | 音声から文中の無音を取り出す |
| `verify --video X.mp4` | 出来上がった MP4 の検証（`--steps speech` で、声と文の時刻だけを確かめ直す） |
| `gallery --out フォルダ [--type 型]` | 部品の見本の静止画 |
| `schema [--check]` | scenes.yaml の JSON スキーマを書き出す・同じか確かめる |

終了コード: 0 成功 / 1 検証が要確認・描けない / 2 引数・入力の誤り。

## はまりやすい点を仕組みで防ぐ

| 点 | 防ぎ方 |
|---|---|
| 連結で時刻がずれる | 区間は 600 フレーム固定（30 の倍数）。場面の境界では切らない |
| 色がずれる | 書き出しも取り出しも bt709・limited を明示する |
| 図面の細線が消える | 縮小の割合で線を太らせる（既定の場面も） |
| 表の行の取り違え | 行・列は見出しの文字でだけ指定（番号・無い見出しは誤り） |
| 文字のはみ出し | 入らなければ場面・秒・フレームを添えて止まる |
| 尺が 1 ms 弱短く出る（新しい ffmpeg） | 区間・連結・ナレーションの合成の全部に `-movie_timescale` を付け、編集リストをミリ秒で丸めない |

## 書体と依存

依存は Pillow と ffmpeg だけ（部品 `model3d` を使うときだけ ModernGL と NumPy）。書体は同梱の Noto Sans JP（Regular・Bold の OTF、SIL OFL 1.1。[fonts/README.md](../../src/explainer_reel_kit/interactive/fonts/README.md)、[THIRD_PARTY.md](../../THIRD_PARTY.md)）。`erkit doctor` の「コード描画」の行で確かめます。

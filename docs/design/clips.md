# 動画クリップ（段 clips、0.5.0 から）

1 シーンの画像の代わりに、短い動画（外観の 10 秒ほどの動画など）を見せます。書き出した無音 MP4 の、そのシーンの区間の
**画像の枠の中だけ**を、動画で上書きします（ffmpeg の overlay）。見出し・区分の表示・字幕・背景は、書き出した映像のままです。

- 台本のスキーマは変えません。動画のシーンは、台本では画像のシーンのまま（`image.source: manual`。画像は動画の 1 コマ）
- PowerPoint の .pptx には動画を埋め込みません（1 コマの画像が入ります）。動画が入るのは MP4 だけ
- slides と interactive の両方で使えます

## 定義ファイル

台本と同じフォルダの `clips/<reel id>.yaml`:

```yaml
format: explainer-reel-kit/clips@1
scenes:
  s03:                              # 台本のシーンの id（intro・outro は不可）。1 シーンに 1 本
    path: ../media/exterior.mp4     # この定義ファイルからの相対パスか、絶対パス（この PC のファイル）
    sha256: 0123…                   # 任意。書けば合成の前に確かめる（erkit clips poster が表示する）
    start: 2.0                      # 任意。使う区間の始め（動画の中の秒。省略は 0）
    end: 12.0                       # 任意。使う区間の終わり（省略は動画の終わり）
```

ファイルが無ければ段 `clips` は省き（`run.json` の `stages.clips` は `skipped`）、出力は今までと同じです。

## 台本のシーン

```yaml
## s03: 外観を見る
image:
  source: manual
  ref: media/s03_exterior.png       # 動画の 1 コマ（erkit clips poster で作る）
  label: 実キャプチャ               # 区分の表示。実際に撮った動画は 実キャプチャ、CG のウォークスルーなどは 説明用再構成図
recipe: fade_sequence               # 注釈（赤枠・矢印）は書けない
capture:
  instructions: 外観の動画（clips/<reel id>.yaml）の 1 コマ
```

1 コマの画像は次で作ります（`image.ref` に PNG を書き、動画の sha256 と区分の表示を表示する）:

```text
erkit clips poster <台本> --scene s03 [--at 秒] [--force]
```

## 合成の前に止める（終了コード 2）

`erkit make` は、ナレーションを合成する前（出力フォルダを作る前。`--dry-run` でも）に確かめ、シーンの id を付けて止めます。

| 誤り | 例 |
|---|---|
| 定義の形 | `format` が違う、知らない項目、`path` が無い、`start`・`end` が数でない・負・逆、`sha256` の形 |
| 台本と合わない | 台本に無いシーン、`intro`・`outro` |
| 動画のシーンに書けないもの | レシピ `highlight_box`（赤枠）・`arrow_move`（矢印）・`morph_transition`、`recipe_params` の `mark`・`box`・`to`・`zoom`・`card`、`image.source` が manual でない |
| interactive で場面の指定がある | `scenes.yaml` の場面・場面コード（`<id>.py`）のあるシーン（既定の場面だけ） |
| 素材 | 動画が無い、ffmpeg で読めない、`start`・`end` が動画の長さの外、`sha256` の不一致 |
| この PC の外 | URL・ネットワークの場所（`\\server\share`、`//server/share`）。社外秘の台本では `run.json` の `network_checks` にも出す |

ネットワークドライブに割り当てた文字（`Z:` など）は見分けられません。社外秘の動画は、この PC のディスクに置いてください。

## 重ねる区間と枠

| | slides | interactive |
|---|---|---|
| 区間 | シーンの切替の後のコマから、次のシーンの最初のコマの前まで。PowerPoint はスライド 1 枚ごとの表示時間（切替効果＋自動切替）をコマの長さに切り上げて書き出す（例 1000/33 fps、1 コマ 33 ms）ので、1 枚ごとに切り上げたコマ数を足して決める。Morph の追加時間は、切り上げた合計と書き出した映像の長さの差から（mux と同じ決め方）求める | 画像のフェードが終わってから（中間データの `appear.image` ＋ 0.7 秒）、シーンの終わりまで |
| 枠 | deck が置いた画像の位置（`run.json` の `stages.deck.image_rects`、スライドに対する比）を、書き出した映像の大きさに掛ける | 既定の場面と同じ（`interactive.scenes.fit_box`: 1 コマの画像の縦横比で `IMAGE_BOX` に収める） |

- 動画は枠に縦横比を保って収めます（余りは透明。後ろの 1 コマの画像が見える）。フレームレートは書き出した映像にそろえます（`r_frame_rate` の値のまま。例 `1000/33`）
- 重ねる区間はコマの番号で決め、ffmpeg の `enable` はコマの真ん中の時刻で切ります。動画のコマは半コマ早く置き、最後のコマはいつも 3 コマ余分に足します（丸めで 1 コマ足りず、下の 1 コマの画像が見えるのを防ぐ。区間の外には出ない）
- **短いとき**: 動画の区間がシーンより短ければ、最後のコマで止めて埋めます（くり返さない）。`run.json` の `stages.clips.info` に秒数
- **長いとき**: シーンの終わりで切り、切った秒数を警告に出します（画面と `run.json` の `warnings`）。使う区間は定義の `end` で選べます
- ナレーションの長さ・音声の位置・ほかのシーンの映像は変えません。素材の音は使いません
- 書き出した無音 MP4（`work/<output_name>.silent.mp4`）は変えず、`work/<output_name>.clips.mp4` に書きます。`mux` はこちらを使います。`--from clips` で重ね直せます

## 記録

`run.json` の `stages.clips`（と `work/clips.json`）: 定義のパス、シーンごとの動画のパス・sha256・使った区間・重ねた区間（秒とフレーム）・枠（画素）・止めた秒・切った秒。

## 検証（interactive）

`verify` は、動画を重ねた区間の画像の枠の中を比べず、場面の文字を数えません（[interactive.md](interactive.md) の「検証（verify）」）。

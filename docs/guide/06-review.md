# 6. 確認（試作・スライド・読み）

MP4 にする前に、段の順番・スライドの見え方・ナレーションの読みを確かめます。

## 1. 段の順番を見る（何も作らない）

```powershell
erkit make samples\u-value\u-value.storyboard.md --serve samples\u-value\app --dry-run
```

出力先・声・段ごとの入力と出力が表示されます。社外秘の台本なら、この時点で「この PC の外へ出る設定」が無いかも確かめます（あれば終了コード 1 で止まります）。

## 2. 試作する

画像がまだそろっていなくても、灰色の枠と既定の位置で最後まで作れます。

```powershell
erkit make samples\u-value\u-value.storyboard.md --serve samples\u-value\app --allow-placeholders --label 試作
```

出力フォルダ（`<日付>_u-value_試作`）の中を見ます:

| 見るもの | 確かめること |
|---|---|
| `u_value.pptx`（PowerPoint で開く） | 動き（赤枠・矢印の順番）、文字の大きさ・はみ出し、見出し。**文字の最後の 1〜2 文字だけが次の行に落ちていないか**（説明図・スライドの文字。はみ出しが無くても起きる） |
| `work\check\overlay.png` | 赤枠・矢印が、指したい部品に重なっているか。段落の順と枠の順が合っているか。枠の左上の番号札（`1 card_1` など）は、この確認画像にだけ出る目印で、動画には出ません |
| `run.json` の `warnings` | 位置の決まらない注釈・足りない画像など |

## 3. 読みを確かめる

AivisSpeech を起動しておいてから:

```powershell
erkit voice kana samples\u-value\u-value.storyboard.md --sentences --out output\u-value\kana.md
```

- 読みが違う語は、読み辞書に書きます。建築の用語なら例の辞書があります: `erkit voice kana samples\u-value\u-value.storyboard.md --dictionary architecture`
- 自分の辞書は `dictionaries\<名前>.yaml` に置き、`config\kit.yaml` の `voice.dictionaries` に名前を書きます（書き方は [narration.md](../design/narration.md)）
- 読みで直せない語は、台本のナレーションを読みのとおりに書き換えます（「ユー値」「ローイー」など）。interactive の字幕には、段落の直後の `<!-- subtitle: … -->` で元の表記を出せます（[07-export.md](07-export.md) の「字幕」）
- **特に見る語**: 同じ漢字で読みが 2 つある語は、読み上げが文脈どおりにならないことがあります。建築の用語に多いので、`--sentences` の結果で必ず確かめます。例: 日影（日影規制・日影図では「にちえい」、日常では「ひかげ」）。違っていれば読み辞書に足すか、ナレーションを読みで書きます
- 抑揚・間は、試作の MP4 を聞いて確かめます。文ごとに聞き比べるなら、作った後に `erkit voice review`（[07-export.md](07-export.md) の「読みを文ごとに確かめる」）

## 4. 直す

| 気づいたこと | 直す場所 |
|---|---|
| 言い回し・順番 | 台本のナレーション・シーンの並び |
| 枠の位置・大きさ | 説明図の `data-mark` を付ける要素、操作定義の `marks`（座標は書かない） |
| 文字がはみ出す・小さい | 説明図の HTML、台本の `on_screen_text` を短く |
| 最後の 1〜2 文字だけが次の行に落ちる（行落ち） | 文を短くするか、区切りの位置（読点・語の切れ目）で改行する（説明図の HTML・台本の見出し・`on_screen_text`）。slides では、見出しと画面の文字で行落ちしそうな所を `erkit check`・`erkit make` が「注意: [行落ち]」で教えます（見込み。文は変えない。合否には入れない。台本の `render_mode` が interactive なら `erkit check` は出さず、`--render-mode slides` で作るときに `erkit make` が出す）。interactive は、最後の行が 2 文字以下になるときは前の行の切れ目をずらして描きます |
| 読み | 読み辞書か、ナレーションの書き方 |

直したら、もう一度 `erkit check` → 試作 の順で確かめます。

## 公開の前に

動画を人に見せる・公開する前に、台本・説明図・PowerPoint（.pptx）をまとめて確かめます。

- **実在の会社・人・製品・地名を思わせる名前を、架空の名前に置き換えたか**（説明のための例の名前も含む。台本のナレーション・`on_screen_text`、説明図の HTML、PowerPoint で直した文字のすべて）
- 区分（`confidentiality`）の決まりはこれで変わりません。社外秘を含む材料の扱いは [confidentiality.md](confidentiality.md) のとおり

## AI に任せること

- `--dry-run` と試作の表示、`run.json` の `warnings` を読んで、直す場所を提案する
- `erkit voice kana` の結果から、読み辞書に足す語を提案する（足すかは人が決める）
- スライドと確認画像は人が見る（AI は画面を見られないことがある）

## 次へ

[07-export.md](07-export.md) で MP4 にします。

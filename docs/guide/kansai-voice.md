# 関西弁風の声で作る（Google Vids）

関西弁風の声は、Google Vids で人が作った声をキットに取り込んで使います。それ以外の動画は、いつもどおり AivisSpeech で作ります。

## どちらの声を使うか

| 作りたい動画 | 声の方法 | 台本の `voice` |
|---|---|---|
| ふつうの説明動画 | AivisSpeech | 書かない（または `engine: aivisspeech`） |
| 関西弁風の動画 | Google Vids | `engine: google-vids` と `speaker` |
| 社外秘を含む・分からない | **AivisSpeech だけ** | `google-vids` は選べない |

Google Vids では、ナレーションの原稿が Google に渡ります。区分が `general`（公開済みの情報・一般的な知識だけ）の台本でしか使えません。`confidential` や未記入のままなら、キットが止まります。同じフォルダに同じ題材の台本（本編 `x` と SNS 版 `x-sns`）があり、その片方が社外秘のときも、原稿を書き出す前に止まります。別のフォルダや、まったく違う `id` の台本は見つけられないので、人が確かめてください。

### Kori と Romy の使い分け

| 声 | 高さ | 向いている題材 |
|---|---|---|
| Kori | 低め | 物・つくり・寸法など、仕組みを説明する回 |
| Romy | 高め | 人の動き・暮らし・季節など、身近な場面から入る回 |

- 迷ったら、冒頭の問いの主語で決めます。物なら Kori、人や暮らしなら Romy
- 1 本の動画の中では声を替えません
- 題材と声の高さから決めた目安です。合わないと思ったら、両方作って聞き比べてください

### 速さ

標準は **1.15 倍**、上限は **1.25 倍**です。台本の `speed` に 1.0〜1.25 で書きます。1.25 を超えると止まります。高さは変わりません。

Google Vids の側では速さを変えないでください。Vids で速くした音は、キットでは見分けられません。その上にキットの速さが重なり、1.25 倍を超えてしまいます。

## 作る手順

前もって要るもの: Google Vids を使える Google アカウント、ffmpeg。AivisSpeech は要りません。

### 1. 台本に声を書く

```yaml
schema_version: kit-1.3.0
confidentiality: general
voice:
  engine: google-vids
  speaker: Kori
  speed: 1.15
```

見本は [samples/kansai-voice/](../../samples/kansai-voice/kansai-voice.storyboard.md) です。読み違えやすい語は、かなで書きます。画面の字幕は、段落の後に `<!-- subtitle: 元の書き方 -->` と書くと、漢字や英字のままにできます。

### 2. 原稿を書き出す

```powershell
erkit voice vids-export samples\kansai-voice\kansai-voice.storyboard.md
```

表示されたフォルダに `原稿_貼り付け用.txt` と `手順.md` ができます。この時点では、どこへも送っていません。

### 3. Google Vids で声を作る（人がします）

1. 新しい動画を作り、場面を 1 つにします
2. ナレーションの欄に、原稿を全部貼ります（1 文 1 行のまま）
3. 声を台本と同じ名前（Kori か Romy）にして、ナレーションを入れます。速さは変えません
4. MP4 に書き出して、この PC に保存します

画面の言葉や場所は、Google の更新で変わることがあります。

### 4. 取り込む

```powershell
erkit voice vids-import samples\kansai-voice\kansai-voice.storyboard.md $env:USERPROFILE\Downloads\kansai.mp4
```

音の無い所で文ごとに分けます。できた `listen.html` を開き、**全部の文を聞いて**確かめます。文の順番が入れ替わった音や読み違いは、キットでは見つけられず、印も付きません。

- **文が抜けている・順番が違う**: Google Vids で作り直し、`--force` を付けて取り込み直します
- **読み違い**: 下の「1 文だけ読み直す」
- **文の頭や終わりが切れている・隣の文が混じっている**: `cuts.yaml` の秒を直し、`--cuts` にそのファイルを渡し、`--force` を付けて取り込み直します

「文と声がずれているかもしれない」と出たら、確かめるまで動画は作れません。文が抜けていることが多いので、印の付いた文の前後だけでなく全部を聞きます。合っていると分かったら、`cuts.yaml` をそのまま `--cuts` に渡して取り込み直すと進めます（打つコマンドは画面に出ます）。

```powershell
erkit voice vids-import samples\kansai-voice\kansai-voice.storyboard.md $env:USERPROFILE\Downloads\kansai.mp4 --cuts $env:USERPROFILE\ExplainerReelKit\output\vids\kansai-voice\Kori\cuts.yaml --force
```

文が抜けていたら、**全部の文を**作り直し、`--cuts` を付けずに `--force` で取り込みます。印の付いた文だけを読み直しても、印の無い文がずれたまま残るので、キットが断ります。作り直した音に前の `cuts.yaml` は使えません。

### 5. 動画を作る

```powershell
erkit make samples\kansai-voice\kansai-voice.storyboard.md
```

字幕・場面の長さ・音量・検証は、AivisSpeech のときと同じです。速さだけを変えるなら、台本の `speed` を直して、もう一度 `erkit make` をします。

## 1 文だけ読み直す

1. 台本のその文を、かなにする・読点を足すなどして直します（例: 「上の面どうし」→「上の面、どうし」）
2. もう一度 `erkit voice vids-export` をします。変わった文だけの `原稿_読み直し.txt` と、文の番号が出ます
3. その原稿だけを Google Vids に貼って声を作り、MP4 に書き出します
4. 番号を付けて取り込みます

```powershell
erkit voice vids-import samples\kansai-voice\kansai-voice.storyboard.md $env:USERPROFILE\Downloads\reread.mp4 --sentences 7
```

文は変えずに読み直したいだけなら、2 で `--sentences 7` を付けます。

台本を直したり文の順番を入れ替えたりした後に、前の動画をもう一度取り込んでも、声は前の文のままです。キットは変わった文に「同じ音なのに、台本の文が変わっている」と印を付けて止まります。その文の声を作り直してください。漢字やかなの書き方だけを直していて、聞いて声が合っているなら、画面に出たコマンド（`--voice-ok 番号`）で進めます。

- 読み直せるのは、前に取り込んだ音を確かめ終えた後です。「文と声がずれているかもしれない」が残っている間は、先に上の 4 を済ませます。そのまま台本を直したときは、2 で、確かめていない文も原稿に入ります
- 読み直した音に「文と声がずれているかもしれない」と出たら、読み直した文を全部聞きます。合っていれば、画面に出たコマンド（`cuts_読み直し.yaml` を使う）で進めます。違っていれば、同じ番号を全部作り直して、もう一度取り込みます

## 公開するとき

声は AI が作ったものです。公開先に、AI で作った音声についての表示の決まりがあれば、それに従います。Google Vids の利用条件も、公開の前に人が確かめてください。

## AI に任せること

- 台本を書き、`erkit check`・`erkit voice vids-export`・`erkit voice vids-import`・`erkit make` を呼ぶ
- 取り込みの表示を読み、印の付いた文を人に伝える。人が聞く前に `--cuts` や `--voice-ok` で印を消さない

## 人がすること

- 区分が `general` でよいかを決める
- Google Vids の操作と、全部の文を聞いての確かめ（抜け・順番・読み・抑揚・文の切れ目）

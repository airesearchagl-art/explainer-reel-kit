# 関西弁風の声で作る（Google Vids）

関西弁風の声は、Google Vids で人が作った声をキットに取り込んで使います。それ以外の動画は、いつもどおり AivisSpeech で作ります。

## どちらの声を使うか

| 作りたい動画 | 声の方法 | 台本の `voice` |
|---|---|---|
| ふつうの説明動画 | AivisSpeech | 書かない（または `engine: aivisspeech`） |
| 関西弁風の動画 | Google Vids | `engine: google-vids` と `speaker` |
| 社外秘を含む・分からない | **AivisSpeech だけ** | `google-vids` は選べない |

Google Vids では、ナレーションの原稿が Google に渡ります。区分が `general`（公開済みの情報・一般的な知識だけ）の台本でしか使えません。`confidential` や未記入のままなら、キットが止まります。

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

音の無い所で文ごとに分けます。できた `listen.html` を開き、文ごとに聞いて確かめます。

- **読み違い**: 下の「1 文だけ読み直す」
- **文の頭や終わりが切れている・隣の文が混じっている**: `cuts.yaml` の秒を直し、`--cuts` にそのファイルを渡し、`--force` を付けて取り込み直します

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

## 公開するとき

声は AI が作ったものです。公開先に、AI で作った音声についての表示の決まりがあれば、それに従います。Google Vids の利用条件も、公開の前に人が確かめてください。

## AI に任せること

- 台本を書き、`erkit check`・`erkit voice vids-export`・`erkit voice vids-import`・`erkit make` を呼ぶ
- 取り込みの表示を読み、印の付いた文を人に伝える

## 人がすること

- 区分が `general` でよいかを決める
- Google Vids の操作と、声を聞いての確かめ（読み・抑揚・文の切れ目）

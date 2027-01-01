# ナレーション（erkit voice）

音声合成エンジン（既定は AivisSpeech）で、シーンごとの WAV と `durations.json`（スライドの秒数）を作ります。
関西弁風の声は、Google Vids で人が作った音を取り込んで作ります（下の「Google Vids の声」。使い方は [kansai-voice.md](../guide/kansai-voice.md)）。
コード: `src/explainer_reel_kit/narration/`。

```text
erkit voice list                                   # エンジンへの接続と声の一覧（既定の声があるか）
erkit voice synth examples/hello-kit.storyboard.md  # 台本から WAV と durations.json
erkit voice synth narration-input.json --out-dir 出力先
erkit voice kana examples/hello-kit.storyboard.md --dictionary architecture   # 読みの確認（合成しない）
erkit voice review <台本> --run <erkit make の出力フォルダ>                    # 文ごとの読みの確かめの表と試聴ページ
```

| 引数 | 内容 |
|---|---|
| `--out-dir` | WAV と durations.json の出力先。既定は `<出力先のルート>/voice/<台本の id>` |
| `--speaker` | 声（style id。`google-vids` では名前）。台本の `reel.voice.speaker` ＞ 設定の `voice.speaker` ＞ 既定の声 より優先 |
| `--engine` / `--engine-url` | エンジンの名前と URL（既定: 台本・設定・`aivisspeech`、URL はエンジンの既定 `http://127.0.0.1:10101`） |
| `--dictionary 名前\|パス` | 読み辞書（複数可）。`--no-dictionary` で使わない |
| `--force` | 内容が変わった既存の WAV を上書きする |
| `--reuse-from フォルダ` | 前の合成の出力先（durations.json のあるフォルダ。読むだけ）。同じ内容の WAV は写し、変わった場面も、変わっていない段落の音声はそこから切り出す（下の「作り直しの決まり」） |
| `--max-chars` | 1 回の合成に渡す最大文字数（既定 120） |
| `--config` | 設定ファイル（既定は `config/kit.yaml` を探す） |

終了コード: 0 成功 / 1 エンジンの失敗 / 2 入力・引数の誤り / 3 上書きを止めた / 4 書き込めない / 130 人が Ctrl+C で止めた。

## 既定の声とクレジット

- 既定の声は AivisSpeech の「ほのか / ノーマル」（style id `808373280`、ACML 1.0。商用も可。クレジットの表記はライセンスでは任意だが、モデルのページで作者が表記を頼んでいる。書くなら `voice.credits` に。手順書 [00-setup.md](../guide/00-setup.md) の「声のライセンスを確かめる」の 4）
- エンジンに既定の声が無いときは、`erkit voice list` が注意を出し、`erkit voice synth` は入っている声の一覧を出して止まる。声を入れるか、一覧から選んで `config/kit.yaml` の `voice.speaker` か `--speaker` で指定する
- 声のライセンスはモデルごとに確かめる（[THIRD_PARTY.md](../../THIRD_PARTY.md)）。クレジットが必要な声は、`config/kit.yaml` の `voice.credits` に名前・文言・style id を書く。台本からの合成のときに、その声なら `erkit deck` に付ける `--credit` を表示する

## 社外秘の台本

台本の区分が `confidential`（未記入も）のときは、エンジンの URL が**この PC（127.0.0.1 / ::1 / localhost）**でなければ、何も送らずに止まる（`voice synth`・`voice kana`・`voice suggest`・`voice review`）。ナレーションの原稿を PC の外へ出さないため。
`google-vids` は原稿が Google に渡るので、社外秘の台本では選べません（`erkit check` で不合格。`--engine` や設定で選んでも、原稿を書き出す前・動画を作る前に止まる）。

## 声の方法の選び方

| | `aivisspeech`（既定） | `google-vids` |
|---|---|---|
| 使うとき | ふだんの声・社外秘の題材 | **関西弁風にしたいとき** |
| 作り方 | この PC の AivisSpeech に、キットがつなぐ | 人が Google Vids で作った音を、キットが取り込む |
| 原稿の行き先 | この PC の中だけ | Google に渡る（貼るのは人） |
| 使える区分 | すべて | `general` だけ（未記入も `confidential` の扱いなので使えない） |
| 声（`speaker`） | style id の数字 | 名前。`Kori`（低め）/ `Romy`（高め）。Google Vids に出るほかの名前も書ける |
| 速さ（`speed`） | 0.5〜2.0、省略は 1.0 | **1.0〜1.25、省略は 1.15**。範囲の外は止める |
| 読み辞書 | 合成のときに当てる | `vids-export` の原稿に当てる |

- 選ぶ所: `--engine` ＞ 台本の `reel.voice.engine` ＞ 設定の `voice.engine` ＞ `aivisspeech`。声と速さは、台本に無ければ、`google-vids` では設定の `voice.google_vids` を使う
- `--engine` で、台本に書いた方法と違う方法（`google-vids` とほかのエンジン）に替えたときは、台本の `speaker` と `speed` は使わない（声の書き方が違うため）
- 声ができた後の段（字幕・場面の時間合わせ・`slot_sec`・音量そろえ・書き出し・検証）は、どの方法でも同じ

## Google Vids の声

Google Vids の声はブラウザの画面で作るもので、キットから呼ぶ口は見つかっていません。画面の自動の操作や、有料の API を使う機能はありません。

```text
erkit voice vids-export <台本> [--sentences 3,7-9] [--dictionary …] [--speaker Romy]
（人が Google Vids で声を作り、MP4 に書き出す）
erkit voice vids-import <台本> <音> [--sentences 7] [--start 秒] [--end 秒] [--cuts cuts.yaml] [--voice-ok 5] [--force]
erkit make <台本>
```

置き場所は `<出力先のルート>/vids/<台本の id>/<声>/`（`--vids-dir` で変えられる）。声ごとに分かれるので、Kori と Romy の両方を作って比べられます。

| ファイル | 中身 |
|---|---|
| `原稿_貼り付け用.txt` | 1 文 1 行の原稿（読み辞書を当てた後）。そのまま貼る |
| `原稿_読み直し.txt` | 変わった文（または `--sentences` の文）だけの原稿。あるときだけ |
| `手順.md`・`script.json` | 手順と文の番号、書き出したときの文の控え |
| `voice.json`・`clips/` | 取り込んだ音。文ごとの WAV と、元のファイルの名前・sha256・秒、音量 |
| `cuts.yaml` | 文ごとの切れ目の秒。聞いて確かめ、`--cuts` で渡す。`--sentences` で取り込んだ分は `cuts_読み直し.yaml` |
| `listen.html` | 文ごとに聞いて確かめるページ。動画に自動の字幕が入っていれば、それも載せる |

### 取り込み（vids-import）

- 文の切れ目は、0.15 秒以上の無音のうち、無音の長さと、文の長さ（字数の目安）への合い方の両方で選ぶ。次の所に印を付ける
  - 切れ目が紛らわしい: 選んだ切れ目の無音が 0.5 秒より短い、選ばなかった無音（読点の間など）のいちばん長いものの 1.3 倍より短い、切れ目の真ん中の値の 0.45 倍より短い、のどれか
  - 文の中の間が長い: 文の中に 0.5 秒以上の無音が残っている（2 回読んだ・言い直した）
  - 長さが文と合わない: 1 字あたりの秒が、真ん中の値の 1.7 倍（か逆数）を外れている
- **文が 1 つ抜けても、読点の間が代わりの切れ目に選ばれて、取り込みは通ることが多い**。そのときも上の印は付く（実際の声 4 つと見本で、8 文のどれを抜いても付くことを確かめた）。切れ目そのものが文の数に足りないときは、取り込みで止まる
- **印が 1 つでも付いたら、その回に取り込んだ文は全部「未確認」になる**（文が 1 つずつずれていると、印の無い文も違う声になるため。`voice.json` の `doubt`）。未確認の文が残る間は、`erkit make` も `erkit voice synth` も、何も作らずに止まる
- 未確認を消す方法は 2 つだけ。打つコマンドは、止まったときに表示する
  - 全部の文を聞いて確かめ、同じ音を `--cuts`（直す所があれば秒を直した `cuts.yaml`）で取り込み直す
  - 未確認の文を**全部含む**音を作り直して取り込む（全部なら `--force`、一部なら `--sentences`）。一部だけを差し替えて、未確認の文が残る取り込みは断る

| 前の状態 | 取り込み方 | 印の無い音 | 印の付く音 |
|---|---|---|---|
| まだ無い | 全部 | 進める | 全部が未確認 |
| まだ無い | `--sentences` | 断る | 断る |
| 確かめ済み | 全部（`--force` なし） | 断る | 断る |
| 確かめ済み | 全部 `--force` | 進める | 全部が未確認 |
| 確かめ済み | `--sentences` | 進める | その番号だけ未確認 |
| 未確認あり | 全部 `--force` | 進める | 全部が未確認 |
| 未確認あり | `--sentences`（未確認の文を全部含む） | 進める | その番号だけ未確認 |
| 未確認あり | `--sentences`（未確認の文が外に残る） | 断る | 断る |
| どれでも | 同じ音を `--cuts` で | 進める | 進める（人が確かめた扱い） |
| 台本を直した・入れ替えた後 | 前と同じ音（`--cuts` ありも） | 変わった文だけ未確認 | 全部が未確認（`--cuts` ありなら、変わった文だけ） |
| どれでも | 別の音に前の `cuts.yaml` | 断る | 断る |

- `cuts.yaml` には、元の音の sha256 を書いておく。手で書いた（sha256 の無い）ファイルは、そのまま受け付ける
- **台本を直した後に、前と同じ音（同じファイル）を取り込み直した**とき、直した文・順番を入れ替えた文に「同じ音なのに、台本の文が変わっている」と印を付ける
  - 音ごとに、どの秒の声をどの文として作ったかを `voice.json` の `recordings` と `cuts.yaml` の `text` に残す。何度取り込み直しても、`--cuts` を付けても、この印は消えない
  - 進むには、その文を作り直して `--sentences` で差し替える。書き方だけを直していて声は合っているときは、聞いて確かめた番号を `--voice-ok 5` のように書く（打つコマンドは、止まったときに表示する）
  - 文を消した後に前の音を取り込み直し、1 つの文に 2 文ぶんの声が入ったときも、同じ印を付ける
  - 見つけられないもの: 台本と合わない音を初めて取り込んだとき、同じ声を別のファイルに書き出し直したとき、まだ確かめていない音の切れ目を、聞かずに `--cuts` で「確かめた」としたとき
- 台本から文を消しただけなら、残りの文の音をそのまま使う
- **見つけられないもの**: 文の順番の入れ替わり、読み違い、長さの近い別の文、Google Vids の側で速さを変えた音（上限の 1.25 倍は、キットが変える分だけを見る）。印が無くても、必ず `listen.html` で全部の文を聞く
- `--start`・`--end`: 1 つのファイルに別の声や試しの読みも入っているとき、使う所だけを指す
- `--sentences 7`: 7 番の文だけを差し替える。音には、その文だけを順に入れておく。ほかの文は前の音のまま
- 原稿を書き出した後に台本の文が変わっていれば、止まって変わった文を示す
- 取り込みはこの PC の中だけで行う（ffmpeg）。どこへも送らない

### 場面ごとの WAV にするとき（erkit make・erkit voice synth）

- 速さは ffmpeg の `atempo` で変える（高さは変わらない）。取り込んだ音は元の速さのまま残すので、`speed` を直したら `erkit make` だけやり直す
- 文ごとの音量のばらつきは、真ん中の文に合わせて ±4 dB まで直す。全体の音量は、今までどおり `mux` の段が -16 LUFS にそろえる
- 同じ場面の文と文の間は、元の音の間を使う（速さをかけた後で 0.2〜0.6 秒に収める）。別に読み直した文との間は 0.35 秒
- `slot_sec` の枠に収まらず、要る速さが 1.25 倍を超えるときは、話速では収まらないことを示して止まる
- 取り込んだ後に台本の文・声が変わっていれば、作る前に止まる。文と声がずれているかもしれない印が残っているときも同じ
- WAV はいつも作り直す。AivisSpeech の WAV とは互いに使い回さない
- `erkit voice kana`・`erkit voice suggest` は使えない（読みを問い合わせる口が無い）。`erkit voice review` は、モーラの列が空になる

## エンジンの口（TTSEngine）

`narration.tts.TTSEngine` が差し替えの口です。差し替える側がするのは「1 分割の文章を WAV にする」ことだけです。

```python
class TTSEngine(Protocol):
    name: str            # 台本の reel.voice.engine・--engine の名前
    url: str
    def check(self) -> EngineInfo: ...                      # 接続と版
    def voices(self) -> list[Voice]: ...                     # 声の一覧
    def synthesize(self, text, voice, *, speed, volume) -> bytes: ...   # 1 分割 → WAV（44.1kHz モノラル）
    def reading(self, text, voice) -> str | None: ...        # 読みのカナ（無ければ None）
```

- 分割（段落・最大文字数）、読み辞書の置換、WAV の連結、`durations.json`、再生成の判定は、口の外の共通部分（`narration/synth.py`）が受け持つ
- 既定の `aivisspeech`（`narration/tts/aivisspeech.py`）: `audio_query` → `synthesis`。システムのプロキシは使わない
- 他のエンジンは、パッケージの entry point（グループ `explainer_reel_kit.tts`）に `名前 = モジュール:ファクトリ` を登録すると `--engine 名前` で選べる。ファクトリは `(url, timeout_sec=...)` を受け取って TTSEngine を返す。VOICEVOX ENGINE は同じ形の HTTP なので、少しの違いを直せば使える見込み

## 分割と durations.json

- 原稿の改行が**段落**の区切り（赤枠 1 つ ＝ 段落 1 つ）。1 つの合成は段落をまたがない
- 段落の中は句点（。！？!?）で文に分け、`--max-chars` 以内に詰めて合成し、無音を挟まずにつなぐ

```json
{
  "format": "explainer-reel/narration-durations", "version": 2, "complete": true,
  "engine": "aivisspeech", "engine_url": "http://127.0.0.1:10101",
  "speaker": 808373280, "speed": 1.0, "volume": 1.0, "pre_pause_sec": 0.3, "post_pause_sec": 0.5, "max_chars": 120,
  "items": [
    {"id": "intro", "wav": "intro.wav", "audio_sec": 2.345, "slide_sec": 3.15, "chunks": 3,
     "sample_rate": 44100, "channels": 1, "text_hash": "…", "synth_hash": "…", "paragraph_starts_sec": [0.0, 1.234],
     "chunk_frames": [40000, 30000, 33415], "chunk_hashes": ["…", "…", "…"], "chunk_sentences": [2, 1, 1],
     "synthesized_paragraphs": [2]}
  ]
}
```

- `slide_sec` = 実長 ＋ `pre_pause_sec` ＋ `post_pause_sec` を 0.01 秒単位で切り上げ（余白は WAV に含めない）
- `paragraph_starts_sec` = 各段落の音声の開始秒（スライドの複数の枠の時刻に使う）
- `chunk_frames` = 合成の分割（chunk）ごとのフレーム数（WAV の中の境目。合計は WAV の全フレーム）。`chunk_hashes` は分割ごとの見分け（送った文章・声・話速・音量）、`chunk_sentences` は分割ごとの文の数。interactive の字幕の時刻はこれと WAV の無音から測る
- `synthesized_paragraphs` = この実行でエンジンに送った段落の番号（1 から）。全部使い回したら `[]`
- `reused_from` = 音声を写した・切り出した前の出力先（あるときだけ）
- `fit` = 固定尺の枠で書き換えたときだけ（下の節）
- `complete: false` は途中で失敗した記録（終わった item は次の実行で使い回す）
- 字幕の別表記（台本の `subtitles`）は合成に使わない。字幕だけ直しても `synth_hash` は変わらず、WAV を使い回す

### 作り直しの決まり

| 状態 | 動き |
|---|---|
| WAV が無い | 作る |
| WAV があり、`synth_hash`（合成に送った分割・声・話速・音量）が同じ | 作り直さない（余白の変更は `slide_sec` だけ直す） |
| WAV があり、内容が変わった・記録が無い | **上書きせずに止める**（終了コード 3）。`--force` で変わった item だけ上書き |
| `--reuse-from` の前の出力に、`synth_hash` が同じ WAV がある | 写す（合成しない） |

作り直す item でも、`chunk_hashes` が同じ分割の音声は、同じ item の前の WAV（上書きの前に読む）か `--reuse-from` の WAV から切り出し、
変わった分割だけをエンジンに送ります。前の記録に `chunk_frames` が無い・WAV の形式が今のエンジンの出力と違うときは、その item 全体を合成します。
`erkit make --reuse-run <前の出力フォルダ>` は、その `work/narration` を `--reuse-from` に渡します。

## 固定尺の枠（slot_sec）

台本の `slot_sec`（kit-1.2.0）がある場面は、`erkit make` のナレーションの段の最後に、`slide_sec` を枠の秒にします（`narration/fit.py`）。

- ナレーション（前の余白 ＋ WAV ＋ 後ろの余白）が短ければ、後ろが無音になるだけ
- 長ければ、**音声を伸び縮みさせずに**無音を詰める: ① WAV の頭と終わりの無音・後ろの余白 → ② 文の間の 0.3 秒以上の無音（同じ割合で、0.2 秒までは残す）。詰めた WAV は `<id>.fit.wav`（合成した `<id>.wav` は変えない）
- それでも収まらなければ、durations.json を変えずに止まる（ナレーションの段の失敗。終了コード 1）。超過の秒数と、話速を上げる（目安の値）・文を短くする・枠を延ばす の選択肢を出す
- 書き換えた item は `wav`・`audio_sec`・`slide_sec`・`paragraph_starts_sec` を詰めた後の値にし、合成したときの値を `fit.source` に残す。`fit` には `slot_sec`・`need_sec`・`removed_sec`・`post_pause_sec`、詰めたときは `cuts`（抜いた区間の秒 `[[始まり, 終わり], …]`、合成した WAV の秒）
- 次の合成は `fit.source` に戻して同じ内容かを判定する（枠だけ変えても合成し直さない）

## 読みの確かめの表（erkit voice review）

```text
erkit voice review <台本> --run <出力フォルダ> [--dictionary …] [--no-engine] [--no-transcribe] [--whisper-model small] [--out フォルダ]
```

`erkit make` の出力フォルダ（その `work/narration`）か `erkit voice synth` の出力先の WAV を読み、出力フォルダの `checks/` に書きます。

| ファイル | 中身 |
|---|---|
| `review.tsv` | 文ごとに 場面・文・段落・開始秒・終了秒・原稿・字幕（別表記があるとき）・合成入力（辞書の後）・モーラ（エンジンの読み）・書き起こし・印・辞書・確認語・ずれ。UTF-8（BOM 付き、Excel で開ける） |
| `listen.html` | 印の付いた文だけを並べた試聴ページ。▶ でその文の区間だけを再生する。外の URL は読まない |
| `transcript.json` | 書き起こしをしたときだけ。語ごとの時刻 |

- 印: `ずれ`（書き起こしが原稿と違う。記号・空白・全角半角を除いて比べる）/ `辞書`（辞書で読みを直した語がある）/ `確認語`（辞書の `check_terms` がある）
- 書き起こしは任意。`faster-whisper` が入っているときだけ行い（この PC の中で動かす。音声も原稿も外へ送らない）、無ければ注意を出して列を空にする。書き起こしは確かめる所を絞るためだけのもので、読みの正否はエンジンの読みと試聴で決める
- 文の時刻は interactive の字幕と同じ決まり（合成の分割の境目と WAV の無音）
- `--no-engine` でエンジンに読みを問い合わせない（モーラの列が空）。社外秘の台本でエンジンを使うときは、この PC のエンジンだけ

## 読み辞書

- 既定では使わない。分野に合う辞書を `config/kit.yaml` の `voice.dictionaries` か `--dictionary` で選ぶ
- 名前は `dictionaries/<名前>.yaml`（今のフォルダ ＞ キットのフォルダ）。パスでも書ける。複数なら後のものが勝つ
- 例として建築用語の辞書 [dictionaries/architecture.yaml](../../dictionaries/architecture.yaml) がある
- `entries`（表記 → 読み）は最長一致で 1 回だけ置換する。`check_terms` は置換せず、`erkit voice kana` で読みを一覧に出すだけの語
- `erkit voice kana` は、辞書の語と確認語を、原文のままと辞書を当てた後でエンジンに解析させ、読みを並べる（合成はしない）。抑揚・間の取り方は WAV を聞いて確かめる
- 続けて「辞書に無い漢字の語（読みを確かめる候補）」の表を出す: ナレーションの中で漢字が 2 字以上続く所と、1 字の漢字とカタカナが続く所（漢字が前・後・カタカナに挟まれる。カタカナの続きは途中で切らず、隣り合う 1 字の漢字とつなげて 1 語にする。漢字が 2 字以上続く所で語が切れる。「ヶ」は漢字の側、「ヵ」はどちらにも数えない。0.5.1 から）のうち、`entries` にも `check_terms` にも無いもの（出てくる順、エンジンの読みと出現の数・場所）。語の区切りは文字の種類だけで決める（形態素解析のライブラリは使わない）ので、送り仮名の付く語は漢字の部分だけになり、カタカナの付かない 1 字の漢字は出ない。辞書の語が出てくる所は先に除く（`延べ面積` が check_terms にあれば `面積` は出ない。`日影` が entries にあれば `日影図` は出ず、残りの 2 字以上の部分だけが出る）

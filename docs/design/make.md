# 通し生成（erkit make）と環境の確認（erkit doctor）

## erkit doctor

動画を作るのに要るものがそろっているかを確かめ、無いものの入れ方を表示します。**キットが自動で入れることはありません。**

```text
erkit doctor [--config 設定] [--engine-url URL] [--channel msedge] [--skip-browser] [--json]
```

| 確かめるもの | 足りないとき（表示する入れ方） |
|---|---|
| Python 3.10 以上 | `winget install Python.Python.3.12` |
| Python のライブラリ（jsonschema・PyYAML・python-pptx・lxml・Pillow・playwright） | `python -m pip install -e ".[dev]"` |
| ブラウザ（撮影・説明図。実際に起動して閉じる） | `python -m playwright install chromium`、または `--channel msedge` |
| ffmpeg / ffprobe | `winget install Gyan.FFmpeg`（入れたらターミナルを開き直す） |
| PowerPoint（書き出し。COM の登録） | デスクトップ版が要る（slides だけ）。Windows 以外では「対象外」 |
| コード描画（interactive。Pillow・同梱の書体 Noto Sans JP） | `python -m pip install -e ".[dev]"` をやり直す。ffmpeg が無ければ注意。PowerPoint が使えないときは、最後に「interactive なら MP4 まで作れます」と表示する（`--json` では `routes`） |
| 音声合成エンジン（AivisSpeech） | AivisSpeech を入れて起動（`http://127.0.0.1:10101`） |
| 既定の声（ほのか / ノーマル、または設定の `voice.speaker`） | AivisSpeech の画面で声を入れるか、`voice.speaker` を変える |
| 出力先（書き込めるか・空き容量） | `output_root` / `ERKIT_OUTPUT_ROOT` を変える |

終了コード: 0 そろっている / 1 足りないものがある / 2 設定の誤り。

## erkit make

```text
erkit make <台本> [--serve 撮影するページのフォルダ] [--label 一言] [--dry-run] [--from 段] [--offline]
           [--allow-placeholders] [--no-capture] [--assets-root 画像のフォルダ] [--out-dir 出力フォルダ]
           [--render-mode slides|interactive] [--reuse-run 前の出力フォルダ] [--silent] [--force]
           [--engine aivisspeech|google-vids] [--speaker 声] [--vids-dir 取り込んだ音のフォルダ]
```

- `--render-mode`: 映像の作り方。`--render-mode` ＞ 台本の `reel.render_mode` ＞ `slides`（[interactive.md](interactive.md)）
- `--reuse-run`: 前の出力フォルダの `work/narration` の WAV を使い回し、変わった段落だけ合成する（前の出力フォルダは読むだけ。[narration.md](narration.md) の「作り直しの決まり」）
- `--silent`: 音なしで作る（下の「音なし」）
- `--engine`: 声の方法。`google-vids` は、先に `erkit voice vids-import` で音を取り込んでおく（無いとき、文と声がずれているかもしれない印が残っているときは、何も作らずに次にすることを示して止まる。[narration.md](narration.md) の「Google Vids の声」）。`--engine-url`・`--dictionary` とは一緒に使えない。`--reuse-run` を付けても、声は取り込んだ音から作り直す

例: `erkit make examples/hello-kit.storyboard.md --serve examples/hello-page`

### 段

| 段 | すること | 省略するとき |
|---|---|---|
| `capture` | Web 画面を操作定義（`<reel id>.actions.yaml`）に従って撮る → `<撮影素材のルート>/web/<reel id>/` | Web のシーンが無い・`--no-capture`・`--assets-root` |
| `diagram` | 説明図の HTML を描く → `work/diagram/` | HTML の説明図のシーンが無い |
| `assets` | 画像を探して `work/assets/` にまとめる。画像の無いシーン・位置の決まらない注釈があれば止める（`--allow-placeholders` で灰色の枠・既定の位置で続ける） | — |
| `voice` | ナレーションの WAV と `durations.json` → `work/narration/`。台本に `slot_sec` があれば、その場面を固定尺の枠に収める（収まらなければ失敗） | — |
| `deck` | スライド（`<output_name>.pptx`）と確認用の一覧画像（`work/check/overlay.png`）。声のクレジットは設定の `voice.credits` から自動で入る | — |
| `export` | slides: PowerPoint で無音の MP4 → `work/<output_name>.silent.mp4`。interactive: コード描画で無音の MP4・中間データ・`<output_name>.srt`（PowerPoint を使わない） | slides で Windows 以外（.pptx まで作り、手順を表示する） |
| `clips` | 動画クリップ（台本と同じフォルダの `clips/<reel id>.yaml`）を、書き出した無音 MP4 の、そのシーンの区間の画像の枠の中だけに重ねる → `work/<output_name>.clips.mp4`・`work/clips.json`（[clips.md](clips.md)） | 定義が無い・slides で Windows 以外 |
| `mux` | ナレーションを重ねて `<output_name>.mp4`（`clips` ができていれば、動画を重ねた映像に）。ナレーションのトラックを -16 LUFS・true peak -1.5 dBTP 以下にそろえる（下の節）。slides は Morph の変形で動画が少し長くなるずれも補正する | slides で Windows 以外 |
| `verify` | interactive だけ。出来上がった MP4 を検証し `checks/検証結果.md` に残す（要確認でも止めない） | — |

### 音なし（--silent・台本の silent: true）

音声合成エンジンを使わずに MP4 まで作ります。AivisSpeech の無い環境でも作れます。ナレーションの文は、字幕と場面の長さにだけ使います。

- 音なしになるのは、`--silent` か、台本の `silent: true` があるときだけ。**声ありの指定でエンジンにつながらないときは、今までどおり止まる**（自動で音なしには切り替えない）
- 文の長さ: 1 字 0.155 秒（`erkit check` の尺の見込みと同じ。1 分割は短くても 0.8 秒）＋場面の前後の余白 0.8 秒。もっと長く見せたい場面は `slot_sec` で秒を決める（枠いっぱいに文の時間を伸び縮みさせる。1 字 0.1 秒より速くなる枠は止める）
- `--engine`・`--engine-url`・`--speaker`・`--dictionary`・`--reuse-run` とは一緒に指定できない。`--engine silent` や設定の `voice.engine: silent` も使えない（気づかずに全部の動画が無音になるのを防ぐ）
- 声ありと音なしの WAV は、互いに使い回さない。`--from` で続きから作るときは、前回と同じ（声あり／音なし）でなければ止める
- MP4 には無音の音声トラックが入る。`run.json` は `silent.value: true`、`engine`・`speaker`・`credit` は `null`。スライドに声のクレジットは出ない
- 台本に `voice` があっても `--silent` は使える（声を入れる前の試し描き）。始めと終わりの表示に「音声: なし」と出る

声ありで作ったのにナレーションのトラックが無音だったときは、`run.json` の `warnings` と画面に注意を出します。

### 出力

```text
<出力先のルート>/<YYYYMMDD>_<reel id>[_<一言>]/     同じ名前があれば -2, -3 …
  <output_name>.mp4 / <output_name>.pptx / run.json
  work/  diagram/  assets/  narration-input.json  narration/  <output_name>.silent.mp4  check/overlay.png
         <output_name>.clips.mp4  clips.json                     動画クリップがあるときだけ
<撮影素材のルート>/web/<reel id>/                    Web の撮影（日付なし。撮り直すと上書き）
```

- 出力先のルート: `--output-root` ＞ `ERKIT_OUTPUT_ROOT` ＞ 設定の `output_root` ＞ ユーザーのフォルダの `ExplainerReelKit/output`
- 撮影素材のルート: `--captures-root` ＞ `ERKIT_CAPTURES_ROOT` ＞ 設定の `captures_root` ＞ ユーザーのフォルダの `ExplainerReelKit/captures`

### 撮影素材のロック（0.5.2 から）

撮影素材のフォルダ（`<撮影素材のルート>/web/<reel id>/`）は台本 id ごとに 1 つなので、同じ台本を同時に作ると素材を取り合います。`erkit make` と `erkit capture` は、使う間そのフォルダにロック `.erkit-captures.lock`（JSON: `pid`・`started_at`・`host`・`command`）を置きます。

- 置く時: `erkit make` は、前提の確かめの後・出力フォルダを作る前（段 `capture` か `assets` を行うときだけ。`--dry-run` では置かない）。`erkit capture` は撮影の前
- 外す時: `erkit make` は段 `assets`（撮影素材を出力の `work/assets/` へ写す）の後。失敗・中断（Ctrl+C）でも `finally` で外す。`erkit capture` は撮影の後（失敗・中断でも）
- ほかの erkit のロックがある: **何も作らずに止める**（終了コード 2）。表示「同じ台本の撮影素材を、別の erkit が使っています（<フォルダ>。プロセス N、時刻 から）。終わってから作り直すか、--captures-root で別のフォルダを指定してください」。前の実行の撮影素材・出力フォルダは変えない
- 持ち主のプロセスがもう無い（同じ PC で pid が動いていない）: 警告を出して引き継ぐ（画面と `run.json` の `warnings`）。Windows では `OpenProcess`／`GetExitCodeProcess` で確かめる（`os.kill(pid, 0)` は Windows ではプロセスを止めるため使わない）
- 別の PC のロック（`host` が違う）: 生きているか確かめられないので、止める（人が確かめてから消す）
- 外すのは自分のロック（`pid` と `started_at` が同じ）だけ。消せない（Windows で別のプロセスが読んでいる: `PermissionError`）ときは少し待ってやり直し、だめなら警告を出して進む（次の実行が引き継ぐ）
- 手続きを 1 つずつ: ロックを置く・引き継ぐ手続き（読む → 確かめる → 消す → 置く）と外す手続きは、同じフォルダの `.erkit-captures.lock.guard` に OS のロック（Windows は `msvcrt.locking`、ほかは `fcntl.flock`）をかけている間だけ行う。持ち主のいないロックを同時に何人が引き継ごうとしても、持つのは 1 つだけ（ほかは止まる）。OS のロックはプロセスが落ちれば外れるので残らない。引き継ぎでロックを消せないときも止める（終了コード 2）
- 番号の使い回し: ロックには置いた時刻（`started_epoch`）も書く。番号のプロセスが動いていても、そのプロセスの始まった時刻（Windows は `GetProcessTimes`、Linux は `/proc`）がそれより後なら、持ち主のいないロックとみなす。始まった時刻が分からなければ、動いているものとして止める
- 別の PC のロックで止まったときは、ロックのファイルの場所と「その PC の erkit が動いていなければ消す」を表示する
- `--no-capture`（撮影素材の再利用）は今までどおり。段 `assets` で素材を読む間はロックを置くので、別の erkit が撮影中なら止まる

interactive の出力（`<output_name>.srt`・`checks/`・`work/render-timeline.json` など）は [interactive.md](interactive.md) の「出力」。

### 出来上がりの MP4 の名前（mux）

`<output_name>.part.mp4` に書き、できてから `<output_name>.mp4` に替える。途中で止めても失敗しても、作りかけは残さず、前に完成した MP4 は変えない。前の MP4 を再生したままで替えられないときは、閉じるように伝えて失敗にする。

### 音量そろえ（mux。slides・interactive の両方）

- 連結したナレーションのトラック全体を測り、1 回目の測定値から決めた量で一律に上げ下げし、オーバーサンプリングした true peak リミッター（-2.0 dBTP。AAC にしたときの上がり分の余裕）で抑えて、-16 LUFS・true peak -1.5 dBTP 以下にそろえる。リミッターで小さくなった分は測り直して足す（3 回まで）
- 段落ごとの WAV と `durations.json` は変えない。無音だけのトラックはそろえずに通す
- 結果は `run.json` の `stages.mux.loudness`。目安（-16 ± 1 LUFS）から外れたとき・リミッターで大きく抑えたときは `warnings` に注意（止めない）

### 実行の前に確かめること

1. **社外秘の台本（区分が未記入も）と `--offline`**: この PC の外へ出る設定が無いか。音声合成エンジンの URL、撮影の URL（`--url-map`・`--serve` で置き換えた後）がこの PC（`127.0.0.1`・`localhost`・`::1`・`file://`）か。LLM は使わない。1 つでも外なら**何も作らずに止める**（終了コード 1）。`--dry-run` でも確かめる
2. **前提**: 残りの段に要るもの（ブラウザ・操作定義・音声合成エンジンと声・PowerPoint・ffmpeg。interactive は PowerPoint の代わりにコード描画の Pillow・書体）を一度に確かめ、足りなければ**何も作らずに**全部を表示して止める
3. **場面の指定（interactive）**: `scenes.yaml` を台本の原稿から仮に置いた時刻で組み立てて試し描きする。誤りは**何も作らずに**終了コード 2（`--dry-run` でも行う）

### 記録（run.json）

`format: explainer-reel-kit/run@1`。区分（`confidentiality`）、映像の作り方（`render_mode`: `mode`・`source`）、`--offline`、ネットワークの確かめの結果（`network_checks`）、声とクレジット、前提の確かめ（`prereq`）、段ごとの結果（`stages.<段>.status` = ok / skipped / needs_review / failed / interrupted と中身）、作ったファイル、注意（`warnings`）、失敗・中断したときの再開のコマンド（`resume`）。

全体の `status`: `running`（実行中）/ `done` / `needs_export`（.pptx まで作った）/ `failed` / `interrupted`（Ctrl+C で止めた）。`running` のまま `erkit` が動いていなければ、強制終了などで記録を書けずに終わったもの。

### 再開（--from）

- 段が失敗すると、`run.json` の `resume` と画面に「直したら、そこから」のコマンドが出る（`erkit make <台本> --from <段> --out-dir <出力フォルダ>`）
- **Ctrl+C で止めたとき**も同じ（0.6.0 から）: `run.json` の `status` とその段が `interrupted` になり、`resume` と画面に「続きから作る」のコマンドが出る（終了コード 130。どの段でも同じ）。ブラウザや ffmpeg にも Ctrl+C が届いて先に終わり、片付けで別の例外が起きても、失敗ではなく中断として記録する
  - `voice`: 止める前に合成の終わったナレーション（`durations.json` に記録のあるもの）は、続きでそのまま使う。WAV とその記録は、途中で止めても必ずそろえて書く
  - `capture`: 続きでは、はじめから撮り直す
- `--out-dir` を省略すると、出力先のルートで、この台本（reel id）の最後の実行を探す
- `--from <段>` は、それより前の段が前回 ok か省略で終わっているときだけ使える。`--from verify` は interactive だけ
- 再開のコマンドには、作り始めた時の引数をすべて書く（`--speaker`・`--captures-root`・`--engine-url`・`--url-map`・`--config`・`--dictionary`・`--render-mode`・`--force` など）。出力フォルダが決まると要らない `--label`・`--output-root` だけ省く。引数は `MakeOptions` の項目の定義（`_flag`）から作るので、引数を足すときはそこに名前を書く（書き忘れると `tests/test_resume_command.py` が失敗する）
  - 0.6.0 から。0.5.2 までの版が出したコマンドには `--speaker`・`--captures-root`・`--url-map` などが入っていないので、続けるときに自分で足す
  - 空白・日本語・記号を含む値は囲む。Windows では PowerShell、ほかの OS では sh に、そのまま貼れる形
  - 書いた引数の値（フォルダ・URL）は、画面と `run.json` にそのまま残る。URL にパスワードやトークンを入れない。環境変数（`ERKIT_CAPTURES_ROOT` など）で変えた設定は入らないので、同じウィンドウで続ける
- 作り方: `--from` で `--render-mode` を付けなければ、前回の `run.json` の `render_mode` を使う（0.5.1 から。前は台本の指定に戻っていた）。`--render-mode` が前回と違えば、出力フォルダを書き換えずに止める（終了コード 2。新しい出力フォルダで作り直す）
- やり直した段が終わると、その段の前回の警告を `run.json` の `warnings` から外す（ほかの段の警告は残す。段ごとに `stages.<段>.warnings_added` に足した警告を記録する。まだ外していない前回の警告は、その段が成功するまで `run.json` の `pending_warnings` に持ち続けるので、やり直しが途中の段で失敗しても、次の `--from` で外せる。0.5.1 より前の記録は、verify の「検証が要確認です（」の警告だけを見分ける）
- `--out-dir`・`--from` の出力フォルダは、相対パスでも絶対パスにしてから使う（0.5.1 から。前は interactive の中間データの静止画のパスが相対のままになり、静止画を見つけられなかった）
- Windows 以外で .pptx まで作ったものは、Windows で `--from export` から MP4 にできる

終了コード: 0 できた（slides で Windows 以外のとき .pptx まで作っても 0。interactive の検証が要確認でも 0） / 1 前提が足りない・社外秘の確かめで止めた・段が失敗した / 2 引数・台本・scenes.yaml の誤り / 130 人が Ctrl+C で止めた。

## 書き出し（Export-PptxToVideo.ps1）

パッケージのデータとして入っている PowerShell のスクリプト（ASCII だけ・BOM なし。Windows PowerShell 5.1 でも読める）。
PowerPoint の COM（`Presentation.CreateVideo`）で、スライドの自動切替の秒数とアニメーションの時刻どおりに無音の MP4 を書く。
`erkit make` が呼ぶほか、手でも呼べる（Windows 以外で `erkit make` が表示するコマンド）。

| 終了コード | 意味 |
|---|---|
| 0 | できた |
| 2 | 引数・入力の誤り（Windows 以外を含む） |
| 3 | 出力ファイルが既にある（`-Force` で上書き） |
| 4 | PowerPoint を起動できない・開けない |
| 5 | PowerPoint が書き出しに失敗した |
| 6 | 時間切れ |

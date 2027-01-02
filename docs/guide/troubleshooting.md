# よくある失敗

まず `erkit doctor` を実行して、`NG` の行と `→` の入れ方を見てください。

## PowerShell

### スクリプトを実行できない（実行ポリシー）

`.\.venv\Scripts\Activate.ps1` や `.\erkit.ps1` で「このシステムではスクリプトの実行が無効になっている」と出るとき。
このウィンドウだけ許します（管理者の権限は要りません。ウィンドウを閉じると元に戻ります）。

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

導入スクリプトは `powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1` で実行します。

### `<` や `>` を含むコマンドがエラーになる

手順書の `<日付>` や `<名前>` は「ここに実際の値を入れる」という意味の書き方です。PowerShell では `<` と `>` が記号（リダイレクト）として扱われるので、**そのまま打たず、実際の値に置き換えます**。
出力フォルダのように名前が分からないものは、コマンドで求めます。

```powershell
$d = Get-ChildItem "$env:USERPROFILE\ExplainerReelKit\output" -Directory -Filter "*_u-value*" | Sort-Object LastWriteTime | Select-Object -Last 1
Invoke-Item $d.FullName
```

### 失敗したのに次のコマンドが動いてしまう

前のコマンドが成功したときだけ次を実行するには、終了コードで区切ります。

```powershell
erkit check samples\u-value\u-value.storyboard.md
if ($LASTEXITCODE -eq 0) { erkit make samples\u-value\u-value.storyboard.md --serve samples\u-value\app }
```

### `erkit` が見つからない

仮想環境を有効にしていません。キットのフォルダで `.\.venv\Scripts\Activate.ps1` を実行するか、`.\erkit.ps1 doctor` のように `.\erkit.ps1` から呼びます。`.venv` が無ければ `install.ps1` をもう一度実行します。

### `erkit` が「Access is denied」で動かない

`erkit doctor` などを打つと「Access is denied」（アクセスが拒否されました）と出て、`erkit` が起動しない PC があります。原因は PC によって違います。
`erkit` は `.venv\Scripts\erkit.exe` という小さな起動用のファイルです。これを使わずに、**仮想環境の Python から同じものを呼べます**。引数も終了コードも `erkit` と同じです。

| 呼び方 | 使うとき |
|---|---|
| `.\erkit.ps1 doctor` | 仮想環境を有効にしていなくてよい。中で `.venv\Scripts\python.exe -m explainer_reel_kit` を呼ぶ |
| `python -m explainer_reel_kit doctor` | 仮想環境を有効にした後（`.\.venv\Scripts\Activate.ps1`） |

```powershell
cd $env:USERPROFILE\explainer-reel-kit
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
python -m explainer_reel_kit doctor
python -m explainer_reel_kit check samples\u-value\u-value.storyboard.md
```

- 手順書の `erkit` で始まるコマンドは、先頭の `erkit` を `python -m explainer_reel_kit` か `.\erkit.ps1` に置き換えれば、そのまま使えます（例 `erkit make samples\u-value\u-value.storyboard.md --dry-run` → `python -m explainer_reel_kit make samples\u-value\u-value.storyboard.md --dry-run`）
- `install.ps1` の最後の確認（`erkit doctor`）と `.\erkit.ps1` は、はじめからこの呼び方です
- `install.ps1` は最後に `erkit.exe` を起動できるかも試し、起動できない PC では「This PC cannot start erkit.exe」と名指しで知らせます（導入は止めません）。そのときは、手順書の `erkit` を `.\erkit.ps1` に置き換えます。導入した後で確かめ直すなら `powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -CheckOnly`
- セキュリティソフトのリアルタイム保護が、`.venv\Scripts` の起動用の exe（`erkit.exe`・`pip.exe` など）を止める例があります。保護は切らず、PC の管理のルールに従ってください。上の呼び方なら、その exe を使わずに進められます
- Python 自体も起動できないときは、`.\erkit.ps1` は終了コード 1 で止まり、成功として終わりません。その PC で Python を使ってよいかは、PC の管理のルールに従ってください。保護を切ったり、警告を無条件に許可したりしないでください

## ffmpeg

`ffmpeg / ffprobe` が `NG` のとき:

1. `winget install Gyan.FFmpeg` で入れる
2. **PowerShell を開き直す**（PATH は開いた時点のものが使われます）
3. `ffmpeg -version` が表示されるか確かめ、もう一度 `erkit doctor`

## 音声合成エンジン（AivisSpeech）

| 表示 | すること |
|---|---|
| `ENGINE_CONNECTION_FAILED`（接続できない） | AivisSpeech を起動する。起動直後は準備に少し時間がかかるので、数十秒待ってから `erkit voice list` |
| 既定の声が無い | [00-setup.md の「先に人がすること」](00-setup.md#先に人がすること)の 2 で入れる（ボタンで入らないときは、モデル管理の画面から URL を指定）。別の声を使うなら `erkit voice list` で選んだ style id を `config\kit.yaml` の `voice.speaker` に書く |
| 上書きを止めた（終了コード 3） | ナレーションを書き換えた後。`--force` を付けて作り直す |
| 社外秘の台本でエンジンの URL がこの PC の外 | エンジンをこの PC で動かす（`http://127.0.0.1:10101`）。区分を下げて回避しない |

## ブラウザ（撮影・説明図）

| 症状 | すること |
|---|---|
| Chromium を起動できない・入れられない（社内のネットワークなど） | Windows 標準の Edge を使う: コマンドに `--channel msedge` を付ける（`erkit doctor --channel msedge` で確かめる） |
| 説明図のシーンが失敗し「外の URL」と出る | HTML から Web フォント・CDN・外の画像を外す（ネットワークを止めて描くため） |
| mark が見つからない・小さすぎる | 名前の書き間違い、非表示の要素、8px 未満。指す要素をカード全体などにする |
| 撮影でセレクタが 1 つに決まらない | ページに `data-testid` を付ける、または記録モード（`erkit record`）で作り直す |
| 社外秘の台本で撮影が止まる | 撮る URL がこの PC の外。`--serve` かこの PC で起動したアプリを撮る |

### 撮影素材のフォルダを、別の erkit が使っています

`erkit make`・`erkit capture` が「同じ台本の撮影素材を、別の erkit が使っています」と出して止まった（終了コード 2）。同じ台本の撮影素材のフォルダを、別のウィンドウの erkit が使っています。何も作らずに止めたので、前の素材・出力は変わっていません。

- 別のウィンドウの erkit が終わるのを待って、作り直します
- 並べて作るなら、2 つ目に `--captures-root <別のフォルダ>` を付けます（撮影は撮り直しになります）
- 表示のプロセスがもう無い（PC を再起動した・ウィンドウを閉じた）なら、次の実行が「持ち主のいないロック」として引き継ぎます（警告が出るだけで進みます）
- 表示のプロセスの番号が、タスクマネージャー（詳細の「PID」）で **erkit（python）でない**プログラムなら、終わった erkit の番号が使い回されています。撮影素材のフォルダの `.erkit-captures.lock` を消してから作り直します（ふつうは、ロックの後に始まったプロセスかを見て自動で引き継ぎますが、確かめられないときに止まることがあります）
- 別の PC が同じフォルダ（共有のフォルダなど）を使っているときは、自動では引き継ぎません。表示に出る PC の名前とロックのファイルの場所を見て、その PC の erkit が動いていないのを確かめてから、`.erkit-captures.lock` を消します
- 撮影素材のフォルダの `.erkit-captures.lock.guard`（空のファイル）は、ロックの手続きの順番を決めるためのものです。残っていてかまいません

## 途中で止める（Ctrl+C）

`erkit make`・`erkit capture` は、動いているウィンドウで Ctrl+C を押すと止まります（終了コード 130）。失敗ではないので、直すものはありません。

- `erkit make` は、止めた段と「続きから作る」のコマンドを表示します。同じウィンドウ（同じフォルダ）にそのまま貼ると、止めた段から続けられます。合成の終わったナレーションはそのまま使い、撮影ははじめから撮り直します
- 「続きから作る」のコマンドには、はじめに付けた引数（声・撮影素材の場所・設定ファイルなど）がすべて入っています。手で打ち直して引数を省くと、続きだけ既定の声や別の画像になるので、表示されたものを使ってください
- 動画（`<output_name>.mp4`）は、できてからその名前になります。途中で止めても、前に完成した動画はそのまま残り、作りかけの動画が完成品の名前で残ることはありません
- `erkit capture` は、撮れたシーンと、残りだけ撮るときの `--only` を表示します
- 押してもすぐに止まらないことがあります（音声合成エンジンの返事を待っている間など）。1 文の合成が終わるまで待ちます
- 撮影素材のフォルダのロックは外れるので、消すものはありません

## PowerPoint（書き出し）

- PowerPoint のデスクトップ版が要ります（Web 版・ストア版の一部では COM が使えません）。`erkit doctor` の PowerPoint の行で確かめます
- 書き出しの間は PowerPoint を触らないでください。開いたままのダイアログ（ライセンスの確認など）があると止まります。一度 PowerPoint を手で起動して閉じてから、もう一度試します
- 時間切れで止まったら、`--from export` で続きから作り直します

### PowerPoint が無い・入れられない

`--render-mode interactive` で、PowerPoint を使わずに MP4 まで作れます（[07-export.md](07-export.md)）。`erkit doctor` の「コード描画」の行で確かめます。

## コード描画（interactive）

| 症状 | すること |
|---|---|
| 「scenes.yaml の誤り（合成の前に止めました）」（終了コード 2） | 表示の `scenes.s02.parts[1]` などの場所を直す。語句がナレーションに無い・2 つの文にある（`sentence` で文を決める）・文字が枠に入らない（文を短く・`box` を広く）が多い。`--dry-run` で確かめ直せる |
| 場面の指定が効かない（すべて既定の場面になる） | 置き場が台本のフォルダの `scenes\<reel id>\scenes.yaml` か。サンプルを写したときは `scenes\u-value` のフォルダ名を新しい id に変える |
| 絵の動き・字幕が、声より早い・遅い | `checks\検証結果.md` の「声と文の時刻」を見る。この行が無い動画は、[07-export.md](07-export.md) の「前に作った動画の、声と絵のずれを調べる」の手順で調べ、`--from export` で描き直す |
| 「検証が要確認です」 | MP4 はできている。`checks\検証結果.md` の要確認の行を見て、場面の指定・字幕を直し、`--from export` で描き直す |
| 「コード描画」の行が `NG`（Pillow・書体） | キットのフォルダで `python -m pip install -e ".[dev]"` をやり直す |
| 音量の注意（目安から外れた・リミッターで大きく抑えた） | 止まらない。声の `volume` や原稿の強い語を見直す。結果は `run.json` の `stages.mux.loudness` |

## 出力先を変える

既定の出力先はユーザーのフォルダの `ExplainerReelKit\output`、撮影素材は `ExplainerReelKit\captures` です。容量の大きいドライブに移すときは、環境変数か設定で変えます。

```powershell
$env:ERKIT_OUTPUT_ROOT = "$env:USERPROFILE\Videos\ExplainerReelKit\output"
$env:ERKIT_CAPTURES_ROOT = "$env:USERPROFILE\Videos\ExplainerReelKit\captures"
erkit doctor
```

- `$env:…` はこのウィンドウの間だけ有効です。ずっと使うなら `config\kit.yaml` の `output_root`・`captures_root` に書きます
- 優先の順: コマンドの引数（`--output-root`・`--captures-root`）＞ 環境変数 ＞ `config\kit.yaml` ＞ 既定

## それでも分からないとき

`erkit doctor --json` の結果と、失敗したコマンドの表示、`run.json` を AI に貼って原因を聞きます（社外秘の台本なら、この PC の中で動く AI に）。

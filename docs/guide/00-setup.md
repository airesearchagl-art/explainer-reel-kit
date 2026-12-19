# 0. 準備（導入と環境の確認）

## 要るもの

| もの | 用途 | 入れ方 |
|---|---|---|
| Windows 10 / 11 | — | — |
| PowerPoint（デスクトップ版） | スライドを MP4 に書き出す（無くてもよい。下の「PowerPoint が無い PC」） | 利用者のライセンスで |
| Python 3.10 以上 | キットの本体 | `winget install Python.Python.3.12` か python.org |
| Git（任意） | キットを取ってくる | `winget install Git.Git`（ZIP でダウンロードしてもよい） |
| ffmpeg | ナレーションを動画に重ねる | `winget install Gyan.FFmpeg`（入れたら PowerShell を開き直す） |
| AivisSpeech | ナレーションの声 | 配布元のページから入れて起動する |

キットの導入スクリプトは、Python のライブラリとブラウザ（撮影・説明図用）だけを入れます。**ffmpeg・AivisSpeech・PowerPoint は自動では入れません**（入れるかどうかは利用者が決めます）。管理者の権限は要りません。

## 先に人がすること

ナレーションの声は、人が入れる AivisSpeech と声のモデルで作ります。AI やキットのスクリプトは入れません。次の 3 つを、この節だけを見て進められるように書いています。

### 1. AivisSpeech を入れる

- 配布元は Aivis Project の公式サイト https://aivis-project.com/ です。Windows はインストーラー版をそこから入手します（リンク先は GitHub の `Aivis-Project/AivisSpeech` の Releases）
- 入れたら起動しておきます。起動の直後は、音声合成エンジンの準備に少し時間がかかります

**セキュリティの警告が出たとき**: 入れるときや起動するときに、Windows の警告（「Windows によって PC が保護されました」など）が出ることがあります。配布元のページは、Windows 版にまだコード署名が無いためにこの警告が出ると説明しています。続ける前に、次を確かめます。

- ファイルを、上の公式サイトのリンク（または GitHub の `Aivis-Project/AivisSpeech` の Releases）から入手したか
- ファイル名と版が、配布元のページに書かれたものと同じか
- その PC にソフトを入れてよいか（PC の管理のルール）

確かめられないとき、ルールで入れられないときは、ここで止めます。警告を無条件に許可したり、PC の保護を切ったりしないでください。

### 2. 既定の声（ほのか）を入れる

キットの既定の声は「ほのか / ノーマル」です。配布元は、Aivis Project の声のモデルの共有サイト AivisHub（https://hub.aivis-project.com 。公式サイトからつながっています）です。

1. AivisSpeech を起動しておく
2. Chrome か Edge で AivisHub を開き、「ほのか」で探して、題名が **「ほのか(~現実20代女子AIボイチェン~リアボVC公式モデル)」** のモデルのページを開く。ページの「ライセンス」が **ACML 1.0**、「モデル制作者」が **ぽいロード(リアボVC公式)** であることを確かめる（違えば別のモデルなので入れない）
3. そのページの「AIVMX（AivisSpeech 向け）」の欄の「起動中の AivisSpeech にインストール」で入れる。そのあと AivisSpeech のメニュー「音声合成モデル」→「AivisHub で追加した音声合成モデルを反映」
4. **3 のボタンで入らないとき**: 2 で開いたページのアドレス（`https://hub.aivis-project.com/aivm-models/` で始まる）をコピーする。AivisSpeech の「音声合成モデルの管理」の画面を開き、右上の「インストール / 更新」→「URL からインストール」の欄に貼って「インストール / 更新」
5. ライセンスは ACML 1.0 です。モデルのページで、作者がクレジットの表記を頼んでいます（下の「声のライセンスを確かめる」の 4）

### 3. 「既定の声」が OK か確かめる

キットを入れた後（下の「人が打つコマンド」）に、AivisSpeech を起動したまま確かめます。

```powershell
cd $env:USERPROFILE\explainer-reel-kit
.\erkit.ps1 doctor
```

- 「既定の声」の行が `OK`（`808373280` とほのかの名前）なら、声の準備はできています
- 「既定の声」が `NG` のときは、入っている声の一覧が一緒に出ます。2 に戻って入れ直すか、一覧の別の声を使います（下の「声のライセンスを確かめる」の 3）
- AivisSpeech（エンジンへの接続）の行が `NG` のときは、AivisSpeech を起動して数十秒待ってから、もう一度 `.\erkit.ps1 doctor`
- `erkit` が「Access is denied」で動かない PC でも、`.\erkit.ps1` は動きます（[troubleshooting.md](troubleshooting.md)）

## 人が打つコマンド

```powershell
cd $env:USERPROFILE
git clone https://github.com/airesearchagl-art/explainer-reel-kit.git
cd explainer-reel-kit
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

`install.ps1` がすること:

1. Python 3.10 以上を探す（`py -3`・`python`）。無ければ入れ方を表示して止まる
2. `.venv`（仮想環境）を作り、キットとライブラリを入れる
3. 撮影・説明図のブラウザ（Chromium）を入れる。失敗しても、Windows 標準の Edge を使う方法を表示して続ける
4. `config\*.example.yaml` を `config\*.yaml` に写す（もうあれば上書きしない。社内で認められた AI の許可リスト `config\approved_ai.yaml` もここで写す。中身は人だけが書く）
5. `erkit doctor` を実行して、足りないものを表示する（`erkit.exe` を使わず、仮想環境の Python から `-m explainer_reel_kit` で呼ぶので、`erkit` が起動しない PC でも動く）

オプション: `-SkipBrowser`（ブラウザを入れない）、`-SkipDoctor`（最後の確認をしない）、`-Python`（使う python.exe のパスを続けて書く）。

## 環境の確認（erkit doctor）

導入の後や、何かが動かないときに実行します。

```powershell
cd $env:USERPROFILE\explainer-reel-kit
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
erkit doctor
```

`NG` の行の下に `→` で入れ方が出ます。全部 `OK`（または `--` の対象外）になれば、MP4 まで作れます。
Chromium を入れていないときは `erkit doctor --channel msedge` で Edge を確かめます。
`erkit` が「Access is denied」で動かないときは、`.\erkit.ps1 doctor` か `python -m explainer_reel_kit doctor` で同じことができます（[troubleshooting.md](troubleshooting.md)）。

## 5 分で試す（サンプルで MP4）

AivisSpeech を起動しておいてから:

```powershell
erkit make samples\u-value\u-value.storyboard.md --serve samples\u-value\app
if ($LASTEXITCODE -eq 0) { Invoke-Item "$env:USERPROFILE\ExplainerReelKit\output" }
```

出力先のフォルダ（`<日付>_u-value`）の中に `u_value.mp4` と `u_value.pptx` ができます。

## PowerPoint が無い PC

PowerPoint が無くても、映像の作り方を **interactive**（コード描画）にすれば MP4 まで作れます（Linux でも）。要るのは Python・ffmpeg・AivisSpeech（説明図・撮影を使うならブラウザ）で、書体はキットに同梱しています。
`erkit doctor` の「コード描画（interactive。PowerPoint を使わない）」の行が `OK` なら使えます（PowerPoint の行が `NG` でもかまいません）。

```powershell
erkit make samples\u-value\u-value.storyboard.md --serve samples\u-value\app --render-mode interactive
```

字幕の焼き込みと SRT、検証の結果も一緒にできます（[07-export.md](07-export.md)）。

## 声のライセンスを確かめる

既定の声は AivisSpeech の「ほのか / ノーマル」（style id `808373280`）です。入っていなければ `erkit doctor` が入っている声の一覧を出して止まります。

1. 使う声のモデルのページで、ライセンスを確かめます（例: ACML 1.0 は商用も可・クレジットの表記は任意、ACML-NC 1.0 は非営利だけ。独自の規約ならその条件）
2. どのライセンスでも、本人や公式と誤認させる使い方・誹謗中傷などは禁止です
3. 別の声を使うときは `erkit voice list` で style id を調べ、`config\kit.yaml` の `voice.speaker` を変えます
4. クレジットの表記が要る声・頼まれている声なら、`config\kit.yaml` の `voice.credits` に書きます。最後のスライドに「ナレーション音声: …」と出ます。動画を公開するなら、公開先の説明にも書きます。既定の声（ほのか）は、ライセンス（ACML 1.0）では表記は任意ですが、モデルのページで作者が表記を頼んでいます。表記の文はモデルのページで確かめてください

## 会社の PC で GitHub Copilot と使う

会社の PC で VS Code の GitHub Copilot（エージェント）と使うときは、[copilot.md](copilot.md) の手順で準備します（会社のアカウントの非公開リポジトリに取り込む、許可リストを書く、段 1 は `install.ps1 -SkipBrowser`）。

## Claude Code のプラグイン（任意）

Claude Code を使うなら、プラグインを入れると、手順書の順に進めるスキルと `/explainer-reel-kit:explainer-new`・`/explainer-reel-kit:explainer-check`・`/explainer-reel-kit:explainer-make` が使えます。キットのフォルダで Claude Code を開き（`cd $env:USERPROFILE\explainer-reel-kit` の後に `claude`）、Claude Code の中で `/plugin marketplace add airesearchagl-art/explainer-reel-kit` → `/plugin install explainer-reel-kit@explainer-reel-kit` と打ちます。詳しくは [プラグインの説明](../../plugins/claude-code/README.md)。

## AI に任せること

この段は人が行います。エージェントを使う場合は、`erkit doctor` を実行させて結果を読ませ、足りないものの入れ方を説明させるところまでにします（ソフトを入れるかは人が決めます）。

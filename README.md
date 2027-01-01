# explainer-reel-kit

題材から、AI との対話で台本を作り、ナレーション付きの説明動画（MP4）にするためのキットです。

```text
題材 → 台本（AI との対話）→ 説明図（コードで描く）・Web 画面の撮影 → ナレーション → スライド（.pptx）→ MP4
                                                   （PowerPoint が無ければ：ナレーション → コード描画（字幕つき）→ MP4）
```

- 台本は Markdown 1 枚。シーンごとに見出し・画像・ナレーションを書きます
- 動画だけでなく、PowerPoint で直せる .pptx も残ります
- 手元の PC で動きます。有料のサービスや API キーは要りません（音声は AivisSpeech、書き出しは PowerPoint）
- **PowerPoint が無い PC（Linux も）でも MP4 まで作れます**。映像の作り方を `interactive`（コード描画）にすると、キットが 1 フレームずつ描き、字幕を焼き込んで SRT も書き出します（0.3.0 から）
- ナレーションの音量は、どちらの作り方でも -16 LUFS（true peak -1.5 dBTP 以下）にそろえて MP4 に入れます（0.3.0 から）
- 対話はふだん使う AI（Claude Code・Codex・Cursor・Copilot・手元の LLM など）で進めます
- 社外秘を含む台本は、撮影・音声合成をこの PC の中だけに限ります（台本の `confidentiality`）

## 5 分で試す（Windows）

要るもの: Windows ＋ PowerPoint（デスクトップ版）、Python 3.10 以上、ffmpeg、AivisSpeech（起動しておく）。

```powershell
cd $env:USERPROFILE
git clone https://github.com/airesearchagl-art/explainer-reel-kit.git
cd explainer-reel-kit
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

`install.ps1` は仮想環境（`.venv`）・キット・撮影用のブラウザを入れ、最後に `erkit doctor` で足りないものを表示します。
**ffmpeg・AivisSpeech・PowerPoint は自動では入れません**（入れ方を表示するだけ。管理者の権限も要りません）。

足りないものを入れたら、サンプル題材で MP4 を作ります。

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
erkit doctor
erkit make samples\u-value\u-value.storyboard.md --serve samples\u-value\app
if ($LASTEXITCODE -eq 0) { Invoke-Item "$env:USERPROFILE\ExplainerReelKit\output" }
```

出力先のフォルダ（`<日付>_u-value`）に `u_value.mp4` と、PowerPoint で直せる `u_value.pptx` ができます。

PowerPoint が無いときは、同じサンプルをコード描画で作ります（PowerPoint を使わない。字幕の焼き込みと `u_value.srt`、検証の結果 `checks\検証結果.md` もできる）。

```powershell
erkit make samples\u-value\u-value.storyboard.md --serve samples\u-value\app --render-mode interactive
```

書き方は [説明図と撮影](docs/guide/05-visuals.md) の「コード描画の場面」、出力は [書き出し](docs/guide/07-export.md)。
詰まったら [よくある失敗](docs/guide/troubleshooting.md) を見てください。版ごとに変わったことは [更新の説明](CHANGELOG.md) にあります。

## 自分の題材で作る（AI と対話する）

ふだん使う AI で進めます。

| 使う AI | 始め方 |
|---|---|
| エージェント（Claude Code・Codex・Cursor・Copilot など） | このフォルダを開いて「`AGENTS.md` を読んで、説明動画を作りたい」と頼む |
| チャットだけの AI・手元の LLM のチャット | [prompts/](prompts/README.md) の指示文を順に貼る。コマンドは人が打つ |

Claude Code なら、プラグインを入れると `/explainer-reel-kit:explainer-new`・`/explainer-reel-kit:explainer-check`・`/explainer-reel-kit:explainer-make` が使えます。キットのフォルダで Claude Code を開き、`/plugin marketplace add airesearchagl-art/explainer-reel-kit` → `/plugin install explainer-reel-kit@explainer-reel-kit`（[プラグインの説明](plugins/claude-code/README.md)）。

手順の全体は [手順書](docs/guide/README.md)（聞き取り → 見る人 → 構成 → 台本 → 説明図・撮影 → 確認 → 書き出し）にあります。
聞き取りの答えをひな形に埋めて先に渡し、1 回で台本と説明図まで進めてもらう使い方もあります（[まとめて進める](docs/guide/batch.md)）。
身近なことのしくみを図で説明する**一般の解説**（種別 `explainer`）は、構成の決まりと説明図の部品で作れます（例 [samples/window-condensation/](samples/window-condensation/README.md)、[種別の見分け方](docs/guide/01-intake.md)）。

**最初に区分を決めます。** 材料に社外秘（所属先の外に出せない情報）が含まれるか・分からないなら、台本の `confidentiality` は `confidential` です。
このときキットは撮影・音声合成をこの PC の中だけに限りますが、**対話に使う AI まではキットでは止められません**。
この PC の中で動く AI か、所属先が認めた AI（`config/approved_ai.yaml` の許可リストに人が書く）だけを使ってください（[区分の考え方](docs/guide/confidentiality.md)）。
**社外秘の題材でも、この PC の中で動く AI（LM Studio・Ollama など）か許可リストに載った AI を使えば、台本づくりから MP4 まで進められます**（進め方は [confidentiality.md の「社外秘の材料で進めるには」](docs/guide/confidentiality.md#社外秘の材料で進めるには)）。
会社の PC で VS Code の GitHub Copilot と使うときは、会社のアカウントの非公開リポジトリに取り込んで使います（[会社の PC で GitHub Copilot と使う](docs/guide/copilot.md)）。

## 何ができて、何をしないか

| できること | コマンド |
|---|---|
| 台本の検証・JSON への変換 | `erkit check`・`erkit convert`（[仕様](docs/design/storyboard.md)） |
| 説明図（HTML → PNG ＋ 注釈位置） | `erkit diagram`（[書き方](docs/design/diagram.md)） |
| Web 画面の撮影・操作の記録 | `erkit capture`・`erkit record`（[書き方](docs/design/capture-web.md)） |
| 問いの絵（サムネイルと投稿の絵を、1 つの HTML から横長・4:5・縦長で） | `erkit still`（[書き方](docs/design/still.md)） |
| ナレーション（AivisSpeech）・作った後の読みの確かめ（文ごとの表と試聴ページ） | `erkit voice list`・`erkit voice synth`・`erkit voice kana`・`erkit voice review`（[仕様](docs/design/narration.md)） |
| 関西弁風の声（Google Vids で人が作った音を取り込む。区分が `general` の台本だけ） | `erkit voice vids-export`・`erkit voice vids-import`（[手順](docs/guide/kansai-voice.md)） |
| スライド（アニメーション付きの .pptx） | `erkit deck`（[仕様](docs/design/recipes.md)） |
| 通し生成（撮影 → 説明図 → ナレーション → スライド → 書き出し → 音声の合成。音量そろえ） | `erkit make`（[仕様](docs/design/make.md)。書き出しは Windows ＋ PowerPoint） |
| PowerPoint を使わない書き出し（コード描画・字幕の焼き込みと SRT・検証。変わった段落だけの再合成） | `erkit make` の `--render-mode interactive`・`--reuse-run`（[仕様](docs/design/interactive.md)） |
| 環境の確認・社内で認められた AI の許可リストの確認 | `erkit doctor` |

しないこと:

- 動画の公開（動画サイトへのアップロード）や、外部のサービスとの連携（Google Vids の声も、原稿を貼る・動画を書き出すのは人。画面の自動の操作はしません）
- クラウドの AI の呼び出し（台本づくりの対話は、利用者の AI が受け持ちます。API キーは要りません）
- ffmpeg・AivisSpeech・PowerPoint・声のモデルの同梱や自動の導入（同梱しているのは、コード描画の書体 Noto Sans JP だけ）

## 段ごとに試す（開発者向け）

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate   / それ以外: source .venv/bin/activate
pip install -e ".[dev]"
python -m playwright install chromium      # 説明図・撮影のブラウザ（Windows なら代わりに --channel msedge でも可）
erkit check examples/hello-kit.storyboard.md
erkit diagram examples/hello-kit.storyboard.md --out output --overlay output/check-diagram.png
erkit capture examples/hello-kit.storyboard.md --serve examples/hello-page --out output --overlay output/check-capture.png
pytest

# AivisSpeech を起動しておく（既定 http://127.0.0.1:10101）
erkit voice list
erkit voice synth examples/hello-kit.storyboard.md --out-dir out/voice
erkit deck examples/hello-kit.storyboard.md --out out/hello_kit.pptx --durations out/voice/durations.json
```

設定は `config/kit.example.yaml` を `config/kit.yaml` に写して書きます（出力先・撮影素材の置き場所・声・読み辞書・声のクレジット）。

台本の書き方: [テンプレート](src/explainer_reel_kit/data/templates/storyboard.md)・[台本の仕様](docs/design/storyboard.md)・[注釈位置の仕様](docs/design/marks.md)

## サンプル題材

[`samples/u-value/`](samples/u-value/) — **窓の断熱性能（U 値）の見方**（建築の一般的な知識、`confidentiality: general`）。
説明図（熱の逃げ方・U 値の意味）と、キットの中の計算ページの撮影（ガラスの種類を選んで熱の損失を比べる）の両方を、1 本の台本で見せます。
計算ページはこの PC だけで配信して撮るので、ネットワークなしで動きます。数値は一般的な目安を範囲で示し、根拠は [SOURCES.md](samples/u-value/SOURCES.md) にあります。

作り方の順番（詳しくは [samples/u-value/README.md](samples/u-value/README.md)）:

```bash
erkit check   samples/u-value/u-value.storyboard.md
erkit diagram samples/u-value/u-value.storyboard.md --out output/u-value
erkit capture samples/u-value/u-value.storyboard.md --serve samples/u-value/app --out output/u-value
erkit deck    samples/u-value/u-value.storyboard.md --assets-root output/u-value --out output/u-value/u_value.pptx
```

## ライセンス

MIT（[LICENSE](LICENSE)）。依存しているもののライセンスは [THIRD_PARTY.md](THIRD_PARTY.md)。

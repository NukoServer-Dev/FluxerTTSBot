# FluxerTTSBot

Fluxer向けの読み上げBotです。`fluxer.py` + Open JTalk + PostgreSQL + SQLModel(非同期) で構成しています。

## 機能

- `t!join [VC_ID]` : VCに参加し、このコマンドを実行したチャンネルのメッセージを読み上げ
- `t!leave` : VCから退出
- `t!skip` : 現在の読み上げをスキップ
- `t!say <text>` : テキストを読み上げ
- `t!dict_add <単語> <読み>` : サーバー辞書を追加/更新
- `t!dict_del <単語>` : サーバー辞書を削除
- `t!dict_list` : サーバー辞書一覧

## 構成

- `bot.py` : エントリポイント
- `cogs/tts.py` : 読み上げCog
- `tts/openjtalk.py` : Open JTalk 呼び出し
- `tts/db.py` : SQLModel(非同期) + PostgreSQL モデル/DB
- `config.py` : 環境変数設定

## Docker Compose で起動

1. `.env` を確認（トークンを設定）
2. 起動

```bash
docker compose up --build
```

`docker-compose.yml` で以下を起動します。

- `bot` : Fluxer bot 本体（Open JTalk / ffmpeg 同梱）
- `db` : PostgreSQL

## ローカル実行 (参考)

Open JTalk / ffmpeg がローカルに必要です。

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python bot.py
```

## メモ

- 音声再生は `fluxer.py[voice]` と `ffmpeg` を使用します。
- Open JTalk は `mei_normal.htsvoice` を優先し、取得できない場合は Docker build 時に nitech voice へフォールバックします。
- トークンは `.env` で管理してください（コミットしない運用を推奨）。

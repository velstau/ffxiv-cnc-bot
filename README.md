# ffxiv-cnc-bot

**禁断の地エウレカ：パゴス編**の天候トリガー NM ―― キング・アースロ（カニ）と
コピーキャット・キャシー ―― が「今日の何時に湧かせられるか」を算出して、
毎朝 Discord チャンネルへ通知する Bot です。

FFXIV の天候は時刻から決定論的に計算できるため、ゲームにログインしなくても
当日分のスケジュールを前もって知ることができます。通知にはゲーム内 `/alarm`
マクロが付属するので、コピーして実行するだけでアラームを仕込めます。

## 通知の例

```
◆本日のパゴスNM沸き情報：AM6:00～翌AM5:59まで
AM6時を起点として、データを取得しています。
🟢…前回から2時間確定で経過しており、沸かせをすれば確実に沸く時間帯
🟡…前回から1時間54分以上経過しており、沸かせをすれば沸く可能性が極めて高い時間帯
---
キャシー｜🟢 2026/09/15 08:00:00
キャシー｜🟡 2026/09/15 09:56:40
カニ　　｜🟢 2026/09/15 11:30:00
キャシー｜🟢 2026/09/15 12:40:00
カニ　　｜🟢 2026/09/15 13:50:00
キャシー｜🟡 2026/09/15 14:36:40
キャシー｜🟢 2026/09/15 16:56:40
カニ　　｜🟢 2026/09/15 18:53:20
キャシー｜🟢 2026/09/15 19:16:40
カニ　　｜🟢 2026/09/15 22:23:20
カニ　　｜🟢 2026/09/16 01:53:20
キャシー｜🟢 2026/09/16 02:40:00
カニ　　｜🟢 2026/09/16 05:23:20
---
```

続けて、ゲーム内へ貼り付けるマクロが投稿されます。

```
/alarm clear
/alarm "カニ" lt 1130 3
/alarm "キャシー" lt 1240 3
/alarm "カニ" lt 1350 3
...
```

## 仕組み

### 天候と NM の対応

| 天候 (Eureka Pagos) | NM | 通知上の表記 |
| --- | --- | --- |
| 霧 / Fog | キング・アースロ (King Arthro) | カニ |
| 吹雪 / Blizzards | コピーキャット・キャシー (Copycat Cassie) | キャシー |

### 判定ロジック

1. [ffxivweather](https://github.com/karashiiro/ffxivweather-py) で、その日の **AM6:00 を起点に約 24.5 時間分**（23分20秒 × 63 エントリ）の天候を取得する。
2. 霧・吹雪の時間帯を前から順に走査する。
3. **同じ NM を前回湧かせた時刻からの経過時間**で判定する。NM には POP クールタイムがあるため、直前に湧かせた時刻を更新しながら進める。
   - 2 時間以上経過 → 🟢（確実に湧く）
   - 1 時間 54 分以上 2 時間未満 → 🟡（湧く可能性が高い）
   - それ未満 → 一覧に載せない
4. 起点はその日の AM6:00 とし、前日の湧かせ状況は考慮しない。

### マクロ生成の規則

- FFXIV のマクロは **15 行**までのため、`/alarm clear` を含めて最大 15 行（アラーム 14 件）で打ち切る。
- 就寝時間帯とみなした **AM3:00〜AM9:59 のアラームは生成しない**。
- アラームは各時刻の **3 分前**に鳴る設定（`lt HHMM 3`）。

## 動作要件

- Python 3.9 以上（動作確認は 3.10.12）
- Discord Bot アカウント（無料）
- タイムゾーンは **JST 固定**（サーバのタイムゾーン設定には依存しません）

## セットアップ

### 1. Discord Bot を用意する

1. [Discord Developer Portal](https://discord.com/developers/applications) で **New Application** を作成する。
2. 左メニュー **Bot** → **Reset Token** でトークンを発行し、控える。
3. 同じ画面の **Privileged Gateway Intents** は**すべて OFF のままで構いません**（本 Bot はメッセージを読まないため）。
4. 左メニュー **OAuth2 → URL Generator** で
   - SCOPES: `bot`
   - BOT PERMISSIONS: `Send Messages`
   を選び、生成された URL から対象サーバへ Bot を招待する。

### 2. 通知先チャンネル ID を調べる

Discord の **設定 → 詳細設定 → 開発者モード**を ON にし、通知したいチャンネルを右クリック →「**ID をコピーする**」。

### 3. インストールと設定

```bash
git clone <このリポジトリのURL>
cd ffxiv-cnc-bot

python3 -m venv .venv && source .venv/bin/activate   # 任意
pip install -r requirements.txt

cp .env.example .env
$EDITOR .env        # DISCORD_TOKEN と DISCORD_CHANNEL_ID を記入
```

## 実行

### 動作確認（Discord へ接続しない）

```bash
python3 eureka_nm_bot.py --dry-run                        # 今日の分を標準出力へ
python3 eureka_nm_bot.py --dry-run --at "2026-09-15 09:00" # 指定日で試す
```

`--dry-run` は `.env` もトークンも不要です。まずこれで出力を確認してください。

### webhook で毎日 1 回投稿する（常駐なし）

`.env` に `DISCORD_WEBHOOK_URL` を設定すると、1 回投稿して終了します。時刻は cron で決めます。

```cron
0 9 * * * cd /path/to/ffxiv-cnc-bot && /usr/bin/python3 eureka_nm_bot.py >> logs/cron.log 2>&1
```

### Bot として常駐させる

`DISCORD_WEBHOOK_URL` を設定しない場合の動かし方です。


```bash
python3 eureka_nm_bot.py
```

`POST_AT` で指定した時刻（既定 09:00 JST）に毎日投稿します。

### systemd で常駐させる例

`~/.config/systemd/user/ffxiv-cnc-bot.service`:

```ini
[Unit]
Description=FFXIV Eureka Pagos NM notifier
After=network-online.target

[Service]
Type=simple
WorkingDirectory=/path/to/ffxiv-cnc-bot
ExecStart=/usr/bin/python3 /path/to/ffxiv-cnc-bot/eureka_nm_bot.py
Restart=always
RestartSec=30

[Install]
WantedBy=default.target
```

```bash
systemctl --user daemon-reload
systemctl --user enable --now ffxiv-cnc-bot
journalctl --user -u ffxiv-cnc-bot -f     # ログ確認
loginctl enable-linger $USER              # ログアウト後も動かす場合
```

> cron で 1 分ごとに起動して多重起動をロックで防ぐ、といった運用も可能ですが、
> 本 Bot は常駐して自前で時刻を管理するため、プロセス管理は systemd に任せる方が確実です。

## 設定項目

`.env` で指定します（`.env.example` 参照）。

| 変数 | 必須 | 既定値 | 説明 |
| --- | --- | --- | --- |
| `DISCORD_WEBHOOK_URL` | ※ | — | webhook の URL。設定すると Bot を作らずに 1 回投稿して終了する。下の 2 つと `POST_AT` は不要 |
| `DISCORD_TOKEN` | ※ | — | Bot トークン（webhook を使わない場合は必須） |
| `DISCORD_CHANNEL_ID` | ※ | — | 通知先チャンネルの ID（数値。webhook を使わない場合は必須） |
| `POST_AT` | | `09:00` | 投稿時刻（JST, `HH:MM`） |
| `LOG_LEVEL` | | `INFO` | `DEBUG` / `INFO` / `WARNING` / `ERROR` |

ゲーム仕様に由来する値（対象エリア、判定閾値、マクロの行数上限など）は
[eureka_nm_bot.py](eureka_nm_bot.py) 冒頭の定数として定義しています。
他のエリア・他の天候 NM に流用する場合は `ZONE` と `NM_BY_WEATHER` を変更してください。

## 既知の制限

- **前日からの持ち越しを考慮しません。** 判定の起点は毎日 AM6:00 で固定です。前日 AM5:00 に湧かせた場合、当日 AM6:00 台の 🟢 は実際には湧かせられないことがあります。
- **実際に湧かせたかどうかは追跡していません。** 「表示された時間帯で毎回湧かせる」前提のスケジュールです。
- 🟡 の判定は 1 時間 54 分以上（＝1.9 時間）で固定です。より短い間隔を拾いたい場合は `LIKELY_INTERVAL` を調整してください。
- Python 3.12 以降では、依存ライブラリ ffxivweather 内部の `datetime.utcnow()` に対して `DeprecationWarning` が出ます（動作には影響しません）。
- Bot がチャンネルを見つけられない場合（ID 誤り・未招待・権限不足）はエラーログを出して当日の投稿をスキップします。

## クレジット

- 天候の計算: [ffxivweather-py](https://github.com/karashiiro/ffxivweather-py) — MIT License, Copyright (c) 2020 karashiiro
  （本リポジトリはライブラリを同梱せず、PyPI の `ffxivweather` パッケージに依存しています）
- ffxivweather-py の天候・ゲームデータの出典: [Garland Tools](https://www.garlandtools.org/), [XIVAPI](https://xivapi.com/), [FFCafe](https://ffcafe.org/)
- Discord クライアント: [discord.py](https://github.com/Rapptz/discord.py) — MIT License, Copyright (c) 2015-present Rapptz

## ライセンス・権利表記

このリポジトリは **閲覧していただくことを目的として** 公開しています。

ライセンスは付与していないため、著作権法の原則どおり著作権者がすべての権利を留保します。
コードの複製・改変・再配布は許可していません。
（GitHub 上での fork は、public リポジトリに対して
[GitHub 利用規約](https://docs.github.com/site-policy/github-terms/github-terms-of-service)
が許諾している範囲の行為として可能です。）

利用をご希望の場合はご連絡ください。

なお、依存している ffxivweather-py と discord.py はいずれも MIT License で提供されており、
上記の権利留保はこれらのライブラリには及びません。それぞれのライセンス条件に従います。

FINAL FANTASY XIV の関連素材・名称の権利は © SQUARE ENIX CO., LTD. に帰属します。
本ツールは非公式・個人利用のためのものです。

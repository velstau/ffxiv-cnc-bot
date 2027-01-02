# ffxiv-cnc-bot

**禁断の地エウレカ：パゴス編**の霧と吹雪の時間帯を毎朝 Discord に通知する Bot です。
キング・アースロ（カニ）とコピーキャット・キャシーの湧かせ候補を色分けし、
ゲーム内で使える `/alarm` マクロも続けて投稿します。

## 通知の例

2027 年 1 月 2 日の予報です。朝・昼・夜・翌日に分けて、霧と吹雪の全枠を開始時刻順に表示します。
冒頭の枠数には、湧かせ候補に入らない ⚪ の時間帯も含みます。

```text
## 🧊 パゴス NM予報 ｜ 1/2（土）
**🌫️ 霧・カニ** 14枠　**❄️ 吹雪・キャシー** 11枠
-# 06:00〜翌06:00 JST ｜ 同じNMの前回候補からの経過（初回は06:00から）
🟢 2時間以上　🟡 1時間54分〜2時間未満　⚪ 天候のみ
### 朝 ｜ 06:00〜
⚪ `07:16:40–07:40:00` カニ
⚪ `07:40:00–08:03:20` キャシー
🟢 `08:03:20–08:26:40` キャシー
🟢 `08:50:00–09:13:20` カニ
🟢 `10:23:20–10:46:40` キャシー
🟢 `11:10:00–11:33:20` カニ
### 昼 ｜ 12:00〜
⚪ `12:43:20–13:06:40` カニ
🟢 `13:53:20–14:16:40` カニ
🟢 `14:16:40–14:40:00` キャシー
🟡 `15:50:00–16:13:20` カニ
🟢 `16:36:40–17:00:00` キャシー
⚪ `17:46:40–18:10:00` キャシー
### 夜 ｜ 18:00〜
⚪ `18:10:00–18:33:20` キャシー
🟢 `18:33:20–18:56:40` カニ
⚪ `18:56:40–19:20:00` カニ
⚪ `19:43:20–20:06:40` カニ
🟢 `20:53:20–21:16:40` キャシー
🟢 `21:40:00–22:03:20` カニ
⚪ `22:03:20–22:26:40` カニ
🟡 `22:50:00–23:13:20` キャシー
⚪ `23:13:20–23:36:40` キャシー
🟡 `23:36:40–00:00:00` カニ
### 翌日 ｜ 1/3（日）
🟢 `03:06:40–03:30:00` キャシー
🟢 `03:53:20–04:16:40` カニ
🟡 `05:50:00–06:13:20` カニ
```

続けて、ゲーム内に貼り付けるマクロが投稿されます。

```
/alarm clear
/alarm "キャシー" lt 1023 3
/alarm "カニ" lt 1110 3
/alarm "カニ" lt 1353 3
/alarm "キャシー" lt 1416 3
/alarm "カニ" lt 1550 3
/alarm "キャシー" lt 1636 3
/alarm "カニ" lt 1833 3
/alarm "キャシー" lt 2053 3
/alarm "カニ" lt 2140 3
/alarm "キャシー" lt 2250 3
/alarm "カニ" lt 2336 3
```

## 仕組み

### 天候と NM の対応

| 天候 (Eureka Pagos) | NM | 通知上の表記 |
| --- | --- | --- |
| 霧 / Fog | キング・アースロ (King Arthro) | カニ |
| 吹雪 / Blizzards | コピーキャット・キャシー (Copycat Cassie) | キャシー |

### 判定ロジック

[ffxivweather](https://github.com/karashiiro/ffxivweather-py) で天候を 63 枠取得し、
**当日 06:00 から翌日 06:00 まで（JST）** に重なる霧と吹雪をすべて表示します。
同じ天候が続く場合も 23 分 20 秒ごとに 1 枠として扱います。

06:00 をまたぐ枠には実際の開始・終了時刻を表示します。たとえば 05:50:00〜06:13:20 の霧は、
前日の予報では翌朝の枠、当日の予報では「継続」として載ります。翌日 06:00 ちょうどに始まる枠は翌日分に載ります。

色は、同じ NM の前回の湧かせ候補（🟢・🟡）の開始時刻から、今回の枠が始まるまでの間隔で決まります。
最初の候補が出るまでは当日 06:00 を起点にします。

| 表示 | 経過時間 | 扱い |
| --- | --- | --- |
| 🟢 | 2 時間以上 | 湧かせ候補 |
| 🟡 | 1 時間 54 分以上、2 時間未満 | 湧かせ候補 |
| ⚪ | 1 時間 54 分未満、または 06:00 より前から継続中 | 天候のみ表示。次の判定の起点は変わりません |

### マクロ生成の規則

- 🟢・🟡 のうち、開始時刻が **10:00 から翌日 03:00 未満** の枠を時刻順に登録します。
- FFXIV のマクロは **15 行**までのため、`/alarm clear` とアラーム最大 14 件を出力します。
- 開始時刻の秒を切り捨て、その 3 分前に鳴るように設定します（`lt HHMM 3`）。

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

- **湧かせ候補は目安です。** 毎日 06:00 に判定をリセットし、🟢・🟡 の枠で毎回湧かせたと仮定します。実際の湧き状況は追跡していません。
- 🟡 の下限は `LIKELY_INTERVAL` で調整できます。下限を変えても一覧には霧と吹雪の全枠が表示されます。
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

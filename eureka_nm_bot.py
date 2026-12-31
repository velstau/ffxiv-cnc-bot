"""禁断の地エウレカ：パゴス編 NM 沸き時刻の通知 Bot。

FFXIV の天候は時刻から決定論的に算出できるため、天候トリガーの NM
（キング・アースロ＝霧 / コピーキャット・キャシー＝吹雪）が湧かせ可能に
なる時間帯を事前に計算できる。本 Bot は毎日決まった時刻に当日分の一覧と
ゲーム内アラームマクロを Discord チャンネルへ投稿する。

天候の計算には ffxivweather (MIT / karashiiro) を使用している。

使い方:
    python eureka_nm_bot.py                       # webhook 設定時は 1 回投稿して終了、なければ Bot として常駐
    python eureka_nm_bot.py --dry-run             # Discord へ接続せず標準出力へ
    python eureka_nm_bot.py --dry-run --at "2026-09-15 09:00"
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import aiohttp
import discord
from discord.ext import tasks
from dotenv import load_dotenv

import ffxivweather
from ffxivweather.lang_kind import LangKind

log = logging.getLogger("eureka_nm_bot")

# --------------------------------------------------------------------------
# ゲーム側の仕様に由来する定数（通常は変更不要）
# --------------------------------------------------------------------------

JST = ZoneInfo("Asia/Tokyo")

#: 天候を取得する対象エリア（ffxivweather の英語エリア名）
ZONE = "Eureka Pagos"

#: 1日の区切り。この時刻を起点に翌日の同時刻までを1日分として扱う
DAY_START = time(6, 0)

#: 1日の終わり。DAY_START の 1 分前
DAY_END = (datetime.min.replace(hour=DAY_START.hour, minute=DAY_START.minute) - timedelta(minutes=1)).time()

#: 取得する天候エントリ数。1 エントリ = 23分20秒なので 63 件で約 24.5 時間分
FORECAST_COUNT = 63

#: NM の湧かせが確定する、前回からの経過時間（POP クールタイム）
CONFIRMED_INTERVAL = timedelta(hours=2)

#: 確定ではないが湧く可能性が高いとみなす経過時間の下限
LIKELY_INTERVAL = timedelta(hours=1, minutes=54)

#: 一覧表示でモンスター名を揃えるための桁数（全角スペース埋め）
NAME_WIDTH = 4

#: FFXIV のマクロは 15 行までのため、/alarm clear を除いた残り 14 行が上限
MAX_ALARM_LINES = 14

#: アラームを仕込む時間帯。この範囲外（03:00〜09:59）は就寝時間帯として除外する
ALARM_WINDOW_START = time(10, 0)
ALARM_WINDOW_END = time(3, 0)

#: ゲーム内アラームの事前通知（分）
ALARM_LEAD_MINUTES = 3


@dataclass(frozen=True)
class NmSpec:
    """天候トリガー NM の定義。"""

    name: str        #: 通知・マクロで使う短縮名
    full_name: str   #: 正式名称（ドキュメント用）

    @property
    def label(self) -> str:
        """一覧表示用に全角スペースで幅を揃えた名前。"""
        return self.name.ljust(NAME_WIDTH, "　")


#: 天候（ffxivweather の英語名）と NM の対応
NM_BY_WEATHER: dict[str, NmSpec] = {
    "Fog": NmSpec(name="カニ", full_name="キング・アースロ / King Arthro"),
    "Blizzards": NmSpec(name="キャシー", full_name="コピーキャット・キャシー / Copycat Cassie"),
}


@dataclass(frozen=True)
class SpawnWindow:
    """湧かせ可能と判定された時間帯。"""

    nm: NmSpec
    start: datetime  #: 天候の開始時刻（JST）
    confirmed: bool  #: True なら確定（前回から2時間以上経過）

    @property
    def symbol(self) -> str:
        return "\U0001f7e2" if self.confirmed else "\U0001f7e1"


# --------------------------------------------------------------------------
# 通知内容の組み立て（Discord に依存しない純粋な処理）
# --------------------------------------------------------------------------


def find_spawn_windows(now: datetime) -> list[SpawnWindow]:
    """now を含む「1日」（DAY_START 起点）の湧かせ可能時間帯を列挙する。

    同じ NM は前回の湧かせから CONFIRMED_INTERVAL 経過するまで再度湧かせられ
    ないため、「直前に湧かせた時刻」を更新しながら前方向に走査する。起点は
    その日の DAY_START とする（前日の状況は考慮しない）。
    """
    day_start = datetime.combine(now.astimezone(JST).date(), DAY_START, tzinfo=JST)

    # ffxivweather の initial_offset は「ライブラリが呼び出し時点で取り直す現在時刻
    # からの秒数」として解釈されるため、now ではなく実時刻との差分を渡す。
    # ライブラリ側はその現在時刻からマイクロ秒を切り捨てて offset を足すため、
    # ここでの計算時刻との差で最大 1 秒手前へずれる。day_start が天候の
    # 切り替わり時刻ちょうどの日に 1 期間前へ丸め込まれないよう +1 秒する。
    initial_offset = (day_start - datetime.now(JST)).total_seconds() + 1

    forecast = ffxivweather.forecaster.get_forecast(
        place_name=ZONE,
        count=FORECAST_COUNT,
        initial_offset=initial_offset,
        lang=LangKind.EN,
    )

    last_spawn = {weather: day_start for weather in NM_BY_WEATHER}
    windows: list[SpawnWindow] = []

    for weather, start_time in forecast:
        weather_name = weather["name_en"]
        nm = NM_BY_WEATHER.get(weather_name)
        if nm is None:
            continue

        # ffxivweather が返すのは naive な UTC 時刻
        start_jst = start_time.replace(tzinfo=timezone.utc).astimezone(JST)
        elapsed = start_jst - last_spawn[weather_name]
        if elapsed < LIKELY_INTERVAL:
            continue

        windows.append(SpawnWindow(nm=nm, start=start_jst, confirmed=elapsed >= CONFIRMED_INTERVAL))
        last_spawn[weather_name] = start_jst

    return windows


def build_message(windows: list[SpawnWindow]) -> str:
    """湧き時刻の一覧メッセージを組み立てる。"""
    lines = [
        f"◆本日のパゴスNM沸き情報：AM{_fmt(DAY_START)}～翌AM{_fmt(DAY_END)}まで",
        f"AM{DAY_START.hour}時を起点として、データを取得しています。",
        "\U0001f7e2…前回から2時間確定で経過しており、沸かせをすれば確実に沸く時間帯",
        "\U0001f7e1…前回から1時間54分以上経過しており、沸かせをすれば沸く可能性が極めて高い時間帯",
        "---",
    ]
    lines += [f"{w.nm.label}｜{w.symbol} {w.start:%Y/%m/%d %H:%M:%S}" for w in windows]
    lines.append("---")
    return "\n".join(lines)


def _fmt(moment: time) -> str:
    """メッセージ内の時刻表記（時は 0 埋めしない）。"""
    return f"{moment.hour}:{moment.minute:02d}"


def _needs_alarm(moment: time) -> bool:
    """ゲーム内アラームを仕込む時間帯かどうか。"""
    return moment >= ALARM_WINDOW_START or moment < ALARM_WINDOW_END


def build_macro(windows: list[SpawnWindow]) -> str:
    """ゲーム内アラームを設定するマクロを組み立てる。"""
    lines = ["/alarm clear"]
    for window in windows:
        if len(lines) > MAX_ALARM_LINES:
            break
        if _needs_alarm(window.start.time()):
            lines.append(
                f'/alarm "{window.nm.name}" lt {window.start:%H%M} {ALARM_LEAD_MINUTES}'
            )
    return "```\n" + "\n".join(lines) + "\n```"


def build_report(now: datetime) -> tuple[str, str]:
    """通知メッセージとマクロの組を返す。"""
    windows = find_spawn_windows(now)
    return build_message(windows), build_macro(windows)


# --------------------------------------------------------------------------
# 設定
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Settings:
    post_at: time
    webhook_url: str = ""  #: 指定時は常駐せず、webhook で 1 回投稿して終了する
    token: str = ""
    channel_id: int = 0

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()

        webhook_url = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
        token = os.getenv("DISCORD_TOKEN", "").strip()
        channel_id = os.getenv("DISCORD_CHANNEL_ID", "").strip()
        post_at = os.getenv("POST_AT", "09:00").strip()

        missing = [
            name
            for name, value in (("DISCORD_TOKEN", token), ("DISCORD_CHANNEL_ID", channel_id))
            if not value
        ]
        if missing and not webhook_url:
            raise SystemExit(
                f"環境変数 {', '.join(missing)} が未設定です（DISCORD_WEBHOOK_URL を設定すれば不要）。"
                " .env.example をコピーして .env を作成してください。"
            )
        if not webhook_url and not channel_id.isdigit():
            raise SystemExit(f"DISCORD_CHANNEL_ID は数値で指定してください: {channel_id!r}")
        try:
            hour, minute = (int(part) for part in post_at.split(":"))
            parsed_post_at = time(hour, minute, tzinfo=JST)
        except ValueError:
            raise SystemExit(f"POST_AT は HH:MM 形式で指定してください: {post_at!r}") from None

        if webhook_url:
            return cls(post_at=parsed_post_at, webhook_url=webhook_url)
        return cls(post_at=parsed_post_at, token=token, channel_id=int(channel_id))


# --------------------------------------------------------------------------
# Discord Bot
# --------------------------------------------------------------------------


def create_bot(settings: Settings) -> discord.Client:
    # プレフィックスコマンドを持たないため message_content 特権インテントは不要
    client = discord.Client(intents=discord.Intents.default())

    @tasks.loop(time=settings.post_at)
    async def post_daily_report() -> None:
        channel = client.get_channel(settings.channel_id)
        if channel is None:
            log.error("チャンネル %s が見つかりません（ID と参加状況を確認してください）", settings.channel_id)
            return

        message, macro = build_report(datetime.now(JST))
        await channel.send(message)
        await channel.send(macro)
        log.info("チャンネル %s へ本日分を投稿しました", settings.channel_id)

    @post_daily_report.before_loop
    async def wait_for_ready() -> None:
        await client.wait_until_ready()

    @post_daily_report.error
    async def on_task_error(error: BaseException) -> None:
        log.error("日次投稿タスクが失敗しました", exc_info=error)

    @client.event
    async def on_ready() -> None:
        log.info("%s としてログインしました", client.user)
        if not post_daily_report.is_running():
            post_daily_report.start()

    return client


# --------------------------------------------------------------------------
# Webhook
# --------------------------------------------------------------------------


async def post_once(webhook_url: str) -> None:
    """Bot としてログインせず、webhook で本日分を 1 回だけ投稿する。"""
    message, macro = build_report(datetime.now(JST))
    async with aiohttp.ClientSession() as session:
        try:
            webhook = discord.Webhook.from_url(webhook_url, session=session)
        except ValueError:
            raise SystemExit("DISCORD_WEBHOOK_URL の形式が正しくありません") from None
        await webhook.send(message, wait=True)
        await webhook.send(macro, wait=True)
    log.info("webhook で本日分を投稿しました")


# --------------------------------------------------------------------------
# エントリポイント
# --------------------------------------------------------------------------


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Discord へ接続せず、通知内容を標準出力へ表示する",
    )
    parser.add_argument(
        "--at",
        metavar="'YYYY-MM-DD HH:MM'",
        help="--dry-run で基準にする日時（JST）。省略時は現在時刻",
    )
    parser.add_argument("--log-level", default=os.getenv("LOG_LEVEL", "INFO"))
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=args.log_level.upper(),
        format="[%(asctime)s] [%(levelname)-8s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    if args.dry_run:
        now = datetime.now(JST)
        if args.at:
            try:
                now = datetime.strptime(args.at, "%Y-%m-%d %H:%M").replace(tzinfo=JST)
            except ValueError:
                raise SystemExit(
                    f"--at は 'YYYY-MM-DD HH:MM' 形式で指定してください: {args.at!r}"
                ) from None
        message, macro = build_report(now)
        print(message)
        print(macro)
        return 0

    if args.at:
        raise SystemExit("--at は --dry-run と併用してください")

    settings = Settings.from_env()
    if settings.webhook_url:
        asyncio.run(post_once(settings.webhook_url))
        return 0
    create_bot(settings).run(settings.token, log_handler=None)
    return 0


if __name__ == "__main__":
    sys.exit(main())

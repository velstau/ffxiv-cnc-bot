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
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from enum import Enum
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

#: 天候の切り替わり間隔（23分20秒）
WEATHER_PERIOD = timedelta(seconds=ffxivweather.forecaster.WEATHER_PERIOD)

#: 取得する天候エントリ数。1 エントリ = 23分20秒なので 63 件で約 24.5 時間分
FORECAST_COUNT = 63

#: NM の湧かせが確定する、前回からの経過時間（POP クールタイム）
CONFIRMED_INTERVAL = timedelta(hours=2)

#: 確定ではないが湧く可能性が高いとみなす経過時間の下限
LIKELY_INTERVAL = timedelta(hours=1, minutes=54)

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
    weather: str     #: 通知用の天候名とアイコン


#: 天候（ffxivweather の英語名）と NM の対応
NM_BY_WEATHER: dict[str, NmSpec] = {
    "Fog": NmSpec(name="カニ", full_name="キング・アースロ / King Arthro", weather="🌫️ 霧"),
    "Blizzards": NmSpec(name="キャシー", full_name="コピーキャット・キャシー / Copycat Cassie", weather="❄️ 吹雪"),
}


class SpawnStatus(Enum):
    CONFIRMED = "🟢"
    LIKELY = "🟡"
    WEATHER_ONLY = "⚪"


@dataclass(frozen=True)
class SpawnWindow:
    """対象天候の1枠。湧かせ候補に入らない枠も一覧には載せる。"""

    nm: NmSpec
    start: datetime  #: 天候の開始時刻（JST）
    status: SpawnStatus

    @property
    def is_candidate(self) -> bool:
        return self.status != SpawnStatus.WEATHER_ONLY

    @property
    def end(self) -> datetime:
        return self.start + WEATHER_PERIOD


# --------------------------------------------------------------------------
# 通知内容の組み立て（Discord に依存しない純粋な処理）
# --------------------------------------------------------------------------


def find_spawn_windows(now: datetime) -> list[SpawnWindow]:
    """指定日の DAY_START から翌日の同時刻までに重なる霧・吹雪を列挙する。"""
    day_start = datetime.combine(now.astimezone(JST).date(), DAY_START, tzinfo=JST)
    day_end = day_start + timedelta(days=1)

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

    last_candidate = {weather: day_start for weather in NM_BY_WEATHER}
    windows: list[SpawnWindow] = []

    for weather, start_time in forecast:
        weather_name = weather["name_en"]
        nm = NM_BY_WEATHER.get(weather_name)
        if nm is None:
            continue

        # ffxivweather が返すのは naive な UTC 時刻
        start_jst = start_time.replace(tzinfo=timezone.utc, microsecond=0).astimezone(JST)
        if start_jst >= day_end or start_jst + WEATHER_PERIOD <= day_start:
            continue

        elapsed = start_jst - last_candidate[weather_name]
        if elapsed >= CONFIRMED_INTERVAL:
            status = SpawnStatus.CONFIRMED
        elif elapsed >= LIKELY_INTERVAL:
            status = SpawnStatus.LIKELY
        else:
            status = SpawnStatus.WEATHER_ONLY

        window = SpawnWindow(nm=nm, start=start_jst, status=status)
        windows.append(window)
        # 天候だけの枠で次の候補の判定を遅らせない。
        if window.is_candidate:
            last_candidate[weather_name] = start_jst

    return windows


def _date_label(day: datetime) -> str:
    return f"{day.month}/{day.day}（{'月火水木金土日'[day.weekday()]}）"


def _interval_label(interval: timedelta) -> str:
    hours, minutes = divmod(interval // timedelta(minutes=1), 60)
    return f"{hours}時間" + (f"{minutes}分" if minutes else "")


def build_message(windows: list[SpawnWindow], now: datetime) -> str:
    """Discord の見出しと等幅の時刻で、朝から翌朝までの天候をまとめる。"""
    day = now.astimezone(JST)
    counts = Counter(w.nm for w in windows)
    confirmed = _interval_label(CONFIRMED_INTERVAL)
    likely = _interval_label(LIKELY_INTERVAL)
    lines = [
        f"## 🧊 パゴス NM予報 ｜ {_date_label(day)}",
        "　".join(f"**{nm.weather}・{nm.name}** {counts[nm]}枠" for nm in NM_BY_WEATHER.values()),
        f"-# {DAY_START:%H:%M}〜翌{DAY_START:%H:%M} JST ｜ 同じNMの前回候補からの経過（初回は{DAY_START:%H:%M}から）",
        f"{SpawnStatus.CONFIRMED.value} {confirmed}以上　{SpawnStatus.LIKELY.value} {likely}〜{confirmed}未満　"
        f"{SpawnStatus.WEATHER_ONLY.value} 天候のみ",
    ]
    if not windows:
        lines.append("この日の霧・吹雪はありません。")

    previous = None
    for window in windows:
        start = window.start
        if start.date() != day.date():
            heading = f"翌日 ｜ {_date_label(start)}"
        elif start.hour >= 18:
            heading = "夜 ｜ 18:00〜"
        elif start.hour >= 12:
            heading = "昼 ｜ 12:00〜"
        else:
            heading = f"朝 ｜ {DAY_START:%H:%M}〜"
        if heading != previous:
            lines.append(f"### {heading}")
            previous = heading

        ongoing = start.date() == day.date() and start.time() < DAY_START
        period = f"{start:%H:%M:%S}–{window.end:%H:%M:%S}"
        lines.append(f"{window.status.value} `{period}` {window.nm.name}" + ("（継続）" if ongoing else ""))
    return "\n".join(lines)


def _needs_alarm(moment: time) -> bool:
    """ゲーム内アラームを仕込む時間帯かどうか。"""
    return moment >= ALARM_WINDOW_START or moment < ALARM_WINDOW_END


def build_macro(windows: list[SpawnWindow]) -> str:
    """ゲーム内アラームを設定するマクロを組み立てる。"""
    lines = ["/alarm clear"]
    for window in windows:
        if len(lines) > MAX_ALARM_LINES:
            break
        if window.is_candidate and _needs_alarm(window.start.time()):
            lines.append(
                f'/alarm "{window.nm.name}" lt {window.start:%H%M} {ALARM_LEAD_MINUTES}'
            )
    return "```\n" + "\n".join(lines) + "\n```"


def build_report(now: datetime) -> tuple[str, str]:
    """通知メッセージとマクロの組を返す。"""
    windows = find_spawn_windows(now)
    return build_message(windows, now), build_macro(windows)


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

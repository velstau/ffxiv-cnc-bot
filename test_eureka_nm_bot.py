"""Discord へ接続せずに日次予報とアラームの境界を確認する。"""

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import eureka_nm_bot as bot


DAY = datetime(2027, 12, 31, 6, tzinfo=bot.JST)


def forecast_entry(weather, start):
    # ffxivweather と同じくタイムゾーン情報のない UTC を返す。
    return {"name_en": weather}, start.astimezone(timezone.utc).replace(tzinfo=None)


class ReportTest(unittest.TestCase):
    def report(self, forecast):
        with patch.object(bot.ffxivweather.forecaster, "get_forecast", return_value=forecast):
            return bot.build_report(DAY)

    def test_weather_only_does_not_delay_candidates_or_add_alarms(self):
        message, macro = self.report([
            forecast_entry("Fog", DAY + timedelta(hours=4)),
            forecast_entry("Fog", DAY + timedelta(hours=4, minutes=23, seconds=20)),
            forecast_entry("Snow", DAY + timedelta(hours=5)),
            forecast_entry("Blizzards", DAY + timedelta(hours=5, minutes=10)),
            forecast_entry("Fog", DAY + timedelta(hours=5, minutes=56, seconds=40)),
        ])
        self.assertIn("霧・カニ** 3枠", message)
        self.assertIn("吹雪・キャシー** 1枠", message)
        self.assertIn("⚪ `10:23:20–10:46:40` カニ", message)
        self.assertIn("🟢 `11:10:00–11:33:20` キャシー", message)
        self.assertIn("🟡 `11:56:40–12:20:00` カニ", message)
        self.assertEqual(macro.splitlines()[1:-1], [
            "/alarm clear",
            '/alarm "カニ" lt 1000 3',
            '/alarm "キャシー" lt 1110 3',
            '/alarm "カニ" lt 1156 3',
        ])

    def test_interval_thresholds(self):
        for seconds, symbol in [(6839, "⚪"), (6840, "🟡"), (7199, "🟡"), (7200, "🟢")]:
            with self.subTest(seconds=seconds):
                start = DAY + timedelta(seconds=seconds)
                message, _ = self.report([forecast_entry("Fog", start)])
                self.assertIn(f"{symbol} `{start:%H:%M:%S}", message)

    def test_only_periods_overlapping_the_day_are_listed(self):
        tomorrow = DAY + timedelta(days=1)
        message, _ = self.report([
            forecast_entry("Fog", DAY - bot.WEATHER_PERIOD),
            forecast_entry("Blizzards", DAY - timedelta(minutes=10)),
            forecast_entry("Fog", tomorrow - timedelta(minutes=10)),
            forecast_entry("Blizzards", tomorrow),
        ])
        self.assertIn("05:50:00–06:13:20` キャシー（継続）", message)
        self.assertIn("### 翌日 ｜ 1/1（土）", message)
        self.assertIn("05:50:00–06:13:20` カニ", message)
        self.assertEqual(message.count("（継続）"), 1)
        self.assertEqual(message.count("–"), 2)

    def test_empty_day(self):
        message, _ = self.report([forecast_entry("Snow", DAY)])
        self.assertIn("霧・吹雪はありません", message)

    def test_full_forecast_fits_one_discord_message(self):
        start = DAY - timedelta(minutes=20)
        message, macro = self.report([
            forecast_entry("Blizzards", start + bot.WEATHER_PERIOD * i)
            for i in range(bot.FORECAST_COUNT)
        ])
        self.assertEqual(message.count("–"), bot.FORECAST_COUNT)
        self.assertLessEqual(len(message.encode("utf-16-le")) // 2, 2000)
        self.assertLessEqual(macro.count("/alarm "), 15)

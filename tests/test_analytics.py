"""Unit tests for institutional analytics, streaks, and exporter."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from src.analytics import compute_day_analytics, compute_radar_score, compute_streak, get_top_rankings
from src.brokers import parse_broker_html
from src.exporter import export_csv, export_excel
from src.fetcher import MarketDataFetcher


def _make_day(date_str: str, stocks: list[dict]) -> dict:
    return {
        "date": date_str,
        "counts": {"twse": sum(1 for s in stocks if s["market"] == "TWSE"), "tpex": sum(1 for s in stocks if s["market"] == "TPEx"), "total": len(stocks)},
        "stocks": stocks,
    }


class AnalyticsTestCase(unittest.TestCase):
    def test_compute_streak(self) -> None:
        self.assertEqual(compute_streak([100, 200, 300]), 3)
        self.assertEqual(compute_streak([-50, 100, 200]), 2)
        self.assertEqual(compute_streak([100, -10, -20, -30]), -3)
        self.assertEqual(compute_streak([100, 200, 0]), 0)
        self.assertEqual(compute_streak([]), 0)

    def test_multi_day_aggregation_and_filters(self) -> None:
        raw_days = [
            _make_day(
                "2026-11-25",
                [
                    {"code": "2330", "name": "台積電", "market": "TWSE", "is_etf": False, "close": 1000.0, "change_pct": 1.0, "foreign": 5000_000, "trust": 1000_000, "dealer": 0, "total": 6000_000},
                    {"code": "0050", "name": "元大台灣50", "market": "TWSE", "is_etf": True, "close": 200.0, "change_pct": 0.5, "foreign": 10000_000, "trust": 0, "dealer": 0, "total": 10000_000},
                    {"code": "3105", "name": "穩懋", "market": "TPEx", "is_etf": False, "close": 120.0, "change_pct": -1.5, "foreign": -2000_000, "trust": 500_000, "dealer": 0, "total": -1500_000},
                ],
            ),
            _make_day(
                "2026-11-26",
                [
                    {"code": "2330", "name": "台積電", "market": "TWSE", "is_etf": False, "close": 1020.0, "change_pct": 2.0, "foreign": 3000_000, "trust": 500_000, "dealer": -200_000, "total": 3300_000},
                    {"code": "0050", "name": "元大台灣50", "market": "TWSE", "is_etf": True, "close": 202.0, "change_pct": 1.0, "foreign": 8000_000, "trust": 0, "dealer": 0, "total": 8000_000},
                    {"code": "3105", "name": "穩懋", "market": "TPEx", "is_etf": False, "close": 118.0, "change_pct": -1.67, "foreign": -1000_000, "trust": -200_000, "dealer": 0, "total": -1200_000},
                ],
            ),
        ]

        analytics = compute_day_analytics(raw_days, target_idx=1)

        # By lots (include ETF): 0050 has 8,000 lots > 2330's 3,000 lots on 1D
        r_lots = get_top_rankings(analytics, institution="foreign", window=1, metric="lots", market="ALL", exclude_etf=False)
        self.assertEqual(r_lots["buy"][0]["code"], "0050")
        self.assertEqual(r_lots["buy"][1]["code"], "2330")
        self.assertEqual(r_lots["buy"][1]["streak"], 2)
        self.assertEqual(r_lots["sell"][0]["code"], "3105")
        self.assertEqual(r_lots["sell"][0]["streak"], -2)

        # By estimated amount (include ETF): 2330 (3M * 1020 = 3.06B) > 0050 (8M * 202 = 1.616B)
        r_amt = get_top_rankings(analytics, institution="foreign", window=1, metric="amount", market="ALL", exclude_etf=False)
        self.assertEqual(r_amt["buy"][0]["code"], "2330")
        self.assertAlmostEqual(r_amt["buy"][0]["amount_wan"], 306000.0, places=1)

        # Exclude ETF + 5D cumulative lots: 2330 = 5000 + 3000 = 8000 lots
        r_5d = get_top_rankings(analytics, institution="foreign", window=5, metric="lots", market="ALL", exclude_etf=True)
        self.assertEqual(len(r_5d["buy"]), 1)
        self.assertEqual(r_5d["buy"][0]["code"], "2330")
        self.assertAlmostEqual(r_5d["buy"][0]["lots"], 8000.0, places=1)

        # Market filter TPEx only
        r_tpex = get_top_rankings(analytics, institution="foreign", window=1, metric="lots", market="TPEx")
        self.assertEqual(len(r_tpex["buy"]), 0)
        self.assertEqual(r_tpex["sell"][0]["code"], "3105")

        # Export CSV and Excel smoke test
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            csv_file = export_csv(analytics, tmp_path)
            xlsx_file = export_excel(analytics, tmp_path)
            self.assertTrue(csv_file.exists() and csv_file.stat().st_size > 100)
            self.assertTrue(xlsx_file.exists() and xlsx_file.stat().st_size > 1000)

    def test_twse_t86_dealer_column_not_confused_with_foreign_dealer(self) -> None:
        sample_payload = {
            "stat": "OK",
            "fields": [
                "證券代號",
                "證券名稱",
                "外陸資買進股數(不含外資自營商)",
                "外陸資賣出股數(不含外資自營商)",
                "外陸資買賣超股數(不含外資自營商)",
                "外資自營商買進股數",
                "外資自營商賣出股數",
                "外資自營商買賣超股數",
                "投信買進股數",
                "投信賣出股數",
                "投信買賣超股數",
                "自營商買賣超股數",
                "自營商買進股數(自行買賣)",
                "自營商賣出股數(自行買賣)",
                "自營商買賣超股數(自行買賣)",
                "自營商買進股數(避險)",
                "自營商賣出股數(避險)",
                "自營商買賣超股數(避險)",
                "三大法人買賣超股數",
            ],
            "data": [
                [
                    "00631L", "元大台灣50正2",
                    "0", "0", "9,084,384",
                    "0", "0", "0",
                    "0", "0", "48,000",
                    "78,337,271",
                    "0", "0", "-2,000",
                    "0", "0", "78,339,271",
                    "87,469,655",
                ]
            ],
        }
        fetcher = MarketDataFetcher(delay_sec=0)
        with patch.object(fetcher, "_get_json", return_value=sample_payload):
            rows = fetcher.fetch_twse_institutional(date(2026, 11, 27))
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual(r["foreign"], 9084384)
        self.assertEqual(r["trust"], 48000)
        self.assertEqual(r["dealer"], 78337271)
        self.assertEqual(r["foreign"] + r["trust"] + r["dealer"], r["total"])

    def test_turnover_ratio_and_broker_parser(self) -> None:
        raw_days = [
            _make_day(
                "2026-11-27",
                [
                    {
                        "code": "2330",
                        "name": "台積電",
                        "market": "TWSE",
                        "is_etf": False,
                        "close": 1000.0,
                        "change_pct": 1.0,
                        "volume": 20_000_000,
                        "turnover": 20_000_000_000,
                        "foreign": 4_000_000,
                        "trust": 0,
                        "dealer": 0,
                        "total": 4_000_000,
                    }
                ],
            )
        ]
        analytics = compute_day_analytics(raw_days, 0)
        top = get_top_rankings(analytics, institution="foreign", window=1, metric="amount")
        # 4M * 1000 = 4B out of 20B turnover => 20.0%
        self.assertAlmostEqual(top["buy"][0]["ratio_pct"], 20.0, places=2)

        sample_html = """
        <table>
        <TR><TD>買超券商</TD><TD>買進</TD><TD>賣出</TD><TD>買超</TD><TD>佔成交比重</TD>
            <TD>賣超券商</TD><TD>買進</TD><TD>賣出</TD><TD>賣超</TD><TD>佔成交比重</TD></TR>
        <TR><TD><a href="/z/zc/zco/zco0/zco0.djhtm?a=2330&b=1480&BHID=1480">美商高盛</a></TD>
            <TD>3,534</TD><TD>1,231</TD><TD>2,303</TD><TD>5.9%</TD>
            <TD><a href="/z/zc/zco/zco0/zco0.djhtm?a=2330&b=1470&BHID=1470">台灣摩根士丹利</a></TD>
            <TD>1,422</TD><TD>3,966</TD><TD>2,544</TD><TD>6.51%</TD></TR>
        <TR><TD><a href="/z/zc/zco/zco0/zco0.djhtm?a=2330&b=1040&BHID=1040">臺銀</a></TD>
            <TD>13,948</TD><TD>51</TD><TD>13,897</TD><TD>35.57%</TD>
            <TD><a href="/z/zc/zco/zco0/zco0.djhtm?a=2330&b=9600&BHID=9600">富邦證券</a></TD>
            <TD>325</TD><TD>6,932</TD><TD>6,607</TD><TD>16.91%</TD></TR>
        </table>
        """
        parsed = parse_broker_html(sample_html)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["foreign_buy"][0]["short"], "高盛")
        self.assertEqual(parsed["foreign_buy"][0]["net"], 2303)
        self.assertEqual(parsed["foreign_sell"][0]["short"], "大摩")
        self.assertEqual(parsed["foreign_sell"][0]["net"], -2544)
        self.assertEqual(parsed["domestic_buy"][0]["name"], "臺銀")
        self.assertEqual(parsed["domestic_sell"][0]["name"], "富邦證券")

    def test_radar_score_rewards_combo_buy_and_clean_margin(self) -> None:
        strong = compute_radar_score(
            f1_lots=2000,
            t1_lots=1500,
            f5_lots=5000,
            t5_lots=3000,
            tot1_lots=3500,
            tot1_ratio_pct=18.0,
            tot_streak=4,
            m1_diff=-500,
            close=120.0,
            ma5=115.0,
            ma20=110.0,
            vol_ratio=2.0,
            change_pct=3.5,
        )
        weak = compute_radar_score(
            f1_lots=-2000,
            t1_lots=-1000,
            f5_lots=-4000,
            t5_lots=-2000,
            tot1_lots=-3000,
            tot1_ratio_pct=-15.0,
            tot_streak=-3,
            m1_diff=800,
            close=90.0,
            ma5=95.0,
            ma20=100.0,
            vol_ratio=1.8,
            change_pct=-2.5,
        )
        self.assertGreaterEqual(strong, 90)
        self.assertLessEqual(weak, 15)


if __name__ == "__main__":
    unittest.main()

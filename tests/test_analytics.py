"""Unit tests for institutional analytics, streaks, and exporter."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from src.analytics import compute_day_analytics, compute_streak, get_top_rankings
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


if __name__ == "__main__":
    unittest.main()

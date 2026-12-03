"""Fetch Taiwan Futures Exchange (TAIFEX) institutional OI and retail MTX long/short ratio."""

from __future__ import annotations

import csv
import io
import json
import logging
import warnings
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests
import urllib3

logger = logging.getLogger(__name__)

TAIPEI_TZ = timezone(timedelta(hours=8))

TAIFEX_INSTI_CSV_URL = "https://www.taifex.com.tw/cht/3/futContractsDateDown"
TAIFEX_DAILY_CSV_URL = "https://www.taifex.com.tw/cht/3/futDataDown"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
}


def _parse_int(val: Any) -> int:
    s = str(val or "").strip().replace(",", "")
    if not s or s in ("-", "--", "N/A"):
        return 0
    try:
        return int(round(float(s)))
    except ValueError:
        return 0


def _norm_date(raw: str) -> str | None:
    s = raw.strip().replace("-", "/")
    parts = s.split("/")
    if len(parts) != 3:
        return None
    try:
        y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
        return f"{y:04d}-{m:02d}-{d:02d}"
    except ValueError:
        return None


def _post_csv(url: str, data: dict[str, str], timeout: int = 25) -> list[list[str]]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", urllib3.exceptions.InsecureRequestWarning)
        resp = requests.post(url, data=data, headers=HEADERS, timeout=timeout, verify=False)
        resp.raise_for_status()
    text = resp.content.decode("cp950", errors="ignore")
    return list(csv.reader(io.StringIO(text)))


def fetch_taifex_range(start_date: date, end_date: date) -> dict[str, dict[str, Any]]:
    """Fetch TXF/MXF institutional net OI and MTX total OI for a date window (max ~30 calendar days per TAIFEX limit)."""
    start_s = start_date.strftime("%Y/%m/%d")
    end_s = end_date.strftime("%Y/%m/%d")

    daily: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "tx_foreign_oi": 0,
            "tx_trust_oi": 0,
            "tx_dealer_oi": 0,
            "tx_foreign_vol": 0,
            "mtx_foreign_oi": 0,
            "mtx_trust_oi": 0,
            "mtx_dealer_oi": 0,
            "mtx_total_oi": 0,
        }
    )

    # 1. TXF (臺股期貨) institutional OI
    tx_rows = _post_csv(
        TAIFEX_INSTI_CSV_URL,
        {"queryStartDate": start_s, "queryEndDate": end_s, "commodityId": "TXF"},
    )
    for row in tx_rows[1:]:
        if len(row) < 14:
            continue
        d_str = _norm_date(row[0])
        if not d_str:
            continue
        who = row[2].strip()
        net_vol = _parse_int(row[7])
        net_oi = _parse_int(row[13])
        if "外資" in who:
            daily[d_str]["tx_foreign_oi"] = net_oi
            daily[d_str]["tx_foreign_vol"] = net_vol
        elif "投信" in who:
            daily[d_str]["tx_trust_oi"] = net_oi
        elif "自營商" in who:
            daily[d_str]["tx_dealer_oi"] = net_oi

    # 2. MXF (小型臺指期貨) institutional OI
    mxf_rows = _post_csv(
        TAIFEX_INSTI_CSV_URL,
        {"queryStartDate": start_s, "queryEndDate": end_s, "commodityId": "MXF"},
    )
    for row in mxf_rows[1:]:
        if len(row) < 14:
            continue
        d_str = _norm_date(row[0])
        if not d_str:
            continue
        who = row[2].strip()
        net_oi = _parse_int(row[13])
        if "外資" in who:
            daily[d_str]["mtx_foreign_oi"] = net_oi
        elif "投信" in who:
            daily[d_str]["mtx_trust_oi"] = net_oi
        elif "自營商" in who:
            daily[d_str]["mtx_dealer_oi"] = net_oi

    # 3. MTX total market open interest (regular session, non-spread contracts)
    oi_rows = _post_csv(
        TAIFEX_DAILY_CSV_URL,
        {
            "down_type": "1",
            "commodity_id": "MTX",
            "queryStartDate": start_s,
            "queryEndDate": end_s,
        },
    )
    for row in oi_rows[1:]:
        if len(row) < 18:
            continue
        if row[1].strip() != "MTX":
            continue
        if row[17].strip() != "一般":
            continue
        # Exclude calendar spread rows like "202612/202701"
        if "/" in row[2]:
            continue
        d_str = _norm_date(row[0])
        if not d_str:
            continue
        daily[d_str]["mtx_total_oi"] += _parse_int(row[11])

    # Compute derived retail MTX long/short ratio
    result: dict[str, dict[str, Any]] = {}
    for d_str, rec in daily.items():
        if rec["mtx_total_oi"] <= 0 and rec["tx_foreign_oi"] == 0:
            continue
        insti_mtx = rec["mtx_foreign_oi"] + rec["mtx_trust_oi"] + rec["mtx_dealer_oi"]
        retail_mtx_oi = -insti_mtx
        retail_ratio = (
            round((retail_mtx_oi / rec["mtx_total_oi"]) * 100.0, 2)
            if rec["mtx_total_oi"] > 0
            else 0.0
        )
        result[d_str] = {
            "date": d_str,
            "tx_foreign_oi": rec["tx_foreign_oi"],
            "tx_trust_oi": rec["tx_trust_oi"],
            "tx_dealer_oi": rec["tx_dealer_oi"],
            "tx_foreign_vol": rec["tx_foreign_vol"],
            "mtx_insti_oi": insti_mtx,
            "mtx_retail_oi": retail_mtx_oi,
            "mtx_total_oi": rec["mtx_total_oi"],
            "retail_mtx_ratio": retail_ratio,
        }
    return result


def update_futures_history(
    cache_path: Path,
    site_out_path: Path,
    lookback_days: int = 50,
    end_date: date | None = None,
) -> dict[str, Any]:
    """Incrementally fetch TAIFEX futures barometer and write docs/data/futures.json."""
    if end_date is None:
        end_date = datetime.now(TAIPEI_TZ).date()

    existing: dict[str, dict[str, Any]] = {}
    if cache_path.exists():
        try:
            loaded = json.loads(cache_path.read_text(encoding="utf-8"))
            for row in loaded.get("days", []):
                existing[row["date"]] = row
        except (OSError, ValueError):
            existing = {}

    # TAIFEX allows up to ~30 calendar days per query; chunk into 25-day windows
    start_target = end_date - timedelta(days=lookback_days)
    # If we already have recent data, only fetch the last 14 days to stay fast
    if existing:
        latest_cached = date.fromisoformat(max(existing.keys()))
        if latest_cached >= end_date - timedelta(days=20):
            start_target = max(start_target, latest_cached - timedelta(days=5))

    cursor_start = start_target
    while cursor_start <= end_date:
        cursor_end = min(cursor_start + timedelta(days=24), end_date)
        try:
            chunk = fetch_taifex_range(cursor_start, cursor_end)
            existing.update(chunk)
            logger.info(
                "TAIFEX fetched %s..%s (%d trading days)",
                cursor_start.isoformat(),
                cursor_end.isoformat(),
                len(chunk),
            )
        except Exception as exc:
            logger.warning("TAIFEX fetch failed for %s..%s: %s", cursor_start, cursor_end, exc)
        cursor_start = cursor_end + timedelta(days=1)

    sorted_days = [existing[k] for k in sorted(existing.keys())][-60:]

    # Compute day-over-day OI changes
    for i, rec in enumerate(sorted_days):
        if i > 0:
            prev = sorted_days[i - 1]
            rec["tx_foreign_oi_diff"] = rec["tx_foreign_oi"] - prev["tx_foreign_oi"]
            rec["retail_mtx_ratio_diff"] = round(
                rec["retail_mtx_ratio"] - prev["retail_mtx_ratio"], 2
            )
        else:
            rec["tx_foreign_oi_diff"] = 0
            rec["retail_mtx_ratio_diff"] = 0.0

    payload = {
        "latest_date": sorted_days[-1]["date"] if sorted_days else None,
        "generated_at": datetime.now(TAIPEI_TZ).isoformat(timespec="seconds"),
        "days": sorted_days,
        "by_date": {r["date"]: r for r in sorted_days},
    }

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    site_out_path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    cache_path.write_text(text, encoding="utf-8")
    site_out_path.write_text(text, encoding="utf-8")
    return payload

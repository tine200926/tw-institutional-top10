"""Fetch daily institutional buy/sell and closing price data from TWSE and TPEx."""

from __future__ import annotations

import json
import logging
import re
import time
import warnings
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests
import urllib3

logger = logging.getLogger(__name__)

TAIPEI_TZ = timezone(timedelta(hours=8))

TWSE_T86_URL = "https://www.twse.com.tw/rwd/zh/fund/T86"
TWSE_MI_INDEX_URL = "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX"
TPEX_INSTI_URL = "https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade"
TPEX_QUOTES_URL = "https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes"

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
}


def parse_int(val: Any) -> int:
    """Parse comma-formatted integer strings safely."""
    if val is None:
        return 0
    if isinstance(val, (int, float)):
        return int(round(val))
    s = str(val).strip().replace(",", "")
    if not s or s in ("--", "---", "N/A", "除權", "除息", "除權息"):
        return 0
    try:
        return int(round(float(s)))
    except ValueError:
        return 0


def parse_float(val: Any) -> float | None:
    """Parse float strings safely, returning None for non-numeric placeholders."""
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", "")
    if not s or s in ("--", "---", "N/A", "除權", "除息", "除權息", "X"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def is_etf_code(code: str) -> bool:
    """Identify Taiwan ETFs / ETNs (codes starting with '00' or 6-digit '02')."""
    c = code.strip()
    return c.startswith("00") or (c.startswith("02") and len(c) >= 6)


def parse_twse_sign(raw_sign: Any) -> int:
    """Extract +1, -1, or 0 from TWSE HTML sign cell (e.g. '<p style= color:red>+</p>')."""
    s = re.sub(r"<[^>]+>", "", str(raw_sign or "")).strip()
    if "+" in s:
        return 1
    if "-" in s:
        return -1
    return 0


class MarketDataFetcher:
    """Resilient HTTP client for TWSE & TPEx daily institutional & price endpoints."""

    def __init__(self, delay_sec: float = 2.8, timeout: int = 25, max_retries: int = 4):
        self.delay_sec = delay_sec
        self.timeout = timeout
        self.max_retries = max_retries
        self.session = requests.Session()
        self.session.headers.update(DEFAULT_HEADERS)
        self._last_host_ts: dict[str, float] = {}

    def _get_json(self, url: str, params: dict[str, str]) -> dict[str, Any]:
        """GET JSON with per-host polite throttling, exponential backoff, and SSL fallback."""
        last_err: Exception | None = None
        verify_ssl = True
        host = "twse" if "twse.com.tw" in url else "tpex"
        host_delay = max(self.delay_sec, 2.5) if host == "twse" else min(self.delay_sec, 1.0)

        for attempt in range(1, self.max_retries + 1):
            last_ts = self._last_host_ts.get(host, 0.0)
            elapsed = time.monotonic() - last_ts
            if elapsed < host_delay:
                time.sleep(host_delay - elapsed)

            try:
                self._last_host_ts[host] = time.monotonic()
                if not verify_ssl:
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore", urllib3.exceptions.InsecureRequestWarning)
                        resp = self.session.get(
                            url, params=params, timeout=self.timeout, verify=False
                        )
                else:
                    resp = self.session.get(
                        url, params=params, timeout=self.timeout, verify=True
                    )
                resp.raise_for_status()
                return resp.json()
            except requests.exceptions.SSLError as exc:
                last_err = exc
                logger.warning("SSL verification failed for %s; retrying without verify", url)
                verify_ssl = False
            except (requests.RequestException, ValueError) as exc:
                last_err = exc
                backoff = min(4.0 * (2 ** (attempt - 1)), 25.0)
                logger.warning(
                    "Request failed (%s/%s) for %s: %s; retrying in %.1fs",
                    attempt,
                    self.max_retries,
                    url,
                    exc,
                    backoff,
                )
                time.sleep(backoff)

        raise RuntimeError(f"Failed to fetch {url} with params {params}: {last_err}")

    def fetch_twse_prices(self, target_date: date) -> dict[str, dict[str, Any]]:
        """Fetch TWSE daily closing prices and daily change %."""
        payload = self._get_json(
            TWSE_MI_INDEX_URL,
            {
                "date": target_date.strftime("%Y%m%d"),
                "type": "ALLBUT0999",
                "response": "json",
            },
        )
        if str(payload.get("stat", "")).upper() != "OK":
            return {}

        price_table = None
        for table in payload.get("tables", []):
            fields = table.get("fields") or []
            if "證券代號" in fields and "收盤價" in fields:
                price_table = table
                break

        if not price_table or not price_table.get("data"):
            return {}

        fields = price_table["fields"]
        idx_code = fields.index("證券代號")
        idx_close = fields.index("收盤價")
        idx_sign = fields.index("漲跌(+/-)") if "漲跌(+/-)" in fields else 9
        idx_diff = fields.index("漲跌價差") if "漲跌價差" in fields else 10
        idx_vol = fields.index("成交股數") if "成交股數" in fields else 2
        idx_turnover = fields.index("成交金額") if "成交金額" in fields else 4

        prices: dict[str, dict[str, Any]] = {}
        for row in price_table["data"]:
            if len(row) <= idx_close:
                continue
            code = str(row[idx_code]).strip()
            close = parse_float(row[idx_close])
            if close is None or close <= 0:
                continue

            sign = parse_twse_sign(row[idx_sign]) if len(row) > idx_sign else 0
            diff_val = parse_float(row[idx_diff]) if len(row) > idx_diff else None
            change = (sign * diff_val) if (diff_val is not None and sign != 0) else 0.0
            prev_close = close - change
            change_pct = round((change / prev_close) * 100, 2) if prev_close > 0 else 0.0
            volume = parse_int(row[idx_vol]) if len(row) > idx_vol else 0
            turnover = parse_int(row[idx_turnover]) if len(row) > idx_turnover else 0

            prices[code] = {
                "close": round(close, 2),
                "change": round(change, 2),
                "change_pct": change_pct,
                "volume": volume,
                "turnover": turnover,
            }
        return prices

    def fetch_twse_institutional(self, target_date: date) -> list[dict[str, Any]]:
        """Fetch TWSE T86 institutional investor daily net buy/sell (in shares)."""
        payload = self._get_json(
            TWSE_T86_URL,
            {
                "date": target_date.strftime("%Y%m%d"),
                "selectType": "ALLBUT0999",
                "response": "json",
            },
        )
        if str(payload.get("stat", "")).upper() != "OK" or not payload.get("data"):
            return []

        fields = payload.get("fields") or []

        def col_idx(keyword: str, default: int, exact: bool = False) -> int:
            for i, f in enumerate(fields):
                if f.strip() == keyword:
                    return i
            if not exact:
                for i, f in enumerate(fields):
                    if keyword in f:
                        return i
            return default

        idx_code = col_idx("證券代號", 0, exact=True)
        idx_name = col_idx("證券名稱", 1, exact=True)
        idx_foreign_main = col_idx("外陸資買賣超股數(不含外資自營商)", 4)
        idx_foreign_dealer = col_idx("外資自營商買賣超股數", 7, exact=True)
        idx_trust = col_idx("投信買賣超股數", 10, exact=True)
        idx_dealer = col_idx("自營商買賣超股數", 11, exact=True)
        idx_total = col_idx("三大法人買賣超股數", 18, exact=True)

        records: list[dict[str, Any]] = []
        for row in payload["data"]:
            if len(row) <= max(idx_code, idx_name, idx_trust, idx_dealer):
                continue
            code = str(row[idx_code]).strip()
            name = str(row[idx_name]).strip()
            if not code:
                continue

            foreign = parse_int(row[idx_foreign_main])
            if len(row) > idx_foreign_dealer:
                foreign += parse_int(row[idx_foreign_dealer])
            trust = parse_int(row[idx_trust])
            dealer = parse_int(row[idx_dealer])
            total = (
                parse_int(row[idx_total])
                if len(row) > idx_total
                else (foreign + trust + dealer)
            )

            records.append(
                {
                    "code": code,
                    "name": name,
                    "market": "TWSE",
                    "is_etf": is_etf_code(code),
                    "foreign": foreign,
                    "trust": trust,
                    "dealer": dealer,
                    "total": total,
                }
            )
        return records

    def fetch_tpex_prices(self, target_date: date) -> dict[str, dict[str, Any]]:
        """Fetch TPEx daily closing quotes and daily change %."""
        payload = self._get_json(
            TPEX_QUOTES_URL,
            {
                "date": target_date.strftime("%Y/%m/%d"),
                "response": "json",
            },
        )
        if str(payload.get("stat", "")).lower() != "ok":
            return {}
        tables = payload.get("tables") or []
        if not tables or not tables[0].get("data"):
            return {}

        prices: dict[str, dict[str, Any]] = {}
        for row in tables[0]["data"]:
            if len(row) < 9:
                continue
            code = str(row[0]).strip()
            close = parse_float(row[2])
            if close is None or close <= 0:
                continue

            change_raw = parse_float(row[3])
            change = change_raw if change_raw is not None else 0.0
            prev_close = close - change
            change_pct = round((change / prev_close) * 100, 2) if prev_close > 0 else 0.0
            volume = parse_int(row[8])
            turnover = parse_int(row[9]) if len(row) > 9 else 0

            prices[code] = {
                "close": round(close, 2),
                "change": round(change, 2),
                "change_pct": change_pct,
                "volume": volume,
                "turnover": turnover,
            }
        return prices

    def fetch_tpex_institutional(self, target_date: date) -> list[dict[str, Any]]:
        """Fetch TPEx daily institutional net buy/sell (excluding warrants, sect=EW)."""
        payload = self._get_json(
            TPEX_INSTI_URL,
            {
                "type": "Daily",
                "sect": "EW",
                "date": target_date.strftime("%Y/%m/%d"),
                "response": "json",
            },
        )
        if str(payload.get("stat", "")).lower() != "ok":
            return []
        tables = payload.get("tables") or []
        if not tables or not tables[0].get("data"):
            return []

        records: list[dict[str, Any]] = []
        for row in tables[0]["data"]:
            if len(row) < 24:
                continue
            code = str(row[0]).strip()
            name = str(row[1]).strip()
            if not code:
                continue

            # Verified TPEx v2 24-column layout:
            # [10]: 外資及陸資合計買賣超股數
            # [13]: 投信買賣超股數
            # [22]: 自營商合計買賣超股數
            # [23]: 三大法人買賣超股數合計
            foreign = parse_int(row[10])
            trust = parse_int(row[13])
            dealer = parse_int(row[22])
            total = parse_int(row[23])

            records.append(
                {
                    "code": code,
                    "name": name,
                    "market": "TPEx",
                    "is_etf": is_etf_code(code),
                    "foreign": foreign,
                    "trust": trust,
                    "dealer": dealer,
                    "total": total,
                }
            )
        return records

    def fetch_day(self, target_date: date) -> dict[str, Any] | None:
        """Fetch and merge TWSE + TPEx institutional & price data for one trading day.

        Returns None if the date is a non-trading day (or data is not yet published).
        """
        date_str = target_date.isoformat()
        logger.info("Fetching market data for %s...", date_str)

        twse_insti = self.fetch_twse_institutional(target_date)
        if not twse_insti:
            logger.info("No TWSE institutional data for %s (holiday/weekend/not published).", date_str)
            return None

        tpex_insti = self.fetch_tpex_institutional(target_date)
        if not tpex_insti:
            logger.warning(
                "TWSE ready for %s (%d rows) but TPEx institutional data not yet available; skipping partial day.",
                date_str,
                len(twse_insti),
            )
            return None

        twse_prices = self.fetch_twse_prices(target_date)
        tpex_prices = self.fetch_tpex_prices(target_date)

        merged: list[dict[str, Any]] = []
        for rec in twse_insti:
            p = twse_prices.get(rec["code"], {})
            merged.append(
                {
                    **rec,
                    "close": p.get("close"),
                    "change": p.get("change", 0.0),
                    "change_pct": p.get("change_pct", 0.0),
                    "volume": p.get("volume", 0),
                    "turnover": p.get("turnover", 0),
                }
            )

        for rec in tpex_insti:
            p = tpex_prices.get(rec["code"], {})
            merged.append(
                {
                    **rec,
                    "close": p.get("close"),
                    "change": p.get("change", 0.0),
                    "change_pct": p.get("change_pct", 0.0),
                    "volume": p.get("volume", 0),
                    "turnover": p.get("turnover", 0),
                }
            )

        return {
            "date": date_str,
            "fetched_at": datetime.now(TAIPEI_TZ).isoformat(timespec="seconds"),
            "counts": {
                "twse": len(twse_insti),
                "tpex": len(tpex_insti),
                "total": len(merged),
            },
            "stocks": merged,
        }


def save_raw_day(raw_dir: Path, payload: dict[str, Any]) -> Path:
    """Persist normalized daily raw payload to data/raw/YYYY-MM-DD.json."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    out_path = raw_dir / f"{payload['date']}.json"
    out_path.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    return out_path


def update_recent_trading_days(
    raw_dir: Path,
    trading_days: int = 25,
    end_date: date | None = None,
    force: bool = False,
    delay_sec: float = 2.8,
) -> list[str]:
    """Fetch up to `trading_days` recent trading days ending at `end_date` (Taipei today by default).

    Skips weekends and already-cached files unless `force=True`.
    Returns sorted list of newly fetched dates (YYYY-MM-DD).
    """
    if end_date is None:
        end_date = datetime.now(TAIPEI_TZ).date()

    raw_dir.mkdir(parents=True, exist_ok=True)
    fetcher = MarketDataFetcher(delay_sec=delay_sec)

    fetched: list[str] = []
    valid_days_found = 0
    cursor = end_date
    max_calendar_lookback = max(trading_days * 2 + 20, 45)

    for _ in range(max_calendar_lookback):
        if valid_days_found >= trading_days:
            break

        # Skip Saturday (5) and Sunday (6)
        if cursor.weekday() >= 5:
            cursor -= timedelta(days=1)
            continue

        date_str = cursor.isoformat()
        cached_file = raw_dir / f"{date_str}.json"
        if cached_file.exists() and not force:
            valid_days_found += 1
            cursor -= timedelta(days=1)
            continue

        try:
            day_data = fetcher.fetch_day(cursor)
        except RuntimeError as exc:
            logger.error("Skipping %s after retries failed: %s", date_str, exc)
            cursor -= timedelta(days=1)
            continue
        if day_data is not None:
            save_raw_day(raw_dir, day_data)
            fetched.append(date_str)
            valid_days_found += 1
            logger.info(
                "Saved %s (TWSE=%d, TPEx=%d)",
                date_str,
                day_data["counts"]["twse"],
                day_data["counts"]["tpex"],
            )

        cursor -= timedelta(days=1)

    fetched.sort()
    return fetched

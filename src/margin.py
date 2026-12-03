"""Fetch daily margin & short-selling balances from TWSE (MI_MARGN) and TPEx."""

from __future__ import annotations

import json
import logging
import time
import warnings
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests
import urllib3

logger = logging.getLogger(__name__)

TAIPEI_TZ = timezone(timedelta(hours=8))

TWSE_MARGIN_URL = "https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN"
TPEX_MARGIN_URL = "https://www.tpex.org.tw/www/zh-tw/margin/balance"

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


class MarginDataFetcher:
    """Resilient client for TWSE & TPEx daily margin/short balance data."""

    def __init__(self, delay_sec: float = 2.6, timeout: int = 25, max_retries: int = 3):
        self.delay_sec = delay_sec
        self.timeout = timeout
        self.max_retries = max_retries
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self._last_host_ts: dict[str, float] = {}

    def _get_json(self, url: str, params: dict[str, str]) -> dict[str, Any]:
        host = "twse" if "twse.com.tw" in url else "tpex"
        host_delay = max(self.delay_sec, 2.5) if host == "twse" else 0.8
        last_err: Exception | None = None

        for attempt in range(1, self.max_retries + 1):
            elapsed = time.monotonic() - self._last_host_ts.get(host, 0.0)
            if elapsed < host_delay:
                time.sleep(host_delay - elapsed)
            try:
                self._last_host_ts[host] = time.monotonic()
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", urllib3.exceptions.InsecureRequestWarning)
                    resp = self.session.get(
                        url, params=params, timeout=self.timeout, verify=False
                    )
                resp.raise_for_status()
                return resp.json()
            except (requests.RequestException, ValueError) as exc:
                last_err = exc
                backoff = min(3.0 * (2 ** (attempt - 1)), 18.0)
                logger.warning(
                    "Margin request failed (%s/%s) for %s: %s; retry in %.1fs",
                    attempt,
                    self.max_retries,
                    url,
                    exc,
                    backoff,
                )
                time.sleep(backoff)

        raise RuntimeError(f"Margin fetch failed for {url}: {last_err}")

    def fetch_day(self, target_date: date) -> dict[str, Any] | None:
        """Fetch TWSE + TPEx margin/short balances for a single trading day."""
        d_twse = target_date.strftime("%Y%m%d")
        d_tpex = target_date.strftime("%Y/%m/%d")

        twse_payload = self._get_json(
            TWSE_MARGIN_URL,
            {"date": d_twse, "selectType": "ALL", "response": "json"},
        )
        if str(twse_payload.get("stat", "")).upper() != "OK":
            return None
        tables = twse_payload.get("tables") or []
        if len(tables) < 2 or not tables[1].get("data"):
            return None

        # Market-wide TWSE margin summary (in 億元)
        market_summary: dict[str, float] = {}
        for row in tables[0].get("data") or []:
            if len(row) < 6:
                continue
            label = str(row[0])
            if "融資金額" in label:
                prev_k = _parse_int(row[4])
                curr_k = _parse_int(row[5])
                # 仟元 -> 億元 (divide by 100,000)
                market_summary["twse_margin_yi"] = round(curr_k / 100_000.0, 2)
                market_summary["twse_margin_diff_yi"] = round((curr_k - prev_k) / 100_000.0, 2)
            elif "融券" in label:
                prev_u = _parse_int(row[4])
                curr_u = _parse_int(row[5])
                market_summary["twse_short_lots"] = curr_u
                market_summary["twse_short_diff_lots"] = curr_u - prev_u

        stocks: dict[str, dict[str, int]] = {}
        # TWSE table 1: [0]=code, [5]=prev_margin, [6]=curr_margin, [11]=prev_short, [12]=curr_short
        for row in tables[1]["data"]:
            if len(row) < 13:
                continue
            code = str(row[0]).strip()
            if not code:
                continue
            m_prev = _parse_int(row[5])
            m_curr = _parse_int(row[6])
            s_prev = _parse_int(row[11])
            s_curr = _parse_int(row[12])
            stocks[code] = {
                "m_bal": m_curr,
                "m_diff": m_curr - m_prev,
                "s_bal": s_curr,
                "s_diff": s_curr - s_prev,
            }

        # TPEx margin balance
        try:
            tpex_payload = self._get_json(
                TPEX_MARGIN_URL,
                {"date": d_tpex, "response": "json"},
            )
            if str(tpex_payload.get("stat", "")).lower() == "ok":
                t_tables = tpex_payload.get("tables") or []
                if t_tables and t_tables[0].get("data"):
                    # [0]=code, [2]=prev_margin, [6]=curr_margin, [10]=prev_short, [14]=curr_short
                    for row in t_tables[0]["data"]:
                        if len(row) < 15:
                            continue
                        code = str(row[0]).strip()
                        if not code:
                            continue
                        m_prev = _parse_int(row[2])
                        m_curr = _parse_int(row[6])
                        s_prev = _parse_int(row[10])
                        s_curr = _parse_int(row[14])
                        stocks[code] = {
                            "m_bal": m_curr,
                            "m_diff": m_curr - m_prev,
                            "s_bal": s_curr,
                            "s_diff": s_curr - s_prev,
                        }
        except RuntimeError as exc:
            logger.warning("TPEx margin fetch failed for %s: %s", target_date, exc)

        return {
            "date": target_date.isoformat(),
            "fetched_at": datetime.now(TAIPEI_TZ).isoformat(timespec="seconds"),
            "market": market_summary,
            "count": len(stocks),
            "stocks": stocks,
        }


def update_margin_for_dates(
    margin_dir: Path,
    dates: list[str],
    force: bool = False,
    delay_sec: float = 2.6,
) -> list[str]:
    """Ensure margin data exists for the given trading dates (newest first)."""
    margin_dir.mkdir(parents=True, exist_ok=True)
    fetcher = MarginDataFetcher(delay_sec=delay_sec)
    fetched: list[str] = []

    for d_str in sorted(dates, reverse=True):
        out_path = margin_dir / f"{d_str}.json"
        if out_path.exists() and not force:
            continue
        try:
            payload = fetcher.fetch_day(date.fromisoformat(d_str))
        except RuntimeError as exc:
            logger.warning("Skipping margin for %s: %s", d_str, exc)
            continue
        if payload is not None:
            out_path.write_text(
                json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8",
            )
            fetched.append(d_str)
            logger.info("Saved margin %s (%d stocks)", d_str, payload["count"])

    fetched.sort()
    return fetched

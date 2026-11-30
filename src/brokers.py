"""Fetch per-stock top buying/selling brokerage branches (foreign vs domestic) from public MoneyDJ pages."""

from __future__ import annotations

import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import requests

logger = logging.getLogger(__name__)

BROKER_MIRRORS = (
    "https://fubon-ebrokerdj.fbs.com.tw/z/zc/zco/zco.djhtm",
    "https://djinfo.cathaysec.com.tw/z/zc/zco/zco.djhtm",
)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
}

# Official Taiwan foreign brokerage head-office IDs
FOREIGN_BROKER_IDS = {
    "1360",  # 港商麥格理
    "1380",  # 台灣匯立
    "1440",  # 美林
    "1470",  # 台灣摩根士丹利
    "1480",  # 美商高盛
    "1520",  # 瑞士信貸
    "1530",  # 港商德意志
    "1560",  # 港商野村
    "1570",  # 港商法國興業
    "1580",  # 港商聯昌
    "1590",  # 花旗環球
    "1620",  # 台灣巴克萊
    "1630",  # 港商蘇格蘭皇家
    "1650",  # 新加坡商瑞銀
    "8440",  # 摩根大通
    "8890",  # 香港上海匯豐
    "8900",  # 法銀巴黎
    "8960",  # 大和國泰
}

FOREIGN_KEYWORDS = (
    "美林",
    "摩根",
    "高盛",
    "瑞銀",
    "花旗",
    "匯豐",
    "法銀",
    "巴黎",
    "野村",
    "大和",
    "麥格理",
    "匯立",
    "興業",
    "瑞士信貸",
    "德意志",
    "巴克萊",
    "美商",
    "港商",
    "新加坡商",
)

# Short display aliases for compact table previews
SHORT_NAME_MAP = {
    "台灣摩根士丹利": "大摩",
    "摩根大通": "小摩",
    "美商高盛": "高盛",
    "新加坡商瑞銀": "瑞銀",
    "港商麥格理": "麥格理",
    "港商野村": "野村",
    "港商法國興業": "法興",
    "香港上海匯豐": "匯豐",
    "花旗環球": "花旗",
    "法銀巴黎": "法巴",
    "台灣匯立": "匯立",
    "大和國泰": "大和",
}


def is_foreign_broker(broker_id: str, name: str) -> bool:
    """Return True if brokerage branch belongs to a foreign institutional broker."""
    if broker_id and broker_id[:4] in FOREIGN_BROKER_IDS:
        return True
    return any(kw in name for kw in FOREIGN_KEYWORDS)


def short_broker_name(name: str) -> str:
    """Return compact broker display name."""
    for full, short in SHORT_NAME_MAP.items():
        if name.startswith(full):
            return short
    return name


def _parse_int(s: str) -> int:
    cleaned = s.replace(",", "").strip()
    try:
        return int(round(float(cleaned)))
    except ValueError:
        return 0


def _parse_pct(s: str) -> float:
    cleaned = s.replace("%", "").replace(",", "").strip()
    try:
        return round(float(cleaned), 2)
    except ValueError:
        return 0.0


def parse_broker_html(html: str) -> dict[str, list[dict[str, Any]]] | None:
    """Parse MoneyDJ zco.djhtm table into foreign/domestic top buy & sell broker lists."""
    idx = html.find("買超券商")
    if idx < 0:
        return None

    section = html[idx:]
    tr_blocks = re.findall(r"<tr[^>]*>(.*?)</tr>", section, re.I | re.S)

    top_buy: list[dict[str, Any]] = []
    top_sell: list[dict[str, Any]] = []

    for tr in tr_blocks:
        tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.I | re.S)
        if len(tds) < 10:
            continue

        def extract_broker(cell_html: str) -> tuple[str, str]:
            m_id = re.search(r"BHID=([0-9A-Za-z]+)", cell_html, re.I)
            bhid = m_id.group(1) if m_id else ""
            name = re.sub(r"<[^>]+>", "", cell_html).strip()
            return bhid, name

        b_id, b_name = extract_broker(tds[0])
        if b_name and b_name not in ("買超券商", "合計買超張數", "平均買超成本"):
            b_buy = _parse_int(re.sub(r"<[^>]+>", "", tds[1]))
            b_sell = _parse_int(re.sub(r"<[^>]+>", "", tds[2]))
            b_net = abs(_parse_int(re.sub(r"<[^>]+>", "", tds[3])))
            b_pct = _parse_pct(re.sub(r"<[^>]+>", "", tds[4]))
            if b_net > 0:
                top_buy.append(
                    {
                        "id": b_id,
                        "name": b_name,
                        "short": short_broker_name(b_name),
                        "foreign": is_foreign_broker(b_id, b_name),
                        "buy": b_buy,
                        "sell": b_sell,
                        "net": b_net,
                        "pct": b_pct,
                    }
                )

        s_id, s_name = extract_broker(tds[5])
        if s_name and s_name not in ("賣超券商", "合計賣超張數", "平均賣超成本"):
            s_buy = _parse_int(re.sub(r"<[^>]+>", "", tds[6]))
            s_sell = _parse_int(re.sub(r"<[^>]+>", "", tds[7]))
            s_net = -abs(_parse_int(re.sub(r"<[^>]+>", "", tds[8])))
            s_pct = _parse_pct(re.sub(r"<[^>]+>", "", tds[9]))
            if s_net < 0:
                top_sell.append(
                    {
                        "id": s_id,
                        "name": s_name,
                        "short": short_broker_name(s_name),
                        "foreign": is_foreign_broker(s_id, s_name),
                        "buy": s_buy,
                        "sell": s_sell,
                        "net": s_net,
                        "pct": s_pct,
                    }
                )

    if not top_buy and not top_sell:
        return None

    return {
        "foreign_buy": [b for b in top_buy if b["foreign"]][:5],
        "foreign_sell": [b for b in top_sell if b["foreign"]][:5],
        "domestic_buy": [b for b in top_buy if not b["foreign"]][:5],
        "domestic_sell": [b for b in top_sell if not b["foreign"]][:5],
        "top_buy": top_buy[:8],
        "top_sell": top_sell[:8],
    }


def fetch_stock_brokers(code: str, date_str: str, timeout: int = 12) -> dict[str, Any] | None:
    """Fetch one stock's daily top buying/selling brokers with mirror fallback."""
    params = {"a": code, "e": date_str, "f": date_str}
    for base_url in BROKER_MIRRORS:
        try:
            resp = requests.get(base_url, params=params, headers=HEADERS, timeout=timeout)
            if resp.status_code != 200:
                continue
            html = resp.content.decode("cp950", errors="ignore")
            parsed = parse_broker_html(html)
            if parsed is not None:
                return parsed
        except requests.RequestException:
            continue
    return None


def update_brokers_for_date(
    brokers_dir: Path,
    date_str: str,
    stock_codes: list[str],
    force: bool = False,
    max_workers: int = 4,
) -> dict[str, Any]:
    """Fetch and cache broker breakdowns for a list of top stocks on `date_str`."""
    brokers_dir.mkdir(parents=True, exist_ok=True)
    out_path = brokers_dir / f"{date_str}.json"

    existing_stocks: dict[str, Any] = {}
    if out_path.exists() and not force:
        try:
            cached = json.loads(out_path.read_text(encoding="utf-8"))
            existing_stocks = cached.get("stocks", {})
        except (OSError, ValueError):
            existing_stocks = {}

    to_fetch = [c for c in stock_codes if force or c not in existing_stocks]
    if to_fetch:
        logger.info("Fetching broker breakdowns for %d stocks on %s...", len(to_fetch), date_str)
        fetched_count = 0

        def _worker(code: str) -> tuple[str, dict[str, Any] | None]:
            time.sleep(0.15)
            return code, fetch_stock_brokers(code, date_str)

        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = [pool.submit(_worker, c) for c in to_fetch]
            for fut in as_completed(futures):
                code, res = fut.result()
                if res is not None:
                    existing_stocks[code] = res
                    fetched_count += 1
        logger.info(
            "Broker breakdowns fetched for %s: %d/%d succeeded (total cached=%d)",
            date_str,
            fetched_count,
            len(to_fetch),
            len(existing_stocks),
        )

    payload = {
        "date": date_str,
        "note": (
            "券商分點資料來源為當日公開買賣超前15大券商分點；外資可由外資券商分點辨識。"
            "台灣交易所每日不公開個別投信基金公司下單明細，投信與自營商皆透過本土／外資券商分點下單。"
        ),
        "count": len(existing_stocks),
        "stocks": existing_stocks,
    }
    out_path.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    return payload

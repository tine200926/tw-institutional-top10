"""Multi-day institutional analytics, streak calculation, and static site data builder."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

TAIPEI_TZ = timezone(timedelta(hours=8))

INSTITUTIONS = ("foreign", "trust", "dealer", "total")
INSTITUTION_LABELS = {
    "foreign": "外資",
    "trust": "投信",
    "dealer": "自營商",
    "total": "三大法人合計",
}

WINDOWS = (1, 5, 20)

# Compact columnar row layout written to docs/data/days/YYYY-MM-DD.json
ROW_COLUMNS = [
    "code",
    "name",
    "market",
    "is_etf",
    "close",
    "change_pct",
    "f1_lots",
    "t1_lots",
    "d1_lots",
    "tot1_lots",
    "f5_lots",
    "t5_lots",
    "d5_lots",
    "tot5_lots",
    "f20_lots",
    "t20_lots",
    "d20_lots",
    "tot20_lots",
    "f1_amt",
    "t1_amt",
    "d1_amt",
    "tot1_amt",
    "f5_amt",
    "t5_amt",
    "d5_amt",
    "tot5_amt",
    "f20_amt",
    "t20_amt",
    "d20_amt",
    "tot20_amt",
    "f_streak",
    "t_streak",
    "d_streak",
    "tot_streak",
    "turn1_wan",
    "turn5_wan",
    "turn20_wan",
    "ma5",
    "ma20",
    "vol_ratio",
    "m1_diff",
    "m5_diff",
    "s1_diff",
    "radar_score",
]


def load_margin_days(margin_dir: Path | None) -> dict[str, dict[str, Any]]:
    """Load cached daily margin JSON files keyed by YYYY-MM-DD."""
    if not margin_dir or not margin_dir.exists():
        return {}
    out: dict[str, dict[str, Any]] = {}
    for path in sorted(margin_dir.glob("????-??-??.json")):
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            out[d["date"]] = d
        except (OSError, ValueError):
            continue
    return out


def compute_radar_score(
    *,
    f1_lots: float,
    t1_lots: float,
    f5_lots: float,
    t5_lots: float,
    tot1_lots: float,
    tot1_ratio_pct: float | None,
    tot_streak: int,
    m1_diff: int | None,
    close: float | None,
    ma5: float | None,
    ma20: float | None,
    vol_ratio: float | None,
    change_pct: float,
) -> int:
    """Transparent 0-100 multi-factor institutional strength score."""
    score = 50.0

    # 1. Foreign + Trust combo buy / sell
    if f1_lots > 0 and t1_lots > 0:
        score += 14.0
        if f5_lots > 0 and t5_lots > 0:
            score += 6.0
    elif f1_lots < 0 and t1_lots < 0:
        score -= 14.0
        if f5_lots < 0 and t5_lots < 0:
            score -= 6.0

    # 2. Institutional net-to-turnover ratio
    if tot1_ratio_pct is not None:
        score += max(-12.0, min(12.0, tot1_ratio_pct / 2.0))

    # 3. Consecutive buy/sell streak
    score += max(-10.0, min(10.0, tot_streak * 2.0))

    # 4. Institutional vs retail margin divergence (法人買＋融資減 / 法人賣＋融資增)
    if m1_diff is not None:
        if tot1_lots > 0 and m1_diff < 0:
            score += 8.0
        elif tot1_lots < 0 and m1_diff > 0:
            score -= 8.0

    # 5. Trend filter (MA5 & MA20)
    if close is not None and ma5 is not None and ma20 is not None:
        if close >= ma5 and close >= ma20:
            score += 6.0
        elif close < ma5 and close < ma20:
            score -= 6.0

    # 6. Volume expansion confirmation
    if vol_ratio is not None and vol_ratio >= 1.5:
        if tot1_lots > 0 and change_pct > 0:
            score += 4.0
        elif tot1_lots < 0 and change_pct < 0:
            score -= 4.0

    return int(max(0, min(100, round(score))))


def load_raw_days(raw_dir: Path) -> list[dict[str, Any]]:
    """Load all daily raw JSON files sorted chronologically (oldest -> newest)."""
    if not raw_dir.exists():
        return []
    files = sorted(raw_dir.glob("????-??-??.json"))
    days: list[dict[str, Any]] = []
    for path in files:
        try:
            days.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    days.sort(key=lambda d: d["date"])
    return days


def compute_streak(series: list[int]) -> int:
    """Compute consecutive positive (+k) or negative (-k) streak ending at the last element."""
    if not series:
        return 0
    latest = series[-1]
    if latest == 0:
        return 0
    direction = 1 if latest > 0 else -1
    count = 0
    for val in reversed(series):
        if (direction > 0 and val > 0) or (direction < 0 and val < 0):
            count += 1
        else:
            break
    return count * direction


def _compute_day_summary(stocks_window: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Aggregate market-wide net buy/sell in 億元 (100M NTD) by market and institution."""
    acc: dict[str, dict[str, float]] = {
        "ALL": {inst: 0.0 for inst in INSTITUTIONS},
        "TWSE": {inst: 0.0 for inst in INSTITUTIONS},
        "TPEx": {inst: 0.0 for inst in INSTITUTIONS},
    }
    for s in stocks_window:
        mkt = s.get("market", "TWSE")
        close = s.get("close") or 0.0
        if close <= 0:
            continue
        for inst in INSTITUTIONS:
            amt_ntd = s.get(inst, 0) * close
            acc["ALL"][inst] += amt_ntd
            if mkt in acc:
                acc[mkt][inst] += amt_ntd

    return {
        mkt: {inst: round(val / 1e8, 2) for inst, val in inst_map.items()}
        for mkt, inst_map in acc.items()
    }


def compute_day_analytics(
    raw_days: list[dict[str, Any]],
    target_idx: int,
    margin_by_date: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute full 1D/5D/20D metrics, streaks, MA5/MA20, volume ratio, margin & radar score."""
    target_day = raw_days[target_idx]
    target_date = target_day["date"]
    margin_by_date = margin_by_date or {}

    # Slice up to 20 trading days for rolling windows, and all available days up to target_idx for streaks
    history_up_to = raw_days[: target_idx + 1]
    window_5 = history_up_to[-5:]
    window_20 = history_up_to[-20:]
    # Look back up to 40 trading days for streak calculation
    streak_history = history_up_to[-40:]

    # Track stock metadata + rolling close/volume series for MA5/MA20 & volume ratio
    stock_meta: dict[str, dict[str, Any]] = {}
    closes_20: dict[str, list[float]] = defaultdict(list)
    closes_5: dict[str, list[float]] = defaultdict(list)
    vols_5: dict[str, list[int]] = defaultdict(list)
    vol_today: dict[str, int] = {}

    w5_dates = {d["date"] for d in window_5}
    for day in window_20:
        d_str = day["date"]
        is_w5 = d_str in w5_dates
        for s in day.get("stocks", []):
            code = s["code"]
            close = s.get("close")
            vol = int(s.get("volume") or 0)
            if close is not None and close > 0:
                closes_20[code].append(float(close))
                if is_w5:
                    closes_5[code].append(float(close))
            if is_w5 and vol > 0:
                vols_5[code].append(vol)
            if d_str == target_date:
                vol_today[code] = vol

            prev = stock_meta.get(code)
            stock_meta[code] = {
                "code": code,
                "name": s["name"],
                "market": s["market"],
                "is_etf": bool(s.get("is_etf", False)),
                "close": close if close is not None else (prev["close"] if prev else None),
                "change_pct": s.get("change_pct", 0.0) if d_str == target_date else (prev["change_pct"] if prev else 0.0),
            }

    # Margin 1D and 5D aggregation
    target_margin_day = margin_by_date.get(target_date)
    target_margin_stocks = (target_margin_day or {}).get("stocks", {})
    margin_5d_diff: dict[str, int] = defaultdict(int)
    margin_5d_present: set[str] = set()
    for day in window_5:
        m_day = margin_by_date.get(day["date"])
        if not m_day:
            continue
        for code, m_rec in m_day.get("stocks", {}).items():
            margin_5d_diff[code] += int(m_rec.get("m_diff", 0))
            margin_5d_present.add(code)

    # Index daily values per stock for O(1) lookup
    def aggregate_window(
        days_slice: list[dict[str, Any]],
    ) -> tuple[dict[str, dict[str, int]], dict[str, dict[str, float]], dict[str, float]]:
        shares_sum: dict[str, dict[str, int]] = defaultdict(lambda: {i: 0 for i in INSTITUTIONS})
        amt_sum: dict[str, dict[str, float]] = defaultdict(lambda: {i: 0.0 for i in INSTITUTIONS})
        turn_sum: dict[str, float] = defaultdict(float)
        for day in days_slice:
            for s in day.get("stocks", []):
                code = s["code"]
                close = s.get("close") or 0.0
                turnover = float(s.get("turnover") or 0.0)
                if turnover <= 0 and close > 0:
                    turnover = float(s.get("volume") or 0) * close
                turn_sum[code] += turnover
                sh_map = shares_sum[code]
                am_map = amt_sum[code]
                for inst in INSTITUTIONS:
                    sh = int(s.get(inst, 0))
                    sh_map[inst] += sh
                    if close > 0:
                        am_map[inst] += sh * close
        return shares_sum, amt_sum, turn_sum

    sh1, am1, tu1 = aggregate_window([target_day])
    sh5, am5, tu5 = aggregate_window(window_5)
    sh20, am20, tu20 = aggregate_window(window_20)

    # Build per-day lookup for streak calculation
    streak_maps: list[dict[str, dict[str, int]]] = []
    for day in streak_history:
        dmap: dict[str, dict[str, int]] = {}
        for s in day.get("stocks", []):
            dmap[s["code"]] = {inst: int(s.get(inst, 0)) for inst in INSTITUTIONS}
        streak_maps.append(dmap)

    rows: list[list[Any]] = []
    for code, meta in sorted(stock_meta.items()):
        s1 = sh1.get(code)
        s5 = sh5.get(code)
        s20 = sh20.get(code)

        # Skip completely dormant entries with zero activity across 20D
        if (
            not s20
            and not s1
        ):
            continue

        def lots(m: dict[str, int] | None, inst: str) -> float:
            if not m:
                return 0.0
            return round(m[inst] / 1000.0, 1)

        def amt_wan(m: dict[str, float] | None, inst: str) -> float:
            if not m:
                return 0.0
            # 萬元 (10,000 NTD)
            return round(m[inst] / 10_000.0, 1)

        a1 = am1.get(code)
        a5 = am5.get(code)
        a20 = am20.get(code)

        streaks: dict[str, int] = {}
        for inst in INSTITUTIONS:
            series = [dmap.get(code, {}).get(inst, 0) for dmap in streak_maps]
            streaks[inst] = compute_streak(series)

        t1_wan = round(tu1.get(code, 0.0) / 10_000.0, 1)
        t5_wan = round(tu5.get(code, 0.0) / 10_000.0, 1)
        t20_wan = round(tu20.get(code, 0.0) / 10_000.0, 1)

        c5 = closes_5.get(code) or []
        c20 = closes_20.get(code) or []
        v5 = vols_5.get(code) or []
        ma5 = round(sum(c5) / len(c5), 2) if len(c5) >= 3 else None
        ma20 = round(sum(c20) / len(c20), 2) if len(c20) >= 10 else None
        avg_v5 = (sum(v5) / len(v5)) if v5 else 0.0
        v_today = vol_today.get(code, 0)
        vol_ratio = round(v_today / avg_v5, 2) if (avg_v5 > 0 and v_today > 0) else None

        m_rec = target_margin_stocks.get(code)
        m1_diff = int(m_rec["m_diff"]) if m_rec is not None else None
        s1_diff = int(m_rec["s_diff"]) if m_rec is not None else None
        m5_diff = int(margin_5d_diff[code]) if code in margin_5d_present else None

        f1_l = lots(s1, "foreign")
        t1_l = lots(s1, "trust")
        d1_l = lots(s1, "dealer")
        tot1_l = lots(s1, "total")
        f5_l = lots(s5, "foreign")
        t5_l = lots(s5, "trust")
        tot1_a = amt_wan(a1, "total")
        tot1_ratio = round((tot1_a / t1_wan) * 100.0, 2) if t1_wan > 0 else None

        radar = compute_radar_score(
            f1_lots=f1_l,
            t1_lots=t1_l,
            f5_lots=f5_l,
            t5_lots=t5_l,
            tot1_lots=tot1_l,
            tot1_ratio_pct=tot1_ratio,
            tot_streak=streaks["total"],
            m1_diff=m1_diff,
            close=meta["close"],
            ma5=ma5,
            ma20=ma20,
            vol_ratio=vol_ratio,
            change_pct=meta["change_pct"],
        )

        rows.append(
            [
                code,
                meta["name"],
                meta["market"],
                1 if meta["is_etf"] else 0,
                meta["close"],
                meta["change_pct"],
                f1_l,
                t1_l,
                d1_l,
                tot1_l,
                f5_l,
                t5_l,
                lots(s5, "dealer"),
                lots(s5, "total"),
                lots(s20, "foreign"),
                lots(s20, "trust"),
                lots(s20, "dealer"),
                lots(s20, "total"),
                amt_wan(a1, "foreign"),
                amt_wan(a1, "trust"),
                amt_wan(a1, "dealer"),
                tot1_a,
                amt_wan(a5, "foreign"),
                amt_wan(a5, "trust"),
                amt_wan(a5, "dealer"),
                amt_wan(a5, "total"),
                amt_wan(a20, "foreign"),
                amt_wan(a20, "trust"),
                amt_wan(a20, "dealer"),
                amt_wan(a20, "total"),
                streaks["foreign"],
                streaks["trust"],
                streaks["dealer"],
                streaks["total"],
                t1_wan,
                t5_wan,
                t20_wan,
                ma5,
                ma20,
                vol_ratio,
                m1_diff,
                m5_diff,
                s1_diff,
                radar,
            ]
        )

    # Market summaries in 億元 (1D, 5D, 20D)
    summary_1d = _compute_day_summary(target_day.get("stocks", []))
    summary_5d = _compute_day_summary([s for d in window_5 for s in d.get("stocks", [])])
    summary_20d = _compute_day_summary([s for d in window_20 for s in d.get("stocks", [])])

    return {
        "date": target_date,
        "window_days": {
            "1d": 1,
            "5d": len(window_5),
            "20d": len(window_20),
            "streak_history": len(streak_history),
        },
        "counts": target_day.get("counts", {}),
        "margin_market": (target_margin_day or {}).get("market", {}),
        "summary": {
            "1d": summary_1d,
            "5d": summary_5d,
            "20d": summary_20d,
        },
        "columns": ROW_COLUMNS,
        "rows": rows,
    }


def row_to_dict(row: list[Any]) -> dict[str, Any]:
    """Convert a compact columnar row array into a named dictionary."""
    return dict(zip(ROW_COLUMNS, row))


def get_top_rankings(
    day_analytics: dict[str, Any],
    institution: str = "total",
    window: int = 1,
    metric: str = "lots",
    market: str = "ALL",
    exclude_etf: bool = False,
    limit: int = 10,
) -> dict[str, list[dict[str, Any]]]:
    """Return {'buy': [...], 'sell': [...]} Top-N rankings from computed day analytics."""
    inst_prefix = {
        "foreign": "f",
        "trust": "t",
        "dealer": "d",
        "total": "tot",
    }[institution]
    suffix = "lots" if metric == "lots" else "amt"
    value_key = f"{inst_prefix}{window}_{suffix}"
    lots_key = f"{inst_prefix}{window}_lots"
    amt_key = f"{inst_prefix}{window}_amt"
    streak_key = f"{inst_prefix}_streak"

    idx_market = ROW_COLUMNS.index("market")
    idx_is_etf = ROW_COLUMNS.index("is_etf")
    idx_val = ROW_COLUMNS.index(value_key)

    filtered: list[list[Any]] = []
    for r in day_analytics["rows"]:
        if market != "ALL" and r[idx_market] != market:
            continue
        if exclude_etf and r[idx_is_etf]:
            continue
        if r[idx_val] != 0:
            filtered.append(r)

    buys = sorted((r for r in filtered if r[idx_val] > 0), key=lambda r: r[idx_val], reverse=True)[:limit]
    sells = sorted((r for r in filtered if r[idx_val] < 0), key=lambda r: r[idx_val])[:limit]

    def format_entry(rank: int, r: list[Any]) -> dict[str, Any]:
        d = row_to_dict(r)
        turn_wan = d.get(f"turn{window}_wan", 0.0) or 0.0
        amt_val = d[amt_key]
        ratio_pct = round((amt_val / turn_wan) * 100.0, 2) if turn_wan > 0 else None
        return {
            "rank": rank,
            "code": d["code"],
            "name": d["name"],
            "market": d["market"],
            "is_etf": bool(d["is_etf"]),
            "close": d["close"],
            "change_pct": d["change_pct"],
            "lots": d[lots_key],
            "amount_wan": amt_val,
            "turnover_wan": turn_wan,
            "ratio_pct": ratio_pct,
            "streak": d[streak_key],
            "foreign_1d_lots": d["f1_lots"],
            "trust_1d_lots": d["t1_lots"],
            "dealer_1d_lots": d["d1_lots"],
            "total_1d_lots": d["tot1_lots"],
        }

    return {
        "buy": [format_entry(i + 1, r) for i, r in enumerate(buys)],
        "sell": [format_entry(i + 1, r) for i, r in enumerate(sells)],
    }


def collect_top_stock_codes(day_analytics: dict[str, Any], limit: int = 12) -> list[str]:
    """Collect unique stock codes appearing in Top-N Buy/Sell across institutions, metrics, and scopes."""
    seen: list[str] = []
    seen_set: set[str] = set()
    for inst in INSTITUTIONS:
        for metric in ("lots", "amount"):
            for exclude_etf in (False, True):
                for market in ("ALL", "TWSE", "TPEx"):
                    rankings = get_top_rankings(
                        day_analytics,
                        institution=inst,
                        window=1,
                        metric=metric,
                        market=market,
                        exclude_etf=exclude_etf,
                        limit=limit,
                    )
                    for side in ("buy", "sell"):
                        for item in rankings[side]:
                            code = item["code"]
                            if code not in seen_set:
                                seen_set.add(code)
                                seen.append(code)
    return seen


def build_site_data(
    raw_dir: Path,
    site_data_dir: Path,
    max_days: int = 60,
    margin_dir: Path | None = None,
) -> dict[str, Any]:
    """Generate docs/data/index.json and docs/data/days/YYYY-MM-DD.json for the web dashboard."""
    raw_days = load_raw_days(raw_dir)
    if not raw_days:
        raise RuntimeError(f"No raw daily files found in {raw_dir}")

    margin_by_date = load_margin_days(margin_dir)

    days_dir = site_data_dir / "days"
    days_dir.mkdir(parents=True, exist_ok=True)

    start_idx = max(0, len(raw_days) - max_days)
    trend: list[dict[str, Any]] = []
    available_dates: list[str] = []

    for idx in range(start_idx, len(raw_days)):
        analytics = compute_day_analytics(raw_days, idx, margin_by_date=margin_by_date)
        d_str = analytics["date"]
        available_dates.append(d_str)

        out_file = days_dir / f"{d_str}.json"
        out_file.write_text(
            json.dumps(analytics, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )

        trend.append(
            {
                "date": d_str,
                "ALL": analytics["summary"]["1d"]["ALL"],
                "TWSE": analytics["summary"]["1d"]["TWSE"],
                "TPEx": analytics["summary"]["1d"]["TPEx"],
                "margin": analytics.get("margin_market", {}),
            }
        )

    index_payload = {
        "latest_date": available_dates[-1],
        "generated_at": datetime.now(TAIPEI_TZ).isoformat(timespec="seconds"),
        "dates": list(reversed(available_dates)),
        "total_days": len(available_dates),
        "trend": trend,
    }

    (site_data_dir / "index.json").write_text(
        json.dumps(index_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return index_payload

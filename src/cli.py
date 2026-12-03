"""Command-line interface for Taiwan Stock Institutional Top 10 Tracker."""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import logging
import sys
from datetime import date
from pathlib import Path

from .analytics import (
    build_site_data,
    collect_top_stock_codes,
    compute_day_analytics,
    load_margin_days,
    load_raw_days,
)
from .brokers import update_brokers_for_date
from .exporter import export_csv, export_excel
from .fetcher import update_recent_trading_days
from .futures import update_futures_history
from .margin import update_margin_for_dates
from .notifier import dispatch_notifications, load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = PROJECT_ROOT / "data" / "raw"
MARGIN_DIR = PROJECT_ROOT / "data" / "margin"
FUTURES_CACHE = PROJECT_ROOT / "data" / "futures.json"
SITE_DIR = PROJECT_ROOT / "docs"
SITE_DATA_DIR = SITE_DIR / "data"
BROKERS_DIR = SITE_DATA_DIR / "brokers"
FUTURES_SITE_OUT = SITE_DATA_DIR / "futures.json"
EXPORT_DIR = PROJECT_ROOT / "exports"


def _load_target_analytics(target_date: str) -> dict:
    raw_days = load_raw_days(RAW_DIR)
    if not raw_days:
        raise SystemExit("找不到原始資料，請先執行：python -m src.cli update")

    if target_date == "latest":
        idx = len(raw_days) - 1
    else:
        matches = [i for i, d in enumerate(raw_days) if d["date"] == target_date]
        if not matches:
            avail = ", ".join(d["date"] for d in raw_days[-5:])
            raise SystemExit(f"找不到日期 {target_date} 的資料。近期可用日期：{avail}")
        idx = matches[0]
    margin_by_date = load_margin_days(MARGIN_DIR)
    return compute_day_analytics(raw_days, idx, margin_by_date=margin_by_date)


def cmd_update(args: argparse.Namespace) -> int:
    end_d = date.fromisoformat(args.end_date) if args.end_date else None
    fetched = update_recent_trading_days(
        RAW_DIR,
        trading_days=args.days,
        end_date=end_d,
        force=args.force,
        delay_sec=args.delay,
    )
    print(f"Newly fetched trading days ({len(fetched)}): {', '.join(fetched) if fetched else 'none'}")

    # Update TAIFEX futures barometer (TXF foreign OI & retail MTX long/short ratio)
    if not args.skip_futures:
        fut_payload = update_futures_history(FUTURES_CACHE, FUTURES_SITE_OUT, end_date=end_d)
        print(
            f"TAIFEX futures updated: {len(fut_payload['days'])} trading days, latest = {fut_payload['latest_date']}"
        )

    # Update TWSE + TPEx margin balances for recent trading days (last 7 days for 1D & 5D margin diff)
    if not args.skip_margin:
        raw_days = load_raw_days(RAW_DIR)
        recent_dates = [d["date"] for d in raw_days[-args.margin_days :]]
        fetched_margin = update_margin_for_dates(
            MARGIN_DIR,
            recent_dates,
            force=args.force,
            delay_sec=args.delay,
        )
        print(
            f"Newly fetched margin days ({len(fetched_margin)}): {', '.join(fetched_margin) if fetched_margin else 'none'}"
        )

    index_payload = build_site_data(
        RAW_DIR, SITE_DATA_DIR, max_days=args.max_site_days, margin_dir=MARGIN_DIR
    )
    print(
        f"Site data built: {index_payload['total_days']} trading days, latest = {index_payload['latest_date']}"
    )

    brokers_map = None
    if not args.skip_brokers:
        latest_analytics = _load_target_analytics("latest")
        top_codes = collect_top_stock_codes(latest_analytics, limit=args.broker_top)
        brokers_payload = update_brokers_for_date(
            BROKERS_DIR,
            latest_analytics["date"],
            top_codes,
            force=args.force,
        )
        brokers_map = brokers_payload["stocks"]
        print(
            f"Broker breakdowns updated for {latest_analytics['date']}: {brokers_payload['count']} stocks"
        )

    # Also write latest summary CSV/XLSX into exports/ if requested
    if args.export:
        analytics = _load_target_analytics("latest")
        xlsx_path = export_excel(analytics, EXPORT_DIR, brokers_map=brokers_map)
        csv_path = export_csv(analytics, EXPORT_DIR, brokers_map=brokers_map)
        print(f"Exported: {xlsx_path}")
        print(f"Exported: {csv_path}")

    if args.notify and (fetched or args.notify_always):
        load_dotenv(PROJECT_ROOT / ".env")
        analytics = _load_target_analytics("latest")
        res = dispatch_notifications(
            analytics,
            top_n=args.notify_top,
            exclude_etf=args.exclude_etf,
            dry_run=args.dry_run,
        )
        print("Notification results:", json.dumps(res, ensure_ascii=False))
    elif args.notify and not fetched:
        print("No new trading day fetched today; skipping push notification (use --notify-always to override).")
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    index_payload = build_site_data(
        RAW_DIR, SITE_DATA_DIR, max_days=args.max_site_days, margin_dir=MARGIN_DIR
    )
    print(
        f"Site data rebuilt: {index_payload['total_days']} trading days, latest = {index_payload['latest_date']}"
    )
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    analytics = _load_target_analytics(args.date)
    out_dir = Path(args.output) if args.output else EXPORT_DIR
    formats = ["xlsx", "csv"] if args.format == "both" else [args.format]

    brokers_map = None
    b_path = BROKERS_DIR / f"{analytics['date']}.json"
    if b_path.exists():
        try:
            brokers_map = json.loads(b_path.read_text(encoding="utf-8")).get("stocks")
        except (OSError, ValueError):
            brokers_map = None

    for fmt in formats:
        if fmt == "xlsx":
            path = export_excel(
                analytics,
                out_dir,
                window=args.window,
                metric=args.metric,
                market=args.market,
                exclude_etf=args.exclude_etf,
                limit=args.limit,
                brokers_map=brokers_map,
            )
        else:
            path = export_csv(
                analytics,
                out_dir,
                window=args.window,
                metric=args.metric,
                market=args.market,
                exclude_etf=args.exclude_etf,
                limit=args.limit,
                brokers_map=brokers_map,
            )
        print(f"Exported ({fmt}): {path}")
    return 0


def cmd_notify(args: argparse.Namespace) -> int:
    load_dotenv(PROJECT_ROOT / ".env")
    analytics = _load_target_analytics(args.date)
    res = dispatch_notifications(
        analytics,
        top_n=args.top,
        metric=args.metric,
        exclude_etf=args.exclude_etf,
        dry_run=args.dry_run,
    )
    print("Notification results:", json.dumps(res, ensure_ascii=False))
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(SITE_DIR))
    with http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler) as httpd:
        print(f"Serving dashboard at http://127.0.0.1:{args.port} (Press Ctrl+C to stop)")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nServer stopped.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tw-institutional-top10",
        description="台股三大法人買賣超 Top 10 抓取、統計、匯出與推播工具",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="顯示詳細執行日誌")
    sub = parser.add_subparsers(dest="command", required=True)

    # update
    p_upd = sub.add_parser("update", help="抓取最新（或回補多日）上市/上櫃法人資料並重建網頁資料")
    p_upd.add_argument("--days", type=int, default=25, help="確保至少保留最近幾個交易日（預設 25）")
    p_upd.add_argument("--end-date", type=str, default=None, help="結束日期 YYYY-MM-DD（預設台北今日）")
    p_upd.add_argument("--force", action="store_true", help="強制重新抓取已存在的日期")
    p_upd.add_argument("--delay", type=float, default=2.8, help="每次 TWSE API 請求間隔秒數（預設 2.8）")
    p_upd.add_argument("--max-site-days", type=int, default=60, help="網頁保留最多幾個交易日（預設 60）")
    p_upd.add_argument("--skip-futures", action="store_true", help="略過抓取期交所台指期與小台散戶多空比")
    p_upd.add_argument("--skip-margin", action="store_true", help="略過抓取上市／上櫃融資融券餘額")
    p_upd.add_argument("--margin-days", type=int, default=7, help="回補最近幾個交易日的融資融券（預設 7）")
    p_upd.add_argument("--skip-brokers", action="store_true", help="略過抓取各股主要進出券商分點")
    p_upd.add_argument("--broker-top", type=int, default=12, help="抓取各排行前幾名標的的券商分點（預設 12）")
    p_upd.add_argument("--export", action="store_true", help="更新後同時匯出最新 Excel 與 CSV")
    p_upd.add_argument("--notify", action="store_true", help="有新交易日時發送每日推播")
    p_upd.add_argument("--notify-always", action="store_true", help="即使無新日期也發送推播")
    p_upd.add_argument("--notify-top", type=int, default=5, help="推播顯示前幾名（預設 5）")
    p_upd.add_argument("--exclude-etf", action="store_true", help="推播時排除 ETF/ETN")
    p_upd.add_argument("--dry-run", action="store_true", help="僅列印推播內容，不實際發送")
    p_upd.set_defaults(func=cmd_update)

    # build
    p_bld = sub.add_parser("build", help="從 data/raw 重建 docs/data 靜態網站 JSON")
    p_bld.add_argument("--max-site-days", type=int, default=60)
    p_bld.set_defaults(func=cmd_build)

    # export
    p_exp = sub.add_parser("export", help="匯出 Excel (.xlsx) 或 CSV 報表")
    p_exp.add_argument("--date", default="latest", help="日期 YYYY-MM-DD 或 latest（預設 latest）")
    p_exp.add_argument("--format", choices=["xlsx", "csv", "both"], default="both")
    p_exp.add_argument("--window", type=int, choices=[1, 5, 20], default=1, help="統計期間：1/5/20 日")
    p_exp.add_argument("--metric", choices=["lots", "amount"], default="lots", help="排序依據：張數或估計金額")
    p_exp.add_argument("--market", choices=["ALL", "TWSE", "TPEx"], default="ALL", help="市場篩選")
    p_exp.add_argument("--exclude-etf", action="store_true", help="排除 ETF/ETN")
    p_exp.add_argument("--limit", type=int, default=10, help="Top N 名次（預設 10）")
    p_exp.add_argument("--output", default=None, help="輸出目錄（預設 exports/）")
    p_exp.set_defaults(func=cmd_export)

    # notify
    p_not = sub.add_parser("notify", help="發送每日法人推播（或 --dry-run 預覽）")
    p_not.add_argument("--date", default="latest")
    p_not.add_argument("--top", type=int, default=5)
    p_not.add_argument("--metric", choices=["lots", "amount"], default="lots")
    p_not.add_argument("--exclude-etf", action="store_true")
    p_not.add_argument("--dry-run", action="store_true")
    p_not.set_defaults(func=cmd_notify)

    # serve
    p_srv = sub.add_parser("serve", help="啟動本機靜態伺服器預覽互動儀表板")
    p_srv.add_argument("--port", type=int, default=8080)
    p_srv.set_defaults(func=cmd_serve)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

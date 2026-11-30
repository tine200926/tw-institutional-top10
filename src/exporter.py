"""Export institutional Top 10 rankings to styled Excel (.xlsx) and UTF-8-BOM CSV."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .analytics import INSTITUTION_LABELS, INSTITUTIONS, get_top_rankings


def _format_streak(val: int) -> str:
    if val > 0:
        return f"連買 {val} 日"
    if val < 0:
        return f"連賣 {abs(val)} 日"
    return "-"


def _format_broker_summary(brokers_map: dict[str, Any] | None, code: str, side: str) -> str:
    if not brokers_map or code not in brokers_map:
        return ""
    entry = brokers_map[code]
    foreign_list = entry.get("foreign_buy" if side == "buy" else "foreign_sell") or []
    domestic_list = entry.get("domestic_buy" if side == "buy" else "domestic_sell") or []
    parts: list[str] = []
    if foreign_list:
        f_txt = "、".join(f"{b['name']}({b['net']:+,})" for b in foreign_list[:3])
        parts.append(f"外資:{f_txt}")
    if domestic_list:
        d_txt = "、".join(f"{b['name']}({b['net']:+,})" for b in domestic_list[:3])
        parts.append(f"本土:{d_txt}")
    return " / ".join(parts)


def export_csv(
    day_analytics: dict[str, Any],
    output_dir: Path,
    window: int = 1,
    metric: str = "lots",
    market: str = "ALL",
    exclude_etf: bool = False,
    limit: int = 10,
    brokers_map: dict[str, Any] | None = None,
) -> Path:
    """Export all 4 institutions Buy/Sell Top-N into a single Excel-friendly UTF-8-BOM CSV."""
    output_dir.mkdir(parents=True, exist_ok=True)
    date_str = day_analytics["date"]
    scope_tag = "stocks" if exclude_etf else "all"
    out_path = output_dir / f"tw_insti_top{limit}_{date_str}_{window}d_{metric}_{market}_{scope_tag}.csv"

    headers = [
        "日期",
        "法人",
        "方向",
        "名次",
        "代碼",
        "名稱",
        "市場",
        "收盤價",
        "漲跌幅(%)",
        f"近{window}日買賣超(張)",
        f"近{window}日估計金額(萬元)",
        "佔總額比(%)",
        "連買/連賣",
        "主要進出券商(外資/本土)",
    ]

    with out_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        for inst in INSTITUTIONS:
            rankings = get_top_rankings(
                day_analytics,
                institution=inst,
                window=window,
                metric=metric,
                market=market,
                exclude_etf=exclude_etf,
                limit=limit,
            )
            for side_key, side_label in (("buy", "買超"), ("sell", "賣超")):
                for row in rankings[side_key]:
                    writer.writerow(
                        [
                            date_str,
                            INSTITUTION_LABELS[inst],
                            side_label,
                            row["rank"],
                            row["code"],
                            row["name"],
                            "上市" if row["market"] == "TWSE" else "上櫃",
                            row["close"] if row["close"] is not None else "",
                            row["change_pct"],
                            row["lots"],
                            row["amount_wan"],
                            row["ratio_pct"] if row["ratio_pct"] is not None else "",
                            _format_streak(row["streak"]),
                            _format_broker_summary(brokers_map, row["code"], side_key),
                        ]
                    )
    return out_path


def export_excel(
    day_analytics: dict[str, Any],
    output_dir: Path,
    window: int = 1,
    metric: str = "lots",
    market: str = "ALL",
    exclude_etf: bool = False,
    limit: int = 10,
    brokers_map: dict[str, Any] | None = None,
) -> Path:
    """Export a styled multi-sheet Excel (.xlsx) workbook with Summary + per-institution Top 10 sheets."""
    output_dir.mkdir(parents=True, exist_ok=True)
    date_str = day_analytics["date"]
    scope_tag = "stocks" if exclude_etf else "all"
    out_path = output_dir / f"tw_insti_top{limit}_{date_str}_{window}d_{metric}_{market}_{scope_tag}.xlsx"

    wb = Workbook()
    # Styles (Taiwan convention: Red = Buy/Up, Green = Sell/Down)
    header_fill = PatternFill("solid", fgColor="1E293B")
    buy_title_fill = PatternFill("solid", fgColor="991B1B")
    sell_title_fill = PatternFill("solid", fgColor="166534")
    zebra_fill = PatternFill("solid", fgColor="F8FAFC")
    white_font = Font(name="Microsoft JhengHei", size=11, bold=True, color="FFFFFF")
    title_font = Font(name="Microsoft JhengHei", size=13, bold=True, color="0F172A")
    body_font = Font(name="Microsoft JhengHei", size=10, color="0F172A")
    red_font = Font(name="Microsoft JhengHei", size=10, bold=True, color="DC2626")
    green_font = Font(name="Microsoft JhengHei", size=10, bold=True, color="15803D")
    thin_border = Border(
        left=Side(style="thin", color="E2E8F0"),
        right=Side(style="thin", color="E2E8F0"),
        top=Side(style="thin", color="E2E8F0"),
        bottom=Side(style="thin", color="E2E8F0"),
    )

    # Sheet 1: 市場總覽
    ws_sum = wb.active
    ws_sum.title = "市場總覽"
    metric_label = "張數" if metric == "lots" else "估計金額"
    market_label = {"ALL": "上市＋上櫃", "TWSE": "上市 (TWSE)", "TPEx": "上櫃 (TPEx)"}.get(market, market)
    ws_sum["A1"] = f"台股三大法人買賣超報表（{date_str}）"
    ws_sum["A1"].font = title_font
    ws_sum["A2"] = f"統計期間：近 {window} 日 ｜ 排序指標：{metric_label} ｜ 市場：{market_label} ｜ {'排除 ETF' if exclude_etf else '含 ETF'}"
    ws_sum["A2"].font = body_font

    sum_headers = ["統計期間", "市場", "外資 (億元)", "投信 (億元)", "自營商 (億元)", "三大法人合計 (億元)"]
    for col_idx, h in enumerate(sum_headers, start=1):
        c = ws_sum.cell(row=4, column=col_idx, value=h)
        c.fill = header_fill
        c.font = white_font
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = thin_border

    r_idx = 5
    for w_key, w_label in (("1d", "單日"), ("5d", "近 5 日"), ("20d", "近 20 日")):
        w_sum = day_analytics["summary"].get(w_key, {})
        for m_key, m_label in (("ALL", "全市場"), ("TWSE", "上市"), ("TPEx", "上櫃")):
            m_data = w_sum.get(m_key, {})
            vals = [
                w_label,
                m_label,
                m_data.get("foreign", 0.0),
                m_data.get("trust", 0.0),
                m_data.get("dealer", 0.0),
                m_data.get("total", 0.0),
            ]
            for c_idx, val in enumerate(vals, start=1):
                cell = ws_sum.cell(row=r_idx, column=c_idx, value=val)
                cell.border = thin_border
                if c_idx <= 2:
                    cell.font = body_font
                    cell.alignment = Alignment(horizontal="center")
                else:
                    cell.number_format = "+#,##0.00;-#,##0.00;0.00"
                    cell.font = red_font if val > 0 else (green_font if val < 0 else body_font)
                    cell.alignment = Alignment(horizontal="right")
            r_idx += 1

    # Sheets 2-5: Per-institution Buy & Sell Top N
    table_headers = [
        "名次",
        "代碼",
        "名稱",
        "市場",
        "收盤價",
        "漲跌幅(%)",
        f"近{window}日買賣超(張)",
        f"近{window}日金額(萬元)",
        "佔總額比(%)",
        "連買/連賣",
        "主要進出券商（外資 / 本土）",
    ]

    for inst in INSTITUTIONS:
        ws = wb.create_sheet(title=INSTITUTION_LABELS[inst])
        rankings = get_top_rankings(
            day_analytics,
            institution=inst,
            window=window,
            metric=metric,
            market=market,
            exclude_etf=exclude_etf,
            limit=limit,
        )

        curr_row = 1
        for side_key, side_title, fill in (
            ("buy", f"{INSTITUTION_LABELS[inst]} 買超 Top {limit}（{date_str} / 近{window}日 / {metric_label}）", buy_title_fill),
            ("sell", f"{INSTITUTION_LABELS[inst]} 賣超 Top {limit}（{date_str} / 近{window}日 / {metric_label}）", sell_title_fill),
        ):
            ws.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=len(table_headers))
            banner = ws.cell(row=curr_row, column=1, value=side_title)
            banner.fill = fill
            banner.font = white_font
            banner.alignment = Alignment(horizontal="left", vertical="center")
            ws.row_dimensions[curr_row].height = 24
            curr_row += 1

            for col_idx, h in enumerate(table_headers, start=1):
                c = ws.cell(row=curr_row, column=col_idx, value=h)
                c.fill = header_fill
                c.font = white_font
                c.alignment = Alignment(horizontal="center", vertical="center")
                c.border = thin_border
            curr_row += 1

            for row_num, item in enumerate(rankings[side_key]):
                row_vals = [
                    item["rank"],
                    item["code"],
                    item["name"],
                    "上市" if item["market"] == "TWSE" else "上櫃",
                    item["close"] if item["close"] is not None else "-",
                    item["change_pct"],
                    item["lots"],
                    item["amount_wan"],
                    item["ratio_pct"] if item["ratio_pct"] is not None else "-",
                    _format_streak(item["streak"]),
                    _format_broker_summary(brokers_map, item["code"], side_key),
                ]
                for col_idx, val in enumerate(row_vals, start=1):
                    c = ws.cell(row=curr_row, column=col_idx, value=val)
                    c.border = thin_border
                    if row_num % 2 == 1:
                        c.fill = zebra_fill

                    if col_idx in (1, 2, 4, 10):
                        c.alignment = Alignment(horizontal="center")
                        c.font = body_font
                    elif col_idx in (3, 11):
                        c.alignment = Alignment(horizontal="left")
                        c.font = body_font
                    elif col_idx == 5:
                        c.alignment = Alignment(horizontal="right")
                        c.font = body_font
                        if isinstance(val, (int, float)):
                            c.number_format = "#,##0.00"
                    elif col_idx in (6, 9):
                        c.alignment = Alignment(horizontal="right")
                        if isinstance(val, (int, float)):
                            c.number_format = "+0.00;-0.00;0.00"
                            c.font = red_font if val > 0 else (green_font if val < 0 else body_font)
                        else:
                            c.font = body_font
                    else:
                        c.alignment = Alignment(horizontal="right")
                        c.number_format = "+#,##0.0;-#,##0.0;0.0"
                        c.font = red_font if val > 0 else (green_font if val < 0 else body_font)
                curr_row += 1

            curr_row += 1  # Blank spacer row between Buy & Sell

        # Auto-fit column widths nicely
        col_widths = [7, 10, 18, 8, 10, 12, 18, 18, 13, 14, 48]
        for idx, width in enumerate(col_widths, start=1):
            ws.column_dimensions[get_column_letter(idx)].width = width

    for idx, width in enumerate([12, 12, 16, 16, 16, 20], start=1):
        ws_sum.column_dimensions[get_column_letter(idx)].width = width

    wb.save(out_path)
    return out_path

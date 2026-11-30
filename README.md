# 台股三大法人買賣超 Top 10 追蹤系統 (`tw-institutional-top10`)

純靜態互動式儀表板 ＋ Python 盤後資料管線 ＋ GitHub Actions 每日自動更新與推播。

## 功能特色

- **完整涵蓋上市（TWSE）＋上櫃（TPEx）**：自動抓取每日盤後三大法人買賣超與收盤價／漲跌幅。
- **四大法人視角**：外資、投信、自營商、三大法人合計，各自呈現買超 Top 10 / 20 與賣超 Top 10 / 20。
- **多元篩選與排序**：
  - 排序切換：**張數** / **估計金額**（以每日收盤價估算）
  - 統計期間：**單日** / **近 5 日累計** / **近 20 日累計**
  - 市場篩選：**全市場** / **上市** / **上櫃**
  - 標的過濾：**含 ETF** / **僅個股**（排除 `00` 開頭 ETF／ETN）
- **連買／連賣天數統計**：自動追蹤個股連買、連賣天數，並提供焦點排行與個股籌碼快查。
- **報表匯出**：網頁一鍵下載 UTF-8-BOM CSV，本機 CLI 支援匯出多工作表排版 **Excel (`.xlsx`)** 與 **CSV**。
- **每日自動更新與推播**：GitHub Actions 每個交易日 17:15（台北時間）自動抓取、更新靜態網站資料，並支援 **Telegram / Discord / LINE Messaging API / Email (SMTP)** 推播。

## 快速開始（本機）

### 1. 安裝套件

```bash
pip install -r requirements.txt
```

### 2. 抓取資料並建立網頁資料

```bash
# 抓取／補齊最近 25 個交易日（讓 5日、20日累計與連買賣天數立即可用）
python -m src.cli update --days 25
```

### 3. 啟動本機網頁儀表板預覽

```bash
python -m src.cli serve --port 8080
```
接著用瀏覽器開啟 `http://127.0.0.1:8080`。

### 4. 匯出 Excel / CSV 報表

```bash
# 預設匯出最新交易日（同時產生 .xlsx 與 .csv 到 exports/）
python -m src.cli export

# 進階範例：近 5 日、依估計金額排序、排除 ETF、僅匯出 Excel
python -m src.cli export --window 5 --metric amount --exclude-etf --format xlsx
```

### 5. 測試推播內容

```bash
# 預覽每日推播摘要（不實際發送）
python -m src.cli notify --dry-run
```

## 設定每日自動推播（GitHub Secrets）

到 GitHub Repo 的 **Settings → Secrets and variables → Actions → New repository secret**，依你想使用的管道填入（未填寫的管道會自動略過）：

| 推播管道 | 需要的 Secrets |
|---|---|
| **Telegram** | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` |
| **Discord** | `DISCORD_WEBHOOK_URL` |
| **LINE Messaging API** | `LINE_CHANNEL_ACCESS_TOKEN`（選填 `LINE_TO_ID`；留空則廣播給所有好友） |
| **Email (SMTP)** | `SMTP_HOST`（預設 `smtp.gmail.com`）, `SMTP_PORT`（預設 `587`）, `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_TO` |
| **儀表板網址（選填）** | `DASHBOARD_URL`（會附在推播訊息最下方） |

> 本機測試時可複製 `.env.example` 為 `.env` 並填入上述變數。

## 部署靜態網頁（私人倉庫可用方案）

因為本倉庫設為 **Private**：
- **Cloudflare Pages（推薦免費）**：連結 `tine200926/tw-institutional-top10`，Build command 留空，Build output directory 填 `docs`。每次 GitHub Actions 推送新資料就會自動重新部署。
- **Vercel（免費）**：匯入私人倉庫，Output Directory 設為 `docs`。
- **GitHub Pages**：若未來將倉庫改為 Public（或升級 GitHub Pro），到 **Settings → Pages → Source: Deploy from a branch → `main` / `/docs`** 即可。

## 專案結構

```text
tw-institutional-top10/
├── .github/workflows/daily-update.yml  # 平日 17:15 自動更新與推播排程
├── data/raw/                           # 每日原始標準化 JSON
├── docs/                               # 純靜態互動儀表板（可直接部署）
│   ├── index.html
│   ├── style.css
│   ├── app.js
│   └── data/                           # 預先計算好的 index.json 與每日資料
├── exports/                            # 本機匯出的 .xlsx / .csv 報表
├── src/
│   ├── fetcher.py                      # TWSE + TPEx 盤後資料抓取器
│   ├── analytics.py                    # 單日/5日/20日統計、連買賣計算
│   ├── exporter.py                     # Excel (.xlsx) 與 CSV 匯出器
│   ├── notifier.py                     # Telegram / Discord / LINE / Email 推播
│   └── cli.py                          # 命令列入口
└── tests/test_analytics.py             # 單元測試
```

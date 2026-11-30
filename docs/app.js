(() => {
  const INST_META = {
    foreign: { label: "外資", prefix: "f" },
    trust: { label: "投信", prefix: "t" },
    dealer: { label: "自營商", prefix: "d" },
    total: { label: "三大法人合計", prefix: "tot" },
  };

  const MARKET_LABELS = {
    ALL: "全市場（上市＋上櫃）",
    TWSE: "上市 (TWSE)",
    TPEx: "上櫃 (TPEx)",
  };

  const state = {
    index: null,
    dayCache: new Map(),
    currentDay: null,
    date: null,
    institution: "foreign",
    window: 1,
    metric: "lots",
    market: "ALL",
    excludeEtf: false,
    limit: 10,
    searchQuery: "",
  };

  const $ = (id) => document.getElementById(id);

  // Formatters
  function fmtNum(n, digits = 0) {
    if (n === null || n === undefined || Number.isNaN(n)) return "-";
    return Number(n).toLocaleString("zh-TW", {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    });
  }

  function fmtSigned(n, digits = 0) {
    if (n === null || n === undefined || Number.isNaN(n)) return "-";
    const sign = n > 0 ? "+" : "";
    return sign + fmtNum(n, digits);
  }

  function fmtAmountWan(wan) {
    if (wan === null || wan === undefined) return "-";
    const abs = Math.abs(wan);
    const sign = wan > 0 ? "+" : wan < 0 ? "-" : "";
    if (abs >= 10000) {
      return `${sign}${(abs / 10000).toFixed(2)} 億`;
    }
    return `${sign}${fmtNum(abs, 0)} 萬`;
  }

  function fmtYi(yi) {
    const sign = yi > 0 ? "+" : "";
    return `${sign}${fmtNum(yi, 2)} 億`;
  }

  function colorClass(val) {
    if (val > 0) return "text-buy";
    if (val < 0) return "text-sell";
    return "text-muted";
  }

  function streakBadge(streak) {
    if (streak >= 2) {
      return `<span class="streak-pill buy">連買 ${streak} 日</span>`;
    }
    if (streak <= -2) {
      return `<span class="streak-pill sell">連賣 ${Math.abs(streak)} 日</span>`;
    }
    if (streak === 1) return `<span class="text-buy">買 1 日</span>`;
    if (streak === -1) return `<span class="text-sell">賣 1 日</span>`;
    return `<span class="text-muted">-</span>`;
  }

  function parseRows(dayData) {
    const cols = dayData.columns;
    return dayData.rows.map((r) => {
      const obj = {};
      for (let i = 0; i < cols.length; i++) obj[cols[i]] = r[i];
      return obj;
    });
  }

  function showStatus(msg, isError = false) {
    const el = $("statusBanner");
    el.textContent = msg;
    el.className = "status-banner" + (isError ? " error" : "");
    el.classList.remove("hidden");
  }

  function hideStatus() {
    $("statusBanner").classList.add("hidden");
  }

  async function fetchJson(url) {
    const resp = await fetch(url, { cache: "no-cache" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status} (${url})`);
    return resp.json();
  }

  async function loadDay(dateStr) {
    if (!state.dayCache.has(dateStr)) {
      showStatus(`載入 ${dateStr} 籌碼資料中...`);
      const raw = await fetchJson(`data/days/${dateStr}.json`);
      raw._parsed = parseRows(raw);
      state.dayCache.set(dateStr, raw);
      hideStatus();
    }
    state.date = dateStr;
    state.currentDay = state.dayCache.get(dateStr);
    $("dateSelect").value = dateStr;
    updateDateNavButtons();
    renderAll();
  }

  function updateDateNavButtons() {
    if (!state.index) return;
    const dates = state.index.dates; // newest -> oldest
    const idx = dates.indexOf(state.date);
    $("btnNextDate").disabled = idx <= 0;
    $("btnPrevDate").disabled = idx < 0 || idx >= dates.length - 1;
  }

  function getFilteredRows() {
    if (!state.currentDay) return [];
    return state.currentDay._parsed.filter((row) => {
      if (state.market !== "ALL" && row.market !== state.market) return false;
      if (state.excludeEtf && row.is_etf) return false;
      return true;
    });
  }

  function getMetricKeys() {
    const p = INST_META[state.institution].prefix;
    const w = state.window;
    return {
      lotsKey: `${p}${w}_lots`,
      amtKey: `${p}${w}_amt`,
      sortKey: state.metric === "lots" ? `${p}${w}_lots` : `${p}${w}_amt`,
      streakKey: `${p}_streak`,
    };
  }

  function renderKPIs() {
    const day = state.currentDay;
    const wKey = `${state.window}d`;
    const wSummary = day.summary[wKey] || day.summary["1d"];
    const mSummary = wSummary[state.market] || wSummary.ALL;
    const twseSummary = wSummary.TWSE || {};
    const tpexSummary = wSummary.TPEx || {};
    const actualDays = day.window_days ? day.window_days[wKey] : state.window;
    const windowTag = state.window === 1 ? "單日" : `近 ${actualDays} 日`;

    const html = Object.entries(INST_META)
      .map(([key, meta]) => {
        const val = mSummary[key] ?? 0;
        const active = key === state.institution ? "active" : "";
        const subHtml =
          state.market === "ALL"
            ? `<div class="kpi-sub">
                 <span>上市 <b class="${colorClass(twseSummary[key])}">${fmtYi(twseSummary[key] ?? 0)}</b></span>
                 <span>上櫃 <b class="${colorClass(tpexSummary[key])}">${fmtYi(tpexSummary[key] ?? 0)}</b></span>
               </div>`
            : `<div class="kpi-sub"><span>${MARKET_LABELS[state.market]}</span></div>`;

        return `
          <div class="kpi-card ${active}" data-inst="${key}">
            <div class="kpi-top">
              <span class="kpi-label">${meta.label}</span>
              <span class="kpi-tag">${windowTag}</span>
            </div>
            <div class="kpi-value ${colorClass(val)}">${fmtYi(val)}</div>
            ${subHtml}
          </div>
        `;
      })
      .join("");

    const grid = $("kpiGrid");
    grid.innerHTML = html;
    grid.querySelectorAll(".kpi-card").forEach((card) => {
      card.addEventListener("click", () => {
        state.institution = card.dataset.inst;
        syncSegGroup("instTabs", state.institution);
        renderAll();
      });
    });
  }

  function renderRankingTable(tbodyId, items, side, sortKey, lotsKey, amtKey, streakKey) {
    const tbody = $(tbodyId);
    if (!items.length) {
      tbody.innerHTML = `<tr><td colspan="6" class="empty-cell">此篩選條件下無資料</td></tr>`;
      return;
    }
    const maxAbs = Math.max(...items.map((x) => Math.abs(x[sortKey])), 1);

    tbody.innerHTML = items
      .map((item, idx) => {
        const rank = idx + 1;
        const pctWidth = Math.max(6, Math.round((Math.abs(item[sortKey]) / maxAbs) * 100));
        const valColor = side === "buy" ? "text-buy" : "text-sell";
        const mktBadge =
          item.market === "TPEx"
            ? `<span class="mini-tag tpex">上櫃</span>`
            : `<span class="mini-tag">上市</span>`;
        const etfBadge = item.is_etf ? `<span class="mini-tag etf">ETF</span>` : "";
        const closeText = item.close !== null ? fmtNum(item.close, 2) : "-";
        const chgText = `${fmtSigned(item.change_pct, 2)}%`;

        return `
          <tr data-code="${item.code}">
            <td class="col-rank"><span class="rank-badge ${rank <= 3 ? "top3" : ""}">${rank}</span></td>
            <td>
              <div class="stock-cell">
                <div class="stock-main">
                  <span class="stock-code">${item.code}</span>
                  <span class="stock-name">${item.name}</span>
                  ${mktBadge}${etfBadge}
                </div>
              </div>
            </td>
            <td class="num">
              <div>${closeText}</div>
              <span class="price-sub ${colorClass(item.change_pct)}">${chgText}</span>
            </td>
            <td class="num bar-cell">
              <div class="${valColor}"><strong>${fmtSigned(Math.round(item[lotsKey]))}</strong></div>
              ${
                state.metric === "lots"
                  ? `<div class="bar-track"><div class="bar-fill ${side}" style="width:${pctWidth}%"></div></div>`
                  : ""
              }
            </td>
            <td class="num bar-cell">
              <div class="${valColor}">${fmtAmountWan(item[amtKey])}</div>
              ${
                state.metric === "amount"
                  ? `<div class="bar-track"><div class="bar-fill ${side}" style="width:${pctWidth}%"></div></div>`
                  : ""
              }
            </td>
            <td class="center">${streakBadge(item[streakKey])}</td>
          </tr>
        `;
      })
      .join("");

    tbody.querySelectorAll("tr[data-code]").forEach((tr) => {
      tr.addEventListener("click", () => openStockModal(tr.dataset.code));
    });
  }

  function renderRankings() {
    const rows = getFilteredRows();
    const { lotsKey, amtKey, sortKey, streakKey } = getMetricKeys();
    const instLabel = INST_META[state.institution].label;
    const winLabel = state.window === 1 ? "單日" : `近 ${state.window} 日`;
    const metLabel = state.metric === "lots" ? "依張數排序" : "依估計金額排序";
    const metaText = `${state.date}・${winLabel}・${metLabel}・${MARKET_LABELS[state.market]}${state.excludeEtf ? "・排除 ETF" : ""}`;

    $("buyTitle").textContent = `${instLabel} 買超 Top ${state.limit}`;
    $("sellTitle").textContent = `${instLabel} 賣超 Top ${state.limit}`;
    $("buyMeta").textContent = metaText;
    $("sellMeta").textContent = metaText;

    const buys = rows
      .filter((r) => r[sortKey] > 0)
      .sort((a, b) => b[sortKey] - a[sortKey])
      .slice(0, state.limit);

    const sells = rows
      .filter((r) => r[sortKey] < 0)
      .sort((a, b) => a[sortKey] - b[sortKey])
      .slice(0, state.limit);

    renderRankingTable("buyTableBody", buys, "buy", sortKey, lotsKey, amtKey, streakKey);
    renderRankingTable("sellTableBody", sells, "sell", sortKey, lotsKey, amtKey, streakKey);
  }

  function renderTrendChart() {
    const wrap = $("trendChart");
    const trend = (state.index?.trend || []).slice(-20);
    const instLabel = INST_META[state.institution].label;
    $("trendTitle").textContent = `${instLabel} 近 ${trend.length} 日買賣超趨勢（${MARKET_LABELS[state.market]}・億元）`;

    if (!trend.length) {
      wrap.innerHTML = `<p class="empty-cell">尚無趨勢資料</p>`;
      return;
    }

    const values = trend.map((t) => (t[state.market] || t.ALL)[state.institution] ?? 0);
    const maxAbs = Math.max(...values.map((v) => Math.abs(v)), 1);

    const W = 640;
    const H = 220;
    const padL = 48;
    const padR = 14;
    const padT = 18;
    const padB = 34;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    const midY = padT + plotH / 2;
    const step = plotW / trend.length;
    const barW = Math.max(8, step * 0.62);

    const bars = trend
      .map((t, i) => {
        const val = values[i];
        const barH = Math.max(2, (Math.abs(val) / maxAbs) * (plotH / 2 - 4));
        const x = padL + i * step + (step - barW) / 2;
        const y = val >= 0 ? midY - barH : midY;
        const fill = val >= 0 ? "var(--buy-strong)" : "var(--sell-strong)";
        const isSelected = t.date === state.date;
        const opacity = isSelected ? "1" : "0.82";
        const stroke = isSelected ? `stroke="var(--accent)" stroke-width="2"` : "";
        const label =
          i === 0 || i === trend.length - 1 || i % Math.ceil(trend.length / 6) === 0
            ? `<text x="${x + barW / 2}" y="${H - 10}" text-anchor="middle" fill="var(--text-muted)" font-size="10">${t.date.slice(5)}</text>`
            : "";

        return `
          <g class="trend-bar" data-date="${t.date}" data-val="${val}">
            <rect x="${x}" y="${y}" width="${barW}" height="${barH}" rx="3" fill="${fill}" opacity="${opacity}" ${stroke} style="cursor:pointer" />
            ${label}
          </g>
        `;
      })
      .join("");

    wrap.innerHTML = `
      <div class="chart-tooltip hidden" id="chartTooltip"></div>
      <svg class="chart-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
        <line x1="${padL}" y1="${padT}" x2="${W - padR}" y2="${padT}" stroke="var(--border)" stroke-dasharray="3,3" />
        <line x1="${padL}" y1="${midY}" x2="${W - padR}" y2="${midY}" stroke="var(--text-muted)" stroke-opacity="0.5" />
        <line x1="${padL}" y1="${padT + plotH}" x2="${W - padR}" y2="${padT + plotH}" stroke="var(--border)" stroke-dasharray="3,3" />
        <text x="${padL - 6}" y="${padT + 4}" text-anchor="end" fill="var(--text-muted)" font-size="10">+${Math.round(maxAbs)}</text>
        <text x="${padL - 6}" y="${midY + 4}" text-anchor="end" fill="var(--text-muted)" font-size="10">0</text>
        <text x="${padL - 6}" y="${padT + plotH + 4}" text-anchor="end" fill="var(--text-muted)" font-size="10">-${Math.round(maxAbs)}</text>
        ${bars}
      </svg>
    `;

    const tooltip = $("chartTooltip");
    wrap.querySelectorAll(".trend-bar").forEach((g) => {
      g.addEventListener("mousemove", (ev) => {
        const rect = wrap.getBoundingClientRect();
        const d = g.dataset.date;
        const v = Number(g.dataset.val);
        tooltip.innerHTML = `<strong>${d}</strong><br/><span class="${colorClass(v)}">${fmtYi(v)}</span>`;
        tooltip.classList.remove("hidden");
        tooltip.style.left = `${Math.min(ev.clientX - rect.left + 12, rect.width - 130)}px`;
        tooltip.style.top = `${Math.max(ev.clientY - rect.top - 48, 6)}px`;
      });
      g.addEventListener("mouseleave", () => tooltip.classList.add("hidden"));
      g.addEventListener("click", () => {
        const d = g.dataset.date;
        if (d && d !== state.date) loadDay(d);
      });
    });
  }

  function renderStreaks() {
    const rows = getFilteredRows();
    const { lotsKey, streakKey } = getMetricKeys();
    const instLabel = INST_META[state.institution].label;
    $("streakTitle").textContent = `${instLabel} 連買／連賣天數焦點`;

    const buyStreaks = rows
      .filter((r) => r[streakKey] >= 2)
      .sort((a, b) => b[streakKey] - a[streakKey] || b[lotsKey] - a[lotsKey])
      .slice(0, 8);

    const sellStreaks = rows
      .filter((r) => r[streakKey] <= -2)
      .sort((a, b) => a[streakKey] - b[streakKey] || a[lotsKey] - b[lotsKey])
      .slice(0, 8);

    const renderList = (elId, items, side) => {
      const ul = $(elId);
      if (!items.length) {
        ul.innerHTML = `<li class="text-muted">無符合資料</li>`;
        return;
      }
      ul.innerHTML = items
        .map(
          (r) => `
            <li class="streak-item" data-code="${r.code}">
              <div>
                <strong>${r.code}</strong> ${r.name}
                <span class="text-muted" style="font-size:11.5px">(${fmtSigned(Math.round(r[lotsKey]))}張)</span>
              </div>
              <span class="streak-pill ${side}">${side === "buy" ? "連買" : "連賣"} ${Math.abs(r[streakKey])} 日</span>
            </li>
          `
        )
        .join("");

      ul.querySelectorAll("li[data-code]").forEach((li) => {
        li.addEventListener("click", () => openStockModal(li.dataset.code));
      });
    };

    renderList("buyStreakList", buyStreaks, "buy");
    renderList("sellStreakList", sellStreaks, "sell");
  }

  function renderSearch() {
    const q = state.searchQuery.trim().toLowerCase();
    const tbody = $("searchTableBody");
    if (!q) {
      tbody.innerHTML = `<tr><td colspan="9" class="empty-cell">輸入代碼或名稱開始查詢，或點擊上方任一排行個股查看詳細資料。</td></tr>`;
      return;
    }

    const matches = state.currentDay._parsed
      .filter((r) => r.code.toLowerCase().includes(q) || r.name.toLowerCase().includes(q))
      .slice(0, 30);

    if (!matches.length) {
      tbody.innerHTML = `<tr><td colspan="9" class="empty-cell">找不到符合「${state.searchQuery}」的標的</td></tr>`;
      return;
    }

    tbody.innerHTML = matches
      .map(
        (r) => `
          <tr data-code="${r.code}">
            <td>
              <strong>${r.code}</strong> ${r.name}
              <span class="mini-tag ${r.market === "TPEx" ? "tpex" : ""}">${r.market === "TPEx" ? "上櫃" : "上市"}</span>
            </td>
            <td class="num">
              ${r.close !== null ? fmtNum(r.close, 2) : "-"}
              <span class="price-sub ${colorClass(r.change_pct)}">${fmtSigned(r.change_pct, 2)}%</span>
            </td>
            <td class="num ${colorClass(r.f1_lots)}">${fmtSigned(Math.round(r.f1_lots))}</td>
            <td class="num ${colorClass(r.t1_lots)}">${fmtSigned(Math.round(r.t1_lots))}</td>
            <td class="num ${colorClass(r.d1_lots)}">${fmtSigned(Math.round(r.d1_lots))}</td>
            <td class="num ${colorClass(r.tot1_lots)}"><strong>${fmtSigned(Math.round(r.tot1_lots))}</strong></td>
            <td class="num ${colorClass(r.tot5_lots)}">${fmtSigned(Math.round(r.tot5_lots))}</td>
            <td class="num ${colorClass(r.tot20_lots)}">${fmtSigned(Math.round(r.tot20_lots))}</td>
            <td class="center">${streakBadge(r.tot_streak)}</td>
          </tr>
        `
      )
      .join("");

    tbody.querySelectorAll("tr[data-code]").forEach((tr) => {
      tr.addEventListener("click", () => openStockModal(tr.dataset.code));
    });
  }

  function openStockModal(code) {
    const item = state.currentDay?._parsed.find((r) => r.code === code);
    if (!item) return;

    $("modalTitle").textContent = `${item.code} ${item.name}`;
    const mkt = item.market === "TPEx" ? "上櫃 (TPEx)" : "上市 (TWSE)";
    const closeStr = item.close !== null ? `${fmtNum(item.close, 2)} (${fmtSigned(item.change_pct, 2)}%)` : "-";
    $("modalSubtitle").textContent = `${state.date} ｜ ${mkt} ｜ 收盤價 ${closeStr}`;

    const rowsHtml = Object.entries(INST_META)
      .map(([key, meta]) => {
        const p = meta.prefix;
        return `
          <tr>
            <td><strong>${meta.label}</strong></td>
            <td class="num ${colorClass(item[`${p}1_lots`])}">
              ${fmtSigned(Math.round(item[`${p}1_lots`]))} 張
              <span class="price-sub">${fmtAmountWan(item[`${p}1_amt`])}</span>
            </td>
            <td class="num ${colorClass(item[`${p}5_lots`])}">
              ${fmtSigned(Math.round(item[`${p}5_lots`]))} 張
              <span class="price-sub">${fmtAmountWan(item[`${p}5_amt`])}</span>
            </td>
            <td class="num ${colorClass(item[`${p}20_lots`])}">
              ${fmtSigned(Math.round(item[`${p}20_lots`]))} 張
              <span class="price-sub">${fmtAmountWan(item[`${p}20_amt`])}</span>
            </td>
            <td class="center">${streakBadge(item[`${p}_streak`])}</td>
          </tr>
        `;
      })
      .join("");

    $("modalBody").innerHTML = `
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>法人</th>
              <th class="num">單日</th>
              <th class="num">近 5 日</th>
              <th class="num">近 20 日</th>
              <th class="center">連買賣</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
    `;
    $("stockModal").classList.remove("hidden");
  }

  function closeStockModal() {
    $("stockModal").classList.add("hidden");
  }

  function exportCurrentCsv() {
    if (!state.currentDay) return;
    const rows = getFilteredRows();
    const { lotsKey, amtKey, sortKey, streakKey } = getMetricKeys();
    const instLabel = INST_META[state.institution].label;

    const buys = rows.filter((r) => r[sortKey] > 0).sort((a, b) => b[sortKey] - a[sortKey]).slice(0, state.limit);
    const sells = rows.filter((r) => r[sortKey] < 0).sort((a, b) => a[sortKey] - b[sortKey]).slice(0, state.limit);

    const header = ["日期", "法人", "方向", "名次", "代碼", "名稱", "市場", "收盤價", "漲跌幅(%)", `近${state.window}日張數`, `近${state.window}日估計金額(萬元)`, "連買賣天數"];
    const lines = [header.join(",")];

    const pushRows = (arr, sideLabel) => {
      arr.forEach((r, idx) => {
        const vals = [
          state.date,
          instLabel,
          sideLabel,
          idx + 1,
          `"${r.code}"`,
          `"${r.name}"`,
          r.market === "TPEx" ? "上櫃" : "上市",
          r.close ?? "",
          r.change_pct,
          r[lotsKey],
          r[amtKey],
          r[streakKey],
        ];
        lines.push(vals.join(","));
      });
    };

    pushRows(buys, "買超");
    pushRows(sells, "賣超");

    const blob = new Blob(["\uFEFF" + lines.join("\r\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `tw_insti_${state.date}_${state.institution}_${state.window}d_${state.metric}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  function renderAll() {
    if (!state.currentDay) return;
    renderKPIs();
    renderRankings();
    renderTrendChart();
    renderStreaks();
    renderSearch();
  }

  function syncSegGroup(groupId, val) {
    $(groupId)
      .querySelectorAll(".seg-btn")
      .forEach((b) => b.classList.toggle("active", b.dataset.value === String(val)));
  }

  function bindSegGroup(groupId, onChange) {
    $(groupId)
      .querySelectorAll(".seg-btn")
      .forEach((btn) => {
        btn.addEventListener("click", () => {
          syncSegGroup(groupId, btn.dataset.value);
          onChange(btn.dataset.value);
        });
      });
  }

  function initTheme() {
    const saved = localStorage.getItem("tw_insti_theme") || "dark";
    document.documentElement.dataset.theme = saved;
    $("btnTheme").textContent = saved === "dark" ? "☀" : "☾";
    $("btnTheme").addEventListener("click", () => {
      const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      document.documentElement.dataset.theme = next;
      localStorage.setItem("tw_insti_theme", next);
      $("btnTheme").textContent = next === "dark" ? "☀" : "☾";
    });
  }

  async function init() {
    initTheme();

    bindSegGroup("instTabs", (v) => { state.institution = v; renderAll(); });
    bindSegGroup("windowTabs", (v) => { state.window = Number(v); renderAll(); });
    bindSegGroup("metricTabs", (v) => { state.metric = v; renderAll(); });
    bindSegGroup("marketTabs", (v) => { state.market = v; renderAll(); });
    bindSegGroup("etfTabs", (v) => { state.excludeEtf = v === "exclude"; renderAll(); });
    bindSegGroup("limitTabs", (v) => { state.limit = Number(v); renderAll(); });

    $("dateSelect").addEventListener("change", (e) => loadDay(e.target.value));
    $("btnPrevDate").addEventListener("click", () => {
      const idx = state.index.dates.indexOf(state.date);
      if (idx >= 0 && idx < state.index.dates.length - 1) loadDay(state.index.dates[idx + 1]);
    });
    $("btnNextDate").addEventListener("click", () => {
      const idx = state.index.dates.indexOf(state.date);
      if (idx > 0) loadDay(state.index.dates[idx - 1]);
    });

    $("searchInput").addEventListener("input", (e) => {
      state.searchQuery = e.target.value;
      renderSearch();
    });

    $("btnExportCsv").addEventListener("click", exportCurrentCsv);
    $("btnCloseModal").addEventListener("click", closeStockModal);
    $("modalBackdrop").addEventListener("click", closeStockModal);
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeStockModal();
    });

    try {
      showStatus("載入交易日清單中...");
      state.index = await fetchJson("data/index.json");
      $("dateSelect").innerHTML = state.index.dates
        .map((d) => `<option value="${d}">${d}</option>`)
        .join("");
      $("footerMeta").textContent = `最新資料日：${state.index.latest_date} ｜ 產生時間：${state.index.generated_at}`;
      await loadDay(state.index.latest_date);
    } catch (err) {
      showStatus(
        `無法載入資料（${err.message}）。請先執行 python -m src.cli update，並透過 python -m src.cli serve 開啟本機預覽（不可直接雙擊 file:// 開啟）。`,
        true
      );
    }
  }

  init();
})();

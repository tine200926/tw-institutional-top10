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
    futures: null,
    dayCache: new Map(),
    brokerCache: new Map(),
    currentDay: null,
    currentBrokers: null,
    date: null,
    institution: "foreign",
    window: 1,
    metric: "lots",
    market: "ALL",
    excludeEtf: false,
    limit: 10,
    aboveMa20: false,
    volSpike: false,
    marginDown: false,
    radarTab: "radar",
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
    if (!state.brokerCache.has(dateStr)) {
      try {
        const bData = await fetchJson(`data/brokers/${dateStr}.json`);
        state.brokerCache.set(dateStr, bData);
      } catch (_) {
        state.brokerCache.set(dateStr, null);
      }
    }
    state.date = dateStr;
    state.currentDay = state.dayCache.get(dateStr);
    state.currentBrokers = state.brokerCache.get(dateStr);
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

  function getFilteredRows(applyTechFilters = true) {
    if (!state.currentDay) return [];
    return state.currentDay._parsed.filter((row) => {
      if (state.market !== "ALL" && row.market !== state.market) return false;
      if (state.excludeEtf && row.is_etf) return false;
      if (applyTechFilters) {
        if (state.aboveMa20 && !(row.close !== null && row.ma20 !== null && row.close >= row.ma20)) {
          return false;
        }
        if (state.volSpike && !(row.vol_ratio !== null && row.vol_ratio >= 1.5)) {
          return false;
        }
        if (state.marginDown && !(row.m1_diff !== null && row.m1_diff < 0)) {
          return false;
        }
      }
      return true;
    });
  }

  function renderBarometer() {
    const grid = $("barometerGrid");
    const fut = state.futures?.by_date?.[state.date] || null;
    const mktMargin = state.currentDay?.margin_market || {};
    const spotAll = state.currentDay?.summary?.["1d"]?.ALL || {};

    if (!fut && !mktMargin.twse_margin_yi) {
      grid.innerHTML = "";
      return;
    }

    // 1. Foreign TXF OI
    let txCard = "";
    if (fut) {
      const oi = fut.tx_foreign_oi;
      const diff = fut.tx_foreign_oi_diff || 0;
      const pillCls = diff > 1500 ? "bull" : diff < -1500 ? "bear" : "neutral";
      const pillTxt = diff > 1500 ? "空單回補／偏多" : diff < -1500 ? "加碼避險／偏空" : "變動溫和";
      txCard = `
        <div class="baro-card">
          <div class="baro-head">
            <span class="baro-title">外資台指期未平倉（TXF）</span>
            <span class="signal-pill ${pillCls}">${pillTxt}</span>
          </div>
          <div class="baro-value ${colorClass(oi)}">${fmtSigned(oi)} 口</div>
          <div class="baro-desc">單日變動 <b class="${colorClass(diff)}">${fmtSigned(diff)} 口</b> ｜ 投信 ${fmtSigned(fut.tx_trust_oi)} 口</div>
        </div>
      `;
    }

    // 2. Retail MTX Long/Short Ratio (Contrarian)
    let retailCard = "";
    if (fut) {
      const ratio = fut.retail_mtx_ratio;
      const rDiff = fut.retail_mtx_ratio_diff || 0;
      let pillCls = "neutral";
      let pillTxt = "散戶中性";
      let hint = "多空比介於 ±10%，無明顯極端情緒";
      if (ratio <= -10) {
        pillCls = "bull";
        pillTxt = "反指標偏多";
        hint = "散戶小台偏空（反指標：常具支撐／軋空動能）";
      } else if (ratio >= 10) {
        pillCls = "bear";
        pillTxt = "反指標警戒";
        hint = "散戶小台偏多（反指標：需防高檔震盪或殺多）";
      }
      retailCard = `
        <div class="baro-card">
          <div class="baro-head">
            <span class="baro-title">散戶小台指多空比（MTX）</span>
            <span class="signal-pill ${pillCls}">${pillTxt}</span>
          </div>
          <div class="baro-value ${ratio <= -10 ? "text-buy" : ratio >= 10 ? "text-sell" : ""}">${fmtSigned(ratio, 2)}%</div>
          <div class="baro-desc">散戶淨部位 ${fmtSigned(fut.mtx_retail_oi)} 口（較前日 ${fmtSigned(rDiff, 2)}%）<br/>${hint}</div>
        </div>
      `;
    }

    // 3. TWSE Margin Balance
    let marginCard = "";
    if (mktMargin.twse_margin_yi) {
      const bal = mktMargin.twse_margin_yi;
      const mDiff = mktMargin.twse_margin_diff_yi || 0;
      const spotTot = spotAll.total || 0;
      let pillCls = "neutral";
      let pillTxt = "籌碼持平";
      if (spotTot > 0 && mDiff < 0) {
        pillCls = "bull";
        pillTxt = "法人買＋融資減";
      } else if (spotTot < 0 && mDiff > 0) {
        pillCls = "bear";
        pillTxt = "法人賣＋融資增";
      }
      marginCard = `
        <div class="baro-card">
          <div class="baro-head">
            <span class="baro-title">上市融資餘額</span>
            <span class="signal-pill ${pillCls}">${pillTxt}</span>
          </div>
          <div class="baro-value">${fmtNum(bal, 1)} 億</div>
          <div class="baro-desc">單日增減 <b class="${colorClass(mDiff)}">${fmtSigned(mDiff, 2)} 億</b> ｜ 融券 ${fmtNum(mktMargin.twse_short_lots)} 張 (${fmtSigned(mktMargin.twse_short_diff_lots)})</div>
        </div>
      `;
    }

    // 4. Composite Market Wind Vane
    let windScore = 0;
    const reasons = [];
    if ((spotAll.total || 0) > 30) { windScore += 1; reasons.push("現貨三大法人買超"); }
    else if ((spotAll.total || 0) < -30) { windScore -= 1; reasons.push("現貨三大法人賣超"); }
    if (fut) {
      if ((fut.tx_foreign_oi_diff || 0) > 1500) { windScore += 1; reasons.push("外資期貨偏多調整"); }
      else if ((fut.tx_foreign_oi_diff || 0) < -1500) { windScore -= 1; reasons.push("外資期貨加空"); }
      if (fut.retail_mtx_ratio <= -10) { windScore += 1; reasons.push("散戶小台偏空支撐"); }
      else if (fut.retail_mtx_ratio >= 10) { windScore -= 1; reasons.push("散戶小台過熱"); }
    }
    if (mktMargin.twse_margin_diff_yi !== undefined) {
      if ((spotAll.total || 0) > 0 && mktMargin.twse_margin_diff_yi < 0) { windScore += 1; reasons.push("融資退場籌碼乾淨"); }
      else if ((spotAll.total || 0) < 0 && mktMargin.twse_margin_diff_yi > 0) { windScore -= 1; reasons.push("散戶逆勢加碼融資"); }
    }

    const windLabel = windScore >= 2 ? "偏多格局" : windScore <= -2 ? "偏空警戒" : "震盪中性";
    const windCls = windScore >= 2 ? "bull" : windScore <= -2 ? "bear" : "neutral";
    const windColor = windScore >= 2 ? "text-buy" : windScore <= -2 ? "text-sell" : "";
    const windCard = `
      <div class="baro-card">
        <div class="baro-head">
          <span class="baro-title">🧭 大盤籌碼綜合風向</span>
          <span class="signal-pill ${windCls}">${windLabel}</span>
        </div>
        <div class="baro-value ${windColor}">${windLabel}</div>
        <div class="baro-desc">${reasons.length ? reasons.join("・") : "現貨、期貨與融資訊號均衡"}</div>
      </div>
    `;

    grid.innerHTML = txCard + retailCard + marginCard + windCard;
  }

  function renderRadar() {
    const rows = getFilteredRows(false); // Radar respects market & ETF scope, not the Buy/Sell table's extra checkboxes
    const thead = $("radarTableHead");
    const tbody = $("radarTableBody");
    const tab = state.radarTab;

    const scoreBadge = (s) => {
      const cls = s >= 70 ? "high" : s <= 35 ? "low" : "mid";
      return `<span class="score-badge ${cls}">${s}</span>`;
    };

    const maBadge = (r) => {
      if (r.close === null || r.ma20 === null) return `<span class="text-muted">-</span>`;
      const above20 = r.close >= r.ma20;
      const above5 = r.ma5 !== null ? r.close >= r.ma5 : above20;
      if (above5 && above20) return `<span class="streak-pill buy">站上5/20線</span>`;
      if (above20) return `<span class="text-buy">月線上</span>`;
      return `<span class="text-sell">月線下</span>`;
    };

    const marginCell = (m1) => {
      if (m1 === null || m1 === undefined) return `<span class="text-muted">-</span>`;
      return `<span class="${m1 < 0 ? "text-buy" : m1 > 0 ? "text-sell" : "text-muted"}">${fmtSigned(m1)} 張</span>`;
    };

    const bindRowClicks = () => {
      tbody.querySelectorAll("tr[data-code]").forEach((tr) => {
        tr.addEventListener("click", () => openStockModal(tr.dataset.code));
      });
    };

    if (tab === "radar") {
      thead.innerHTML = `
        <tr>
          <th class="col-rank">#</th>
          <th>標的</th>
          <th class="center">雷達評分</th>
          <th class="num">收盤 / 漲跌</th>
          <th class="num">外資 / 投信(張)</th>
          <th class="num">三大法人(佔總額比)</th>
          <th class="num">融資增減</th>
          <th class="center">均線 / 量比</th>
          <th class="center">連買賣</th>
        </tr>`;
      const items = rows
        .filter((r) => r.tot1_lots > 0 && (r.turn1_wan || 0) >= 3000)
        .sort((a, b) => (b.radar_score || 0) - (a.radar_score || 0) || b.tot1_amt - a.tot1_amt)
        .slice(0, 12);

      tbody.innerHTML = items.length
        ? items
            .map((r, i) => {
              const ratio = calcRatioPct(r.tot1_amt, r.turn1_wan);
              const volTxt = r.vol_ratio ? `${r.vol_ratio.toFixed(1)}x` : "-";
              return `
                <tr data-code="${r.code}">
                  <td class="col-rank"><span class="rank-badge ${i < 3 ? "top3" : ""}">${i + 1}</span></td>
                  <td><strong>${r.code}</strong> ${r.name} <span class="mini-tag ${r.market === "TPEx" ? "tpex" : ""}">${r.market === "TPEx" ? "上櫃" : "上市"}</span></td>
                  <td class="center">${scoreBadge(r.radar_score ?? 50)}</td>
                  <td class="num">${r.close !== null ? fmtNum(r.close, 2) : "-"}<span class="price-sub ${colorClass(r.change_pct)}">${fmtSigned(r.change_pct, 2)}%</span></td>
                  <td class="num"><span class="${colorClass(r.f1_lots)}">外 ${fmtSigned(Math.round(r.f1_lots))}</span><span class="price-sub ${colorClass(r.t1_lots)}">投 ${fmtSigned(Math.round(r.t1_lots))}</span></td>
                  <td class="num"><strong class="text-buy">${fmtSigned(Math.round(r.tot1_lots))} 張</strong><span class="price-sub">${fmtAmountWan(r.tot1_amt)} (${ratio !== null ? fmtSigned(ratio, 1) + "%" : "-"})</span></td>
                  <td class="num">${marginCell(r.m1_diff)}</td>
                  <td class="center">${maBadge(r)}<span class="price-sub text-muted">量比 ${volTxt}</span></td>
                  <td class="center">${streakBadge(r.tot_streak)}</td>
                </tr>`;
            })
            .join("")
        : `<tr><td colspan="9" class="empty-cell">無符合條件標的</td></tr>`;
      bindRowClicks();
      return;
    }

    if (tab === "combo") {
      thead.innerHTML = `
        <tr>
          <th class="col-rank">#</th>
          <th>標的</th>
          <th class="num">收盤 / 漲跌</th>
          <th class="num">外資買超(張)</th>
          <th class="num">投信買超(張)</th>
          <th class="num">土洋合計金額</th>
          <th class="num">佔總額比</th>
          <th class="center">均線位置</th>
          <th class="center">外資／投信連買</th>
        </tr>`;
      const items = rows
        .filter((r) => r.f1_lots > 0 && r.t1_lots > 0)
        .sort((a, b) => (b.f1_amt + b.t1_amt) - (a.f1_amt + a.t1_amt))
        .slice(0, 12);

      tbody.innerHTML = items.length
        ? items
            .map((r, i) => {
              const comboAmt = r.f1_amt + r.t1_amt;
              const ratio = calcRatioPct(comboAmt, r.turn1_wan);
              return `
                <tr data-code="${r.code}">
                  <td class="col-rank"><span class="rank-badge ${i < 3 ? "top3" : ""}">${i + 1}</span></td>
                  <td><strong>${r.code}</strong> ${r.name} <span class="mini-tag ${r.market === "TPEx" ? "tpex" : ""}">${r.market === "TPEx" ? "上櫃" : "上市"}</span></td>
                  <td class="num">${r.close !== null ? fmtNum(r.close, 2) : "-"}<span class="price-sub ${colorClass(r.change_pct)}">${fmtSigned(r.change_pct, 2)}%</span></td>
                  <td class="num text-buy"><strong>${fmtSigned(Math.round(r.f1_lots))}</strong></td>
                  <td class="num text-buy"><strong>${fmtSigned(Math.round(r.t1_lots))}</strong></td>
                  <td class="num text-buy">${fmtAmountWan(comboAmt)}</td>
                  <td class="num">${renderRatioCell(ratio)}</td>
                  <td class="center">${maBadge(r)}</td>
                  <td class="center"><span class="streak-pill buy">外${r.f_streak}日 / 投${r.t_streak}日</span></td>
                </tr>`;
            })
            .join("")
        : `<tr><td colspan="9" class="empty-cell">當日無土洋合買標的</td></tr>`;
      bindRowClicks();
      return;
    }

    if (tab === "clean") {
      thead.innerHTML = `
        <tr>
          <th class="col-rank">#</th>
          <th>標的</th>
          <th class="num">收盤 / 漲跌</th>
          <th class="num">三大法人買超(張)</th>
          <th class="num">佔總額比</th>
          <th class="num">融資單日減少</th>
          <th class="num">融資近5日增減</th>
          <th class="center">均線 / 量比</th>
          <th class="center">雷達分</th>
        </tr>`;
      const items = rows
        .filter((r) => r.tot1_lots > 100 && r.m1_diff !== null && r.m1_diff < 0)
        .sort((a, b) => b.tot1_amt - a.tot1_amt)
        .slice(0, 12);

      tbody.innerHTML = items.length
        ? items
            .map((r, i) => {
              const ratio = calcRatioPct(r.tot1_amt, r.turn1_wan);
              const volTxt = r.vol_ratio ? `${r.vol_ratio.toFixed(1)}x` : "-";
              return `
                <tr data-code="${r.code}">
                  <td class="col-rank"><span class="rank-badge ${i < 3 ? "top3" : ""}">${i + 1}</span></td>
                  <td><strong>${r.code}</strong> ${r.name} <span class="mini-tag ${r.market === "TPEx" ? "tpex" : ""}">${r.market === "TPEx" ? "上櫃" : "上市"}</span></td>
                  <td class="num">${r.close !== null ? fmtNum(r.close, 2) : "-"}<span class="price-sub ${colorClass(r.change_pct)}">${fmtSigned(r.change_pct, 2)}%</span></td>
                  <td class="num text-buy"><strong>${fmtSigned(Math.round(r.tot1_lots))}</strong><span class="price-sub">${fmtAmountWan(r.tot1_amt)}</span></td>
                  <td class="num">${renderRatioCell(ratio)}</td>
                  <td class="num text-buy"><strong>${fmtSigned(r.m1_diff)} 張</strong></td>
                  <td class="num">${marginCell(r.m5_diff)}</td>
                  <td class="center">${maBadge(r)}<span class="price-sub text-muted">量比 ${volTxt}</span></td>
                  <td class="center">${scoreBadge(r.radar_score ?? 50)}</td>
                </tr>`;
            })
            .join("")
        : `<tr><td colspan="9" class="empty-cell">此日期尚無融資資料或無符合標的</td></tr>`;
      bindRowClicks();
      return;
    }

    // divergence tab: 低檔承接 vs 拉高出貨 / 散戶接刀
    thead.innerHTML = `
      <tr>
        <th class="col-rank">訊號</th>
        <th>標的</th>
        <th class="num">收盤 / 漲跌</th>
        <th class="num">三大法人(張)</th>
        <th class="num">估計金額</th>
        <th class="num">佔總額比</th>
        <th class="num">融資增減</th>
        <th class="center">判讀</th>
      </tr>`;

    const dipBuys = rows
      .filter((r) => r.change_pct < -0.5 && r.tot1_amt > 5000 && (calcRatioPct(r.tot1_amt, r.turn1_wan) || 0) >= 8)
      .sort((a, b) => b.tot1_amt - a.tot1_amt)
      .slice(0, 6)
      .map((r) => ({ ...r, _sig: "dip" }));

    const traps = rows
      .filter((r) => r.tot1_amt < -5000 && ((r.change_pct > 0.5) || (r.m1_diff !== null && r.m1_diff > 200)))
      .sort((a, b) => a.tot1_amt - b.tot1_amt)
      .slice(0, 6)
      .map((r) => ({ ...r, _sig: "trap" }));

    const combined = [...dipBuys, ...traps];
    tbody.innerHTML = combined.length
      ? combined
          .map((r) => {
            const ratio = calcRatioPct(r.tot1_amt, r.turn1_wan);
            const isDip = r._sig === "dip";
            const badge = isDip
              ? `<span class="signal-pill bull">低檔承接</span>`
              : `<span class="signal-pill bear">出貨／接刀</span>`;
            const note = isDip
              ? "收黑但法人大買"
              : r.m1_diff > 200 && r.change_pct > 0.5
              ? "漲＋法人賣＋融資增"
              : r.m1_diff > 200
              ? "法人大賣＋融資暴增"
              : "拉高但法人倒貨";
            return `
              <tr data-code="${r.code}">
                <td class="col-rank">${badge}</td>
                <td><strong>${r.code}</strong> ${r.name} <span class="mini-tag ${r.market === "TPEx" ? "tpex" : ""}">${r.market === "TPEx" ? "上櫃" : "上市"}</span></td>
                <td class="num">${r.close !== null ? fmtNum(r.close, 2) : "-"}<span class="price-sub ${colorClass(r.change_pct)}">${fmtSigned(r.change_pct, 2)}%</span></td>
                <td class="num ${colorClass(r.tot1_lots)}"><strong>${fmtSigned(Math.round(r.tot1_lots))}</strong></td>
                <td class="num ${colorClass(r.tot1_amt)}">${fmtAmountWan(r.tot1_amt)}</td>
                <td class="num">${renderRatioCell(ratio)}</td>
                <td class="num">${marginCell(r.m1_diff)}</td>
                <td class="center text-muted">${note}</td>
              </tr>`;
          })
          .join("")
      : `<tr><td colspan="8" class="empty-cell">當日無顯著籌碼背離標的</td></tr>`;
    bindRowClicks();
  }

  function getMetricKeys() {
    const p = INST_META[state.institution].prefix;
    const w = state.window;
    return {
      lotsKey: `${p}${w}_lots`,
      amtKey: `${p}${w}_amt`,
      turnKey: `turn${w}_wan`,
      sortKey: state.metric === "lots" ? `${p}${w}_lots` : `${p}${w}_amt`,
      streakKey: `${p}_streak`,
    };
  }

  function calcRatioPct(amtWan, turnWan) {
    if (!turnWan || turnWan <= 0 || amtWan === null || amtWan === undefined) return null;
    return (amtWan / turnWan) * 100;
  }

  function renderRatioCell(ratioPct) {
    if (ratioPct === null || Number.isNaN(ratioPct)) {
      return `<span class="text-muted">-</span>`;
    }
    let cls = colorClass(ratioPct);
    if (ratioPct >= 15) cls = "high-buy";
    else if (ratioPct <= -15) cls = "high-sell";
    return `<span class="ratio-badge ${cls}">${fmtSigned(ratioPct, 1)}%</span>`;
  }

  function renderInlineBrokers(code, side) {
    const bEntry = state.currentBrokers?.stocks?.[code];
    if (!bEntry) return "";
    const foreignList = (side === "buy" ? bEntry.foreign_buy : bEntry.foreign_sell) || [];
    const domList = (side === "buy" ? bEntry.domestic_buy : bEntry.domestic_sell) || [];
    const lines = [];
    if (foreignList.length) {
      const txt = foreignList
        .slice(0, 2)
        .map((b) => `${b.short}${fmtSigned(b.net)}`)
        .join("、");
      lines.push(`<div><span class="b-tag">外資</span>${txt}</div>`);
    }
    if (domList.length) {
      const txt = domList
        .slice(0, 2)
        .map((b) => `${b.short}${fmtSigned(b.net)}`)
        .join("、");
      lines.push(`<div><span class="b-tag dom">本土</span>${txt}</div>`);
    }
    return lines.length ? `<div class="broker-inline">${lines.join("")}</div>` : "";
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

  function renderRankingTable(tbodyId, items, side, sortKey, lotsKey, amtKey, turnKey, streakKey) {
    const tbody = $(tbodyId);
    if (!items.length) {
      tbody.innerHTML = `<tr><td colspan="7" class="empty-cell">此篩選條件下無資料</td></tr>`;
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
        const ratioPct = calcRatioPct(item[amtKey], item[turnKey]);
        const brokerPreview = renderInlineBrokers(item.code, side);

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
                ${brokerPreview}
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
            <td class="num">${renderRatioCell(ratioPct)}</td>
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
    const { lotsKey, amtKey, turnKey, sortKey, streakKey } = getMetricKeys();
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

    renderRankingTable("buyTableBody", buys, "buy", sortKey, lotsKey, amtKey, turnKey, streakKey);
    renderRankingTable("sellTableBody", sells, "sell", sortKey, lotsKey, amtKey, turnKey, streakKey);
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
    const turnStr = item.turn1_wan ? ` ｜ 當日成交總額 ${fmtAmountWan(item.turn1_wan).replace(/^[+-]/, "")}` : "";
    $("modalSubtitle").textContent = `${state.date} ｜ ${mkt} ｜ 收盤價 ${closeStr}${turnStr}`;

    const rowsHtml = Object.entries(INST_META)
      .map(([key, meta]) => {
        const p = meta.prefix;
        const r1 = calcRatioPct(item[`${p}1_amt`], item.turn1_wan);
        const r5 = calcRatioPct(item[`${p}5_amt`], item.turn5_wan);
        const r20 = calcRatioPct(item[`${p}20_amt`], item.turn20_wan);
        const fmtSub = (amt, r) =>
          `${fmtAmountWan(amt)}${r !== null ? ` (${fmtSigned(r, 1)}%)` : ""}`;
        return `
          <tr>
            <td><strong>${meta.label}</strong></td>
            <td class="num ${colorClass(item[`${p}1_lots`])}">
              ${fmtSigned(Math.round(item[`${p}1_lots`]))} 張
              <span class="price-sub">${fmtSub(item[`${p}1_amt`], r1)}</span>
            </td>
            <td class="num ${colorClass(item[`${p}5_lots`])}">
              ${fmtSigned(Math.round(item[`${p}5_lots`]))} 張
              <span class="price-sub">${fmtSub(item[`${p}5_amt`], r5)}</span>
            </td>
            <td class="num ${colorClass(item[`${p}20_lots`])}">
              ${fmtSigned(Math.round(item[`${p}20_lots`]))} 張
              <span class="price-sub">${fmtSub(item[`${p}20_amt`], r20)}</span>
            </td>
            <td class="center">${streakBadge(item[`${p}_streak`])}</td>
          </tr>
        `;
      })
      .join("");

    const bEntry = state.currentBrokers?.stocks?.[code];
    const renderBrokerList = (list, side) => {
      if (!list || !list.length) return `<li class="text-muted">無上榜分點</li>`;
      const cls = side === "buy" ? "text-buy" : "text-sell";
      return list
        .slice(0, 5)
        .map(
          (b, idx) => `
            <li>
              <span><span class="text-muted">${idx + 1}.</span> ${b.name}</span>
              <span class="${cls}"><strong>${fmtSigned(b.net)} 張</strong> <span class="text-muted">(${b.pct.toFixed(1)}%)</span></span>
            </li>
          `
        )
        .join("");
    };

    const trustRatio1 = calcRatioPct(item.t1_amt, item.turn1_wan);
    const trustLine = `當日投信合計：<strong class="${colorClass(item.t1_lots)}">${fmtSigned(Math.round(item.t1_lots))} 張</strong>（${fmtAmountWan(item.t1_amt)}${trustRatio1 !== null ? `，佔總額 ${fmtSigned(trustRatio1, 1)}%` : ""}）`;

    const brokerSection = bEntry
      ? `
        <div class="modal-section-title">
          <span>🌐 外資券商分點進出前 5 名（${state.date}）</span>
        </div>
        <div class="broker-grid">
          <div class="broker-box">
            <h4 class="text-buy">🔴 外資買超 Top 5</h4>
            <ul class="broker-mini-list">${renderBrokerList(bEntry.foreign_buy, "buy")}</ul>
          </div>
          <div class="broker-box">
            <h4 class="text-sell">🟢 外資賣超 Top 5</h4>
            <ul class="broker-mini-list">${renderBrokerList(bEntry.foreign_sell, "sell")}</ul>
          </div>
        </div>

        <div class="modal-section-title">
          <span>🏢 投信合計與主要本土券商分點前 5 名</span>
        </div>
        <div class="modal-note" style="margin-top:0;margin-bottom:8px;">
          ${trustLine}<br/>
          <span style="opacity:0.85;">註：台灣交易所每日盤後不公開個別投信基金公司下單明細，投信與自營商皆透過本土／外資券商分點下單；以下列出該股當日主要本土券商分點供對照。</span>
        </div>
        <div class="broker-grid">
          <div class="broker-box">
            <h4 class="text-buy">🔴 本土券商買超 Top 5</h4>
            <ul class="broker-mini-list">${renderBrokerList(bEntry.domestic_buy, "buy")}</ul>
          </div>
          <div class="broker-box">
            <h4 class="text-sell">🟢 本土券商賣超 Top 5</h4>
            <ul class="broker-mini-list">${renderBrokerList(bEntry.domestic_sell, "sell")}</ul>
          </div>
        </div>
      `
      : `
        <div class="modal-note">
          ${trustLine}<br/>
          此標的當日未列入 Top 12 預抓券商清單（或該歷史日期尚未建立券商分點資料）。
        </div>
      `;

    const maInfo =
      item.ma5 !== null || item.ma20 !== null
        ? `MA5 ${item.ma5 ?? "-"} / MA20 ${item.ma20 ?? "-"}`
        : "資料累積中";
    const volInfo = item.vol_ratio !== null && item.vol_ratio !== undefined ? `${item.vol_ratio.toFixed(2)}x` : "-";
    const marginInfo =
      item.m1_diff !== null && item.m1_diff !== undefined
        ? `${fmtSigned(item.m1_diff)} 張 (5日 ${item.m5_diff !== null ? fmtSigned(item.m5_diff) : "-"})`
        : "-";
    const radarVal = item.radar_score ?? 50;
    const techStrip = `
      <div class="tech-grid">
        <div class="tech-stat">
          <div class="tech-stat-label">籌碼雷達評分</div>
          <div class="tech-stat-val ${radarVal >= 70 ? "text-buy" : radarVal <= 35 ? "text-sell" : ""}">${radarVal} / 100</div>
        </div>
        <div class="tech-stat">
          <div class="tech-stat-label">均線參考（MA5 / MA20）</div>
          <div class="tech-stat-val">${maInfo}</div>
        </div>
        <div class="tech-stat">
          <div class="tech-stat-label">量比（今日÷5日均量）</div>
          <div class="tech-stat-val ${item.vol_ratio >= 1.5 ? "text-buy" : ""}">${volInfo}</div>
        </div>
        <div class="tech-stat">
          <div class="tech-stat-label">融資增減（1日 / 5日）</div>
          <div class="tech-stat-val ${item.m1_diff < 0 ? "text-buy" : item.m1_diff > 0 ? "text-sell" : ""}">${marginInfo}</div>
        </div>
      </div>
    `;

    $("modalBody").innerHTML = `
      ${techStrip}
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>法人</th>
              <th class="num">單日 (佔總額比)</th>
              <th class="num">近 5 日 (佔總額比)</th>
              <th class="num">近 20 日 (佔總額比)</th>
              <th class="center">連買賣</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
      ${brokerSection}
    `;
    $("stockModal").classList.remove("hidden");
  }

  function closeStockModal() {
    $("stockModal").classList.add("hidden");
  }

  function exportCurrentCsv() {
    if (!state.currentDay) return;
    const rows = getFilteredRows();
    const { lotsKey, amtKey, turnKey, sortKey, streakKey } = getMetricKeys();
    const instLabel = INST_META[state.institution].label;

    const buys = rows.filter((r) => r[sortKey] > 0).sort((a, b) => b[sortKey] - a[sortKey]).slice(0, state.limit);
    const sells = rows.filter((r) => r[sortKey] < 0).sort((a, b) => a[sortKey] - b[sortKey]).slice(0, state.limit);

    const header = ["日期", "法人", "方向", "名次", "代碼", "名稱", "市場", "收盤價", "漲跌幅(%)", `近${state.window}日張數`, `近${state.window}日估計金額(萬元)`, "佔總額比(%)", "連買賣天數", "主要進出券商(外資/本土)"];
    const lines = [header.join(",")];

    const brokerText = (code, side) => {
      const bEntry = state.currentBrokers?.stocks?.[code];
      if (!bEntry) return "";
      const fl = (side === "buy" ? bEntry.foreign_buy : bEntry.foreign_sell) || [];
      const dl = (side === "buy" ? bEntry.domestic_buy : bEntry.domestic_sell) || [];
      const parts = [];
      if (fl.length) parts.push("外資:" + fl.slice(0, 3).map((b) => `${b.short}(${fmtSigned(b.net)})`).join("、"));
      if (dl.length) parts.push("本土:" + dl.slice(0, 3).map((b) => `${b.short}(${fmtSigned(b.net)})`).join("、"));
      return parts.join(" / ");
    };

    const pushRows = (arr, sideKey, sideLabel) => {
      arr.forEach((r, idx) => {
        const ratio = calcRatioPct(r[amtKey], r[turnKey]);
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
          ratio !== null ? ratio.toFixed(2) : "",
          r[streakKey],
          `"${brokerText(r.code, sideKey)}"`,
        ];
        lines.push(vals.join(","));
      });
    };

    pushRows(buys, "buy", "買超");
    pushRows(sells, "sell", "賣超");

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
    renderBarometer();
    renderKPIs();
    renderRankings();
    renderRadar();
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
    bindSegGroup("radarTabs", (v) => { state.radarTab = v; renderRadar(); });

    $("chkAboveMa20").addEventListener("change", (e) => { state.aboveMa20 = e.target.checked; renderRankings(); });
    $("chkVolSpike").addEventListener("change", (e) => { state.volSpike = e.target.checked; renderRankings(); });
    $("chkMarginDown").addEventListener("change", (e) => { state.marginDown = e.target.checked; renderRankings(); });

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
      const [idxData, futData] = await Promise.all([
        fetchJson("data/index.json"),
        fetchJson("data/futures.json").catch(() => null),
      ]);
      state.index = idxData;
      state.futures = futData;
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

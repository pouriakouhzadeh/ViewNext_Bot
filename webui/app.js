const $ = (id) => document.getElementById(id);

function fmtNum(x, digits = 2) {
  if (x === null || x === undefined || x === "") return "...";
  const n = Number(x);
  if (!Number.isFinite(n)) return String(x);
  return n.toFixed(digits);
}

function fmtPct(p) {
  if (p === null || p === undefined || p === "") return "...";
  const n = Number(p);
  if (!Number.isFinite(n)) return "...";
  return (n * 100).toFixed(0) + "%";
}

function toNum(v) {
  if (v === null || v === undefined) return null;
  if (typeof v === "number") return Number.isFinite(v) ? v : null;

  // If user passes {close:...} or {value:...}
  if (typeof v === "object") {
    if (v && Object.prototype.hasOwnProperty.call(v, "close")) return toNum(v.close);
    if (v && Object.prototype.hasOwnProperty.call(v, "value")) return toNum(v.value);
    return null;
  }

  if (typeof v !== "string") return null;

  let s = v.trim();
  if (!s) return null;

  // Convert Persian/Arabic digits -> English digits
  s = s.replace(/[۰-۹]/g, (d) => "۰۱۲۳۴۵۶۷۸۹".indexOf(d));
  s = s.replace(/[٠-٩]/g, (d) => "٠١٢٣٤٥٦٧٨٩".indexOf(d));

  // Remove thousands separators
  s = s.replace(/,/g, "");

  const n = Number(s);
  return Number.isFinite(n) ? n : null;
}

function mapBotLabelFa(label) {
  const l = String(label || "").toUpperCase();
  if (l === "YES") return "خرید";
  if (l === "NO") return "فروش";
  return "عدم ورود";
}

function mapTrendFa(v) {
  const s = String(v || "").toUpperCase();
  if (s === "BULLISH") return "صعودی";
  if (s === "BEARISH") return "نزولی";
  if (s === "MIXED") return "ترکیبی";
  return "خنثی";
}

function mapMomentumFa(v) {
  const s = String(v || "").toUpperCase();
  if (s === "OVERBOUGHT") return "اشباع خرید";
  if (s === "OVERSOLD") return "اشباع فروش";
  if (s === "BULLISH") return "متمایل به صعود";
  if (s === "BEARISH") return "متمایل به نزول";
  return "خنثی";
}

function mapSignalFa(v) {
  const s = String(v || "").toUpperCase();
  if (s === "BUY") return "خرید";
  if (s === "SELL") return "فروش";
  return "صبر";
}

function riskLevelFa(riskMode, riskConf) {
  const rm = !!riskMode;
  const rc = Number(riskConf || 0);
  if (rm && rc >= 0.7) return "خیلی بالا";
  if (rm && rc >= 0.4) return "بالا";
  if (rc >= 0.55) return "متوسط";
  return "پایین";
}

function setAction(action, actionFa, confidence) {
  const el = $("actionText");
  el.textContent = actionFa || "...";
  el.classList.remove("buy", "sell", "wait", "dont");
  const a = String(action || "").toUpperCase();
  if (a === "BUY") el.classList.add("buy");
  else if (a === "SELL") el.classList.add("sell");
  else if (a === "DONT_TRADE") el.classList.add("dont");
  else el.classList.add("wait");

  const hint = $("actionHint");
  const c = String(confidence || "").toUpperCase();
  const cf = c === "HIGH" ? "بالا" : c === "MED" ? "متوسط" : "پایین";
  hint.textContent = `سطح اطمینان: ${cf}`;
}

function updateGauge(buy, sell) {
  const b = Number(buy || 0);
  const s = Number(sell || 0);
  $("buyPct").textContent = `${Math.round(b)}%`;
  $("sellPct").textContent = `${Math.round(s)}%`;

  // Map (buy-sell) in [-100..100] => [-90..90] degrees
  const diff = Math.max(-100, Math.min(100, b - s));
  const angle = (diff / 100) * 90;
  const needle = $("needle");
  if (needle) {
    needle.style.transform = `rotate(${angle}deg)`;
  }
}

function emaSeries(values, period) {
  const out = [];
  if (!Array.isArray(values) || !values.length) return out;
  const p = Math.max(1, Number(period || 1));
  if (p <= 1) return values.map((v) => toNum(v)).map((v) => (v === null ? null : v));

  const k = 2 / (p + 1);
  let ema = toNum(values[0]);
  if (ema === null) return values.map(() => null);
  out.push(ema);
  for (let i = 1; i < values.length; i++) {
    const v = toNum(values[i]);
    if (v === null) {
      out.push(out[out.length - 1]);
      continue;
    }
    ema = v * k + ema * (1 - k);
    out.push(ema);
  }
  return out;
}

function rsiSeries(closes, period = 14) {
  const n = Array.isArray(closes) ? closes.length : 0;
  if (!n) return [];

  const c = closes.map(toNum);
  const out = new Array(n).fill(null);
  const p = Math.max(1, Number(period || 14));
  if (n <= p) return out;

  const deltas = [0];
  for (let i = 1; i < n; i++) {
    const d = (c[i] ?? 0) - (c[i - 1] ?? 0);
    deltas.push(d);
  }

  const gains = deltas.map((d) => (d > 0 ? d : 0));
  const losses = deltas.map((d) => (d < 0 ? -d : 0));

  let avgGain = gains.slice(1, p + 1).reduce((a, b) => a + b, 0) / p;
  let avgLoss = losses.slice(1, p + 1).reduce((a, b) => a + b, 0) / p;

  const rsiFrom = (ag, al) => {
    if (al === 0) return 100;
    const rs = ag / al;
    return 100 - 100 / (1 + rs);
  };

  out[p] = rsiFrom(avgGain, avgLoss);

  for (let i = p + 1; i < n; i++) {
    avgGain = (avgGain * (p - 1) + gains[i]) / p;
    avgLoss = (avgLoss * (p - 1) + losses[i]) / p;
    out[i] = rsiFrom(avgGain, avgLoss);
  }

  // forward fill
  let last = null;
  for (let i = 0; i < out.length; i++) {
    if (out[i] === null && last !== null) out[i] = last;
    if (out[i] !== null) last = out[i];
  }

  return out;
}

function macdHistSeries(closes, fast = 12, slow = 26, signal = 9) {
  if (!Array.isArray(closes) || !closes.length) return [];
  const c = closes.map(toNum).map((v) => (v === null ? 0 : v));
  const emaFast = emaSeries(c, fast);
  const emaSlow = emaSeries(c, slow);
  const line = emaFast.map((v, i) => (v === null || emaSlow[i] === null ? null : v - emaSlow[i]));
  const filled = line.map((v) => (v === null ? 0 : v));
  const sig = emaSeries(filled, signal);
  const hist = line.map((v, i) => (v === null || sig[i] === null ? null : v - sig[i]));

  // forward fill
  let last = null;
  for (let i = 0; i < hist.length; i++) {
    if (hist[i] === null && last !== null) hist[i] = last;
    if (hist[i] !== null) last = hist[i];
  }

  return hist;
}

function pickSeries(ind, keys) {
  for (const k of keys) {
    const v = ind?.[k];
    if (Array.isArray(v) && v.length) return v;
  }
  return [];
}

function closeFromBars(bars) {
  if (!Array.isArray(bars) || !bars.length) return [];
  const arr = bars
    .map((b) => (b && typeof b === "object" ? toNum(b.close ?? b.Close ?? b.c ?? null) : null))
    .filter((x) => x !== null);
  return arr;
}

function drawSparkline(canvasId, series, opts = {}) {
  const canvas = $(canvasId);
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  const dpr = window.devicePixelRatio || 1;
  const cssW = canvas.clientWidth || canvas.width || 320;
  const cssH = canvas.clientHeight || canvas.height || 70;

  // Reset transform by resetting the canvas size
  canvas.width = Math.round(cssW * dpr);
  canvas.height = Math.round(cssH * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

  const raw = Array.isArray(series) ? series : [];
  const data = raw
    .map((x) => {
      const n = toNum(x);
      return n === null ? null : n;
    })
    .filter((x) => x === null || Number.isFinite(x));

  const valid = data.filter((x) => x !== null);
  ctx.clearRect(0, 0, cssW, cssH);
  if (!valid.length) return;

  const min = Math.min(...valid);
  const max = Math.max(...valid);
  const pad = 6;
  const w = cssW;
  const h = cssH;

  // Bars mode (MACD hist)
  if (opts.mode === "bars") {
    const mid = (0 - min) / (max - min || 1);
    const y0 = pad + (1 - mid) * (h - 2 * pad);
    ctx.globalAlpha = 0.9;
    for (let i = 0; i < data.length; i++) {
      const v = data[i];
      if (v === null) continue;
      const denom = Math.max(1, data.length - 1);
      const x = pad + (i / denom) * (w - 2 * pad);
      const y = pad + (1 - (v - min) / (max - min || 1)) * (h - 2 * pad);
      const barW = Math.max(1, (w - 2 * pad) / data.length);
      ctx.strokeStyle = v >= 0 ? "rgba(212,175,55,0.65)" : "rgba(239,68,68,0.35)";
      ctx.lineWidth = barW;
      ctx.beginPath();
      ctx.moveTo(x, y0);
      ctx.lineTo(x, y);
      ctx.stroke();
    }
    ctx.globalAlpha = 1;
    // zero line
    ctx.strokeStyle = "rgba(255,255,255,0.10)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(pad, y0);
    ctx.lineTo(w - pad, y0);
    ctx.stroke();
    return;
  }

  const accent =
    getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "#d4af37";
  ctx.strokeStyle = opts.stroke || accent;
  ctx.lineWidth = 2;

  if (data.length === 1) {
    // single point
    const v = data[0];
    const y = v === null ? h / 2 : pad + (1 - (v - min) / (max - min || 1)) * (h - 2 * pad);
    ctx.beginPath();
    ctx.arc(w / 2, y, 2.5, 0, Math.PI * 2);
    ctx.stroke();
    return;
  }

  ctx.beginPath();
  let started = false;
  const denom = Math.max(1, data.length - 1);
  for (let i = 0; i < data.length; i++) {
    const v = data[i];
    if (v === null) continue;
    const x = pad + (i / denom) * (w - 2 * pad);
    const y = pad + (1 - (v - min) / (max - min || 1)) * (h - 2 * pad);
    if (!started) {
      ctx.moveTo(x, y);
      started = true;
    } else {
      ctx.lineTo(x, y);
    }
  }
  ctx.stroke();
}

function updateIndicators(ind) {
  const bars = Array.isArray(ind?.bars) ? ind.bars : [];

  // If indicators are not ok but we have bars, still draw price sparkline
  if (!ind || !ind.ok) {
    $("indTrend").textContent = "...";
    $("indMomentum").textContent = "...";
    $("indRSI").textContent = "...";
    $("indSignal").textContent = "...";
    const reason = ind?.reason ? String(ind.reason) : "";
    $("indNote").textContent = reason ? `داده‌ی کافی برای محاسبه شاخص‌ها وجود ندارد (${reason}).` : "داده‌ی کافی برای محاسبه شاخص‌ها وجود ندارد.";

    const closeSeries = closeFromBars(bars);
    if (closeSeries.length) {
      const lb = Math.min(60, closeSeries.length);
      drawSparkline("sparkPrice", closeSeries.slice(-lb));
    }
    drawSparkline("sparkRSI", []);
    drawSparkline("sparkMACD", [], { mode: "bars" });
    return;
  }

  $("indTrend").textContent = mapTrendFa(ind.trend);
  $("indMomentum").textContent = mapMomentumFa(ind.momentum);
  $("indRSI").textContent = fmtNum(ind.rsi14, 2);
  $("indSignal").textContent = mapSignalFa(ind.signal);

  const note = [];
  if (ind.sma50 !== null && ind.sma50 !== undefined && ind.sma200 !== null && ind.sma200 !== undefined)
    note.push(`SMA50=${fmtNum(ind.sma50, 2)} • SMA200=${fmtNum(ind.sma200, 2)}`);
  if (ind.bb_upper !== null && ind.bb_upper !== undefined && ind.bb_lower !== null && ind.bb_lower !== undefined)
    note.push(`BB=${fmtNum(ind.bb_lower, 2)} تا ${fmtNum(ind.bb_upper, 2)}`);
  if (ind.atr14 !== null && ind.atr14 !== undefined) note.push(`ATR14=${fmtNum(ind.atr14, 2)}`);
  $("indNote").textContent = note.join("  |  ");

  // --- Sparklines: accept multiple schemas + fallback-compute if missing ---
  const lb = Math.max(10, Number(ind.lookback || 60));

  const closeSeriesRaw = pickSeries(ind, ["close_series", "closeSeries", "close", "closes"]);
  const closeBars = closeFromBars(bars);
  const closeSeries = (closeSeriesRaw.length ? closeSeriesRaw : closeBars).map(toNum).filter((x) => x !== null);

  let rsiSeriesRaw = pickSeries(ind, ["rsi_series", "rsiSeries", "rsi"]);
  if (!rsiSeriesRaw.length && closeSeries.length) {
    rsiSeriesRaw = rsiSeries(closeSeries, 14);
  }

  let macdHistRaw = pickSeries(ind, ["macd_hist_series", "macdHistSeries", "macd_hist", "macdHist"]);
  if (!macdHistRaw.length && closeSeries.length) {
    macdHistRaw = macdHistSeries(closeSeries, 12, 26, 9);
  }

  // Draw (slice last N)
  if (closeSeries.length) drawSparkline("sparkPrice", closeSeries.slice(-lb));
  else drawSparkline("sparkPrice", []);

  if (Array.isArray(rsiSeriesRaw) && rsiSeriesRaw.length) drawSparkline("sparkRSI", rsiSeriesRaw.slice(-lb));
  else drawSparkline("sparkRSI", []);

  if (Array.isArray(macdHistRaw) && macdHistRaw.length)
    drawSparkline("sparkMACD", macdHistRaw.slice(-lb), { mode: "bars" });
  else drawSparkline("sparkMACD", [], { mode: "bars" });
}

function buildIndicatorTable(ind) {
  const t = $("indTable");
  if (!t) return;
  t.innerHTML = "";
  if (!ind || !ind.ok) {
    t.innerHTML = "<tr><td>وضعیت</td><td>داده کافی نیست</td></tr>";
    return;
  }

  const rows = [
    ["روند بازار", mapTrendFa(ind.trend)],
    ["مومنتوم", mapMomentumFa(ind.momentum)],
    ["سیگنال تکنیکال", mapSignalFa(ind.signal)],
    ["RSI(14)", fmtNum(ind.rsi14, 2)],
    ["MACD", fmtNum(ind.macd, 4)],
    ["سیگنال MACD", fmtNum(ind.macd_signal, 4)],
    ["هیستوگرام MACD", fmtNum(ind.macd_hist, 4)],
    ["SMA20", fmtNum(ind.sma20, 2)],
    ["SMA50", fmtNum(ind.sma50, 2)],
    ["SMA200", fmtNum(ind.sma200, 2)],
    ["BB پایین", fmtNum(ind.bb_lower, 2)],
    ["BB بالا", fmtNum(ind.bb_upper, 2)],
    ["ATR14", fmtNum(ind.atr14, 2)],
  ];

  for (const [k, v] of rows) {
    const tr = document.createElement("tr");
    const td1 = document.createElement("td");
    const td2 = document.createElement("td");
    td1.textContent = k;
    td2.textContent = v;
    tr.appendChild(td1);
    tr.appendChild(td2);
    t.appendChild(tr);
  }
}

function setImportant(list) {
  const box = $("importantList");
  box.innerHTML = "";

  if (!Array.isArray(list) || !list.length) {
    const d = document.createElement("div");
    d.className = "muted";
    d.textContent = "خبر مهمی تشخیص داده نشد.";
    box.appendChild(d);
    return;
  }

  for (const it of list) {
    const wrap = document.createElement("div");
    wrap.className = "headline";

    const badge = document.createElement("div");
    badge.className = "badge";
    const pct = Number(it.importance_pct || 0);
    badge.textContent = `${pct}%`;

    const content = document.createElement("div");
    content.className = "content";

    const titleLine = document.createElement("div");
    titleLine.className = "titleLine";
    const cat = it.category_fa || "";
    const dir = it.direction_fa || "";
    titleLine.textContent = `${cat} • ${dir}`;

    const meta = document.createElement("div");
    meta.className = "meta";
    meta.textContent = it.text_fa || "";

    content.appendChild(titleLine);
    content.appendChild(meta);

    if (it.url) {
      const a = document.createElement("a");
      a.href = it.url;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.textContent = "مشاهده منبع";
      a.style.display = "inline-block";
      a.style.marginTop = "6px";
      a.style.fontSize = "12px";
      a.style.color = "rgba(233,238,247,0.9)";
      content.appendChild(a);
    }

    wrap.appendChild(badge);
    wrap.appendChild(content);
    box.appendChild(wrap);
  }
}

function setLinks(ulId, links) {
  const ul = $(ulId);
  ul.innerHTML = "";
  if (!Array.isArray(links) || !links.length) {
    const li = document.createElement("li");
    li.textContent = "موردی نیست.";
    ul.appendChild(li);
    return;
  }
  for (const it of links) {
    const li = document.createElement("li");
    const a = document.createElement("a");
    a.href = it.url;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    a.textContent = it.title || it.url;
    li.appendChild(a);
    ul.appendChild(li);
  }
}

async function refresh() {
  const connPill = $("connPill");
  try {
    const res = await fetch("/dashboard", { cache: "no-store" });
    if (!res.ok) throw new Error("HTTP " + res.status);
    const data = await res.json();

    if (connPill) connPill.textContent = "وضعیت: متصل";

    // Footer timestamps
    const now = new Date();
    $("lastUpdate").textContent = "آخرین بروزرسانی صفحه: " + now.toLocaleString("fa-IR");
    $("serverTs").textContent = "زمان سرور: " + (data.timestamp || "...");

    // Action
    setAction(data.action, data.action_fa, data.confidence);

    // Stats
    const llm = data.llm || {};
    $("pUp").textContent = fmtPct(llm.p_up);
    $("pDown").textContent = fmtPct(llm.p_down);
    $("pRange").textContent = fmtPct(llm.p_range);
    $("riskLevel").textContent = riskLevelFa(data.bot?.risk_mode, data.bot?.risk_confidence);

    // Pressure
    updateGauge(data.pressure?.buy, data.pressure?.sell);

    // Price
    const p = data.price || {};
    // Backward compatible: old DB rows might not have `ok`.
    const priceOk = p.ok === undefined ? p.close !== undefined && p.close !== null && p.close !== "" : !!p.ok;
    $("priceClose").textContent = priceOk ? fmtNum(p.close, 2) : "...";
    $("priceTime").textContent = priceOk ? `${p.time || ""}  ${p.date || ""}`.trim() : "...";
    $("priceHigh").textContent = priceOk ? fmtNum(p.high, 2) : "...";
    $("priceLow").textContent = priceOk ? fmtNum(p.low, 2) : "...";

    // Bot
    const bot = data.bot || {};
    $("botLabel").textContent = mapBotLabelFa(bot.label);
    $("botScore").textContent = fmtNum(bot.score, 2);
    const riskTxt = bot.risk_mode
      ? `فعال (${fmtPct(bot.risk_confidence || 0)})`
      : `غیرفعال (${fmtPct(bot.risk_confidence || 0)})`;
    $("botRisk").textContent = riskTxt;

    const reasons = $("botReasons");
    reasons.innerHTML = "";
    (bot.reasons || []).slice(0, 6).forEach((r) => {
      const div = document.createElement("div");
      div.className = "reason";
      div.textContent = "• " + r;
      reasons.appendChild(div);
    });

    // Summaries
    $("fundSummary").textContent = data.fundamental_summary || "...";
    $("techSummary").textContent = data.technical_summary || "...";

    // Important news
    setImportant(data.important_headlines || []);

    // Headlines lists
    setLinks("fundLinks", data.fundamental_headlines || []);
    setLinks("techLinks", data.technical_headlines || []);

    // Indicators + sparklines
    updateIndicators(data.indicators || {});
    buildIndicatorTable(data.indicators || {});
  } catch (e) {
    if (connPill) connPill.textContent = "وضعیت: قطع";
  }
}

refresh();
setInterval(refresh, 60 * 1000);

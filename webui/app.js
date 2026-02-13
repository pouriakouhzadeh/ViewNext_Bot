const $ = (id) => document.getElementById(id);

function fmtNum(x, digits=2){
  if (x === null || x === undefined || x === "") return "...";
  const n = Number(x);
  if (!Number.isFinite(n)) return String(x);
  return n.toFixed(digits);
}

function fmtPct(p){
  if (p === null || p === undefined || p === "") return "...";
  const n = Number(p);
  if (!Number.isFinite(n)) return "...";
  return (n*100).toFixed(0) + "%";
}

function mapBotLabelFa(label){
  const l = String(label || "").toUpperCase();
  if (l === "YES") return "خرید";
  if (l === "NO") return "فروش";
  return "عدم ورود";
}

function mapTrendFa(v){
  const s = String(v || "").toUpperCase();
  if (s === "BULLISH") return "صعودی";
  if (s === "BEARISH") return "نزولی";
  if (s === "MIXED") return "ترکیبی";
  return "خنثی";
}

function mapMomentumFa(v){
  const s = String(v || "").toUpperCase();
  if (s === "OVERBOUGHT") return "اشباع خرید";
  if (s === "OVERSOLD") return "اشباع فروش";
  if (s === "BULLISH") return "متمایل به صعود";
  if (s === "BEARISH") return "متمایل به نزول";
  return "خنثی";
}

function mapSignalFa(v){
  const s = String(v || "").toUpperCase();
  if (s === "BUY") return "خرید";
  if (s === "SELL") return "فروش";
  return "صبر";
}

function riskLevelFa(riskMode, riskConf){
  const rm = !!riskMode;
  const rc = Number(riskConf || 0);
  if (rm && rc >= 0.7) return "خیلی بالا";
  if (rm && rc >= 0.4) return "بالا";
  if (rc >= 0.55) return "متوسط";
  return "پایین";
}

function setAction(action, actionFa, confidence){
  const el = $("actionText");
  el.textContent = actionFa || "...";
  el.classList.remove("buy","sell","wait","dont");
  const a = String(action||"").toUpperCase();
  if (a === "BUY") el.classList.add("buy");
  else if (a === "SELL") el.classList.add("sell");
  else if (a === "DONT_TRADE") el.classList.add("dont");
  else el.classList.add("wait");

  const hint = $("actionHint");
  const c = String(confidence || "").toUpperCase();
  const cf = c === "HIGH" ? "بالا" : (c === "MED" ? "متوسط" : "پایین");
  hint.textContent = `سطح اطمینان: ${cf}`;
}

function updateGauge(buy, sell){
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

function drawSparkline(canvasId, series, opts={}){
  const canvas = $(canvasId);
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  const dpr = window.devicePixelRatio || 1;
  const cssW = canvas.clientWidth || canvas.width;
  const cssH = canvas.clientHeight || canvas.height;
  canvas.width = Math.round(cssW * dpr);
  canvas.height = Math.round(cssH * dpr);
  ctx.scale(dpr, dpr);

  const data = (series || []).map(x => (x === null ? null : Number(x))).filter(x => x === null || Number.isFinite(x));
  const valid = data.filter(x => x !== null);
  if (!valid.length) {
    ctx.clearRect(0,0,cssW,cssH);
    return;
  }

  const min = Math.min(...valid);
  const max = Math.max(...valid);
  const pad = 6;
  const w = cssW;
  const h = cssH;

  ctx.clearRect(0,0,w,h);

  // Baseline for bar charts
  if (opts.mode === "bars"){
    const mid = (0 - min) / (max - min || 1);
    const y0 = pad + (1-mid) * (h-2*pad);
    ctx.globalAlpha = 0.9;
    for (let i=0;i<data.length;i++){
      const v = data[i];
      if (v === null) continue;
      const x = pad + (i/(data.length-1))*(w-2*pad);
      const y = pad + (1-((v-min)/(max-min||1)))*(h-2*pad);
      const barW = Math.max(1, (w-2*pad)/data.length);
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
    ctx.lineTo(w-pad, y0);
    ctx.stroke();
    return;
  }

  const accent = getComputedStyle(document.documentElement).getPropertyValue('--accent').trim() || "#d4af37";
  ctx.strokeStyle = opts.stroke || accent;
  ctx.lineWidth = 2;
  ctx.beginPath();

  for (let i=0;i<data.length;i++){
    const v = data[i];
    if (v === null) continue;
    const x = pad + (i/(data.length-1))*(w-2*pad);
    const y = pad + (1-((v-min)/(max-min||1)))*(h-2*pad);
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  }
  ctx.stroke();
}

function updateIndicators(ind){
  if (!ind || !ind.ok){
    $("indTrend").textContent = "...";
    $("indMomentum").textContent = "...";
    $("indRSI").textContent = "...";
    $("indSignal").textContent = "...";
    $("indNote").textContent = "داده‌ی کافی برای محاسبه شاخص‌ها وجود ندارد.";
    return;
  }

  $("indTrend").textContent = mapTrendFa(ind.trend);
  $("indMomentum").textContent = mapMomentumFa(ind.momentum);
  $("indRSI").textContent = fmtNum(ind.rsi14, 2);
  $("indSignal").textContent = mapSignalFa(ind.signal);

  const note = [];
  if (ind.sma50 !== null && ind.sma200 !== null) note.push(`SMA50=${fmtNum(ind.sma50,2)} • SMA200=${fmtNum(ind.sma200,2)}`);
  if (ind.bb_upper !== null && ind.bb_lower !== null) note.push(`BB=${fmtNum(ind.bb_lower,2)} تا ${fmtNum(ind.bb_upper,2)}`);
  if (ind.atr14 !== null) note.push(`ATR14=${fmtNum(ind.atr14,2)}`);
  $("indNote").textContent = note.join("  |  ");

  drawSparkline("sparkPrice", ind.close_series || []);
  drawSparkline("sparkRSI", ind.rsi_series || []);
  drawSparkline("sparkMACD", ind.macd_hist_series || [], {mode:"bars"});
}

function buildIndicatorTable(ind){
  const t = $("indTable");
  if (!t) return;
  t.innerHTML = "";
  if (!ind || !ind.ok){
    t.innerHTML = "<tr><td>وضعیت</td><td>داده کافی نیست</td></tr>";
    return;
  }

  const rows = [
    ["روند بازار", mapTrendFa(ind.trend)],
    ["مومنتوم", mapMomentumFa(ind.momentum)],
    ["سیگنال تکنیکال", mapSignalFa(ind.signal)],
    ["RSI(14)", fmtNum(ind.rsi14,2)],
    ["MACD", fmtNum(ind.macd,4)],
    ["سیگنال MACD", fmtNum(ind.macd_signal,4)],
    ["هیستوگرام MACD", fmtNum(ind.macd_hist,4)],
    ["SMA20", fmtNum(ind.sma20,2)],
    ["SMA50", fmtNum(ind.sma50,2)],
    ["SMA200", fmtNum(ind.sma200,2)],
  ];

  for (const [k,v] of rows){
    const tr = document.createElement('tr');
    const td1 = document.createElement('td');
    const td2 = document.createElement('td');
    td1.textContent = k;
    td2.textContent = v;
    tr.appendChild(td1);
    tr.appendChild(td2);
    t.appendChild(tr);
  }
}

function setImportant(list){
  const box = $("importantList");
  box.innerHTML = "";

  if (!Array.isArray(list) || !list.length){
    const d = document.createElement('div');
    d.className = 'muted';
    d.textContent = "خبر مهمی تشخیص داده نشد.";
    box.appendChild(d);
    return;
  }

  for (const it of list){
    const wrap = document.createElement('div');
    wrap.className = 'headline';

    const badge = document.createElement('div');
    badge.className = 'badge';
    const pct = Number(it.importance_pct || 0);
    badge.textContent = `${pct}%`;

    const content = document.createElement('div');
    content.className = 'content';

    const titleLine = document.createElement('div');
    titleLine.className = 'titleLine';
    const cat = it.category_fa || "";
    const dir = it.direction_fa || "";
    titleLine.textContent = `${cat} • ${dir}`;

    const meta = document.createElement('div');
    meta.className = 'meta';
    meta.textContent = it.text_fa || "";

    content.appendChild(titleLine);
    content.appendChild(meta);

    if (it.url){
      const a = document.createElement('a');
      a.href = it.url;
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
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

function setLinks(ulId, links){
  const ul = $(ulId);
  ul.innerHTML = "";
  if (!Array.isArray(links) || !links.length){
    const li = document.createElement('li');
    li.textContent = "موردی نیست.";
    ul.appendChild(li);
    return;
  }
  for (const it of links){
    const li = document.createElement('li');
    const a = document.createElement('a');
    a.href = it.url;
    a.target = '_blank';
    a.rel = 'noopener noreferrer';
    a.textContent = it.title || it.url;
    li.appendChild(a);
    ul.appendChild(li);
  }
}

async function refresh(){
  const connPill = $("connPill");
  try{
    const res = await fetch('/dashboard', {cache:'no-store'});
    if(!res.ok) throw new Error('HTTP ' + res.status);
    const data = await res.json();

    if (connPill) connPill.textContent = "وضعیت: متصل";

    // Footer timestamps
    const now = new Date();
    $("lastUpdate").textContent = "آخرین بروزرسانی صفحه: " + now.toLocaleString('fa-IR');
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
    $("priceClose").textContent = p.ok ? fmtNum(p.close, 2) : "...";
    $("priceTime").textContent = p.ok ? (`${p.time || ''}  ${p.date || ''}`.trim()) : "...";
    $("priceHigh").textContent = p.ok ? fmtNum(p.high, 2) : "...";
    $("priceLow").textContent = p.ok ? fmtNum(p.low, 2) : "...";

    // Bot
    const bot = data.bot || {};
    $("botLabel").textContent = mapBotLabelFa(bot.label);
    $("botScore").textContent = fmtNum(bot.score, 2);
    const riskTxt = bot.risk_mode ? (`فعال (${fmtPct(bot.risk_confidence || 0)})`) : (`غیرفعال (${fmtPct(bot.risk_confidence || 0)})`);
    $("botRisk").textContent = riskTxt;

    const reasons = $("botReasons");
    reasons.innerHTML = "";
    (bot.reasons || []).slice(0,6).forEach(r => {
      const div = document.createElement('div');
      div.className = 'reason';
      div.textContent = '• ' + r;
      reasons.appendChild(div);
    });

    // Summaries
    $("fundSummary").textContent = data.fundamental_summary || "...";
    $("techSummary").textContent = data.technical_summary || "...";

    // Important news
    setImportant(data.important_headlines || []);

    // Headlines lists
    setLinks('fundLinks', data.fundamental_headlines || []);
    setLinks('techLinks', data.technical_headlines || []);

    // Indicators + sparklines
    updateIndicators(data.indicators || {});
    buildIndicatorTable(data.indicators || {});

  }catch(e){
    if (connPill) connPill.textContent = "وضعیت: قطع";
  }
}

refresh();
setInterval(refresh, 60 * 1000);

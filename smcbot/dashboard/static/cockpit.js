{
const NQ = D.mode === 'nasdaq';
const T = D.closed, eq = equity(T), last = eq.length ? eq[eq.length - 1].v : 100;
const days = byDay(T), dayKeys = Object.keys(days).sort(), lastDay = dayKeys[dayKeys.length - 1];
const wins = T.filter(t => t.r > 0).length, P = pf(T);

// headline: the finding
document.getElementById('title').textContent = T.length
  ? `${pct(last - 100)} seit Start, ${T.length} Trades`
  : 'Noch keine abgeschlossenen Trades';
document.getElementById('subtitle').textContent = (D.period ? D.period + '. ' : '') + `${D.n_setups} Setups gefunden, ${D.open.length} offene Orders und Positionen.${D.spread ? ' ' + D.spread + '.' : ''}`;

// KPI cards
const roll = T.map((t, i) => { const s = T.slice(Math.max(0, i - 19), i + 1); return s.filter(x => x.r > 0).length / s.length * 100; });
let cum = 0; const cumR = T.map(t => cum += t.r);
const kpis = [
  ['Kontostand', pct(last - 100), cls(last - 100), 'seit Start, Start = 100 %', eq.map(p => p.v), last >= 100 ? 'var(--up)' : 'var(--down)'],
  ['Letzter Handelstag', lastDay ? pct(days[lastDay].pnl) : '–', lastDay ? cls(days[lastDay].pnl) : 'muted', lastDay ? `${dayFmt(lastDay)}, ${NQ ? 'höchstens ein Trade pro Tag' : 'Tageslimit −1,5 %'}` : 'noch kein Handelstag', dayKeys.slice(-20).map(k => days[k].pnl), 'var(--blue)'],
  ['Trefferquote', T.length ? Math.round(wins / T.length * 100) + ' %' : '–', 'muted', T.length ? `${wins} von ${T.length} Trades im Gewinn` : 'noch keine Trades', roll, '#9887ef'],
  ['Profit-Faktor', P === null ? '–' : P.toFixed(2).replace('.', ','), P === null ? 'muted' : P >= 1 ? 'up' : 'down', 'unter 1 heisst Verlust; Kurve = Summe R', cumR, 'var(--aqua)'],
];
document.getElementById('kpis').innerHTML = kpis.map((k, i) => `<div class="panel kpi c3"><h2>${esc(k[0])}</h2><div class="v num ${k[2]}">${esc(k[1])}</div><div class="d">${esc(k[3])}</div><svg id="sp${i}" aria-hidden="true"></svg></div>`).join('');
const drawSparks = () => kpis.forEach((k, i) => spark(document.getElementById('sp' + i), k[4], k[5]));

// equity chart with ranges and hover
let range = 'all';
const RANGES = [['1W', 7], ['1M', 31], ['3M', 92], ['1J', 366], ['Alles', 'all']];
const seg = document.getElementById('ranges');
seg.innerHTML = RANGES.map(([l, v]) => `<button type="button" data-v="${v}" class="${v === range ? 'on' : ''}">${l}</button>`).join('');
seg.addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; range = b.dataset.v; seg.querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b)); drawEq(); });
const box = document.getElementById('eq'), tip = document.getElementById('eqtip');
function drawEq() {
  const svg = box.querySelector('svg');
  if (eq.length < 2) { box.innerHTML = empty('Noch keine Kurve', 'Die Kurve erscheint nach den ersten zwei abgeschlossenen Trades.'); return; }
  const end = eq[eq.length - 1].t;
  const pts = range === 'all' ? eq : eq.filter(p => (end - p.t) / 864e5 <= +range);
  const start = range === 'all' ? null : eq.filter(p => (end - p.t) / 864e5 > +range).pop();
  const data = start ? [start, ...pts] : [{t: new Date(eq[0].t - 1), v: 100}, ...pts];
  const w = svg.clientWidth || 700, h = 260, L = 52, R = 12, Tp = 12, B = 26;
  svg.setAttribute('viewBox', `0 0 ${w} ${h}`);
  const t0 = +data[0].t, t1 = +data[data.length - 1].t || t0 + 1;
  let lo = Math.min(...data.map(p => p.v)), hi = Math.max(...data.map(p => p.v)); const pad = (hi - lo) * .12 || .5; lo -= pad; hi += pad;
  const x = t => L + (w - L - R) * ((+t - t0) / (t1 - t0 || 1)), y = v => Tp + (h - Tp - B) * (hi - v) / (hi - lo);
  const up = data[data.length - 1].v >= data[0].v, col = up ? 'var(--up)' : 'var(--down)';
  const p = data.map((q, i) => (i ? 'L' : 'M') + x(q.t).toFixed(1) + ',' + y(q.v).toFixed(1)).join('');
  let g = '';
  for (let k = 0; k <= 4; k++) { const v = lo + (hi - lo) * k / 4; g += `<line x1="${L}" x2="${w - R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--line)"/><text x="${L - 8}" y="${y(v) + 4}" text-anchor="end">${v.toFixed(1).replace('.', ',')} %</text>`; }
  for (let k = 0; k <= 4; k++) { const t = new Date(t0 + (t1 - t0) * k / 4); g += `<text x="${x(t)}" y="${h - 6}" text-anchor="${k === 0 ? 'start' : k === 4 ? 'end' : 'middle'}">${t.toLocaleDateString('de-CH', {day: 'numeric', month: 'short'})}</text>`; }
  if (lo < 100 && hi > 100) g += `<line x1="${L}" x2="${w - R}" y1="${y(100)}" y2="${y(100)}" stroke="var(--ink3)" stroke-dasharray="3 4"/>`;
  svg.innerHTML = `<defs><linearGradient id="eqg" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="${up ? '#22c55e' : '#ef4444'}" stop-opacity=".3"/><stop offset="1" stop-color="${up ? '#22c55e' : '#ef4444'}" stop-opacity="0"/></linearGradient></defs>`
    + g + `<path d="${p}L${x(data[data.length - 1].t)},${h - B}L${L},${h - B}Z" fill="url(#eqg)"/><path d="${p}" fill="none" stroke="${col}" stroke-width="2"/>`
    + `<line id="cx" y1="${Tp}" y2="${h - B}" stroke="var(--ink3)" visibility="hidden"/><circle id="cd" r="4.5" fill="${col}" stroke="var(--panel)" stroke-width="2" visibility="hidden"/>`;
  svg.onpointermove = e => {
    const r = svg.getBoundingClientRect(), mx = (e.clientX - r.left) * w / r.width;
    let best = data[0]; for (const q of data) if (Math.abs(x(q.t) - mx) < Math.abs(x(best.t) - mx)) best = q;
    const cx = svg.querySelector('#cx'), cd = svg.querySelector('#cd');
    cx.setAttribute('x1', x(best.t)); cx.setAttribute('x2', x(best.t)); cx.setAttribute('visibility', 'visible');
    cd.setAttribute('cx', x(best.t)); cd.setAttribute('cy', y(best.v)); cd.setAttribute('visibility', 'visible');
    tip.style.display = 'block';
    tip.innerHTML = `<b class="num">${esc((best.v).toFixed(2).replace('.', ','))} %</b><br><span class="muted">${esc(best.tr ? dt(best.tr.exit) + ' · ' + best.tr.symbol + ' ' + rr(best.tr.r) : 'Start')}</span>`;
    const px = x(best.t) * r.width / w; tip.style.left = Math.min(Math.max(px - 70, 0), r.width - 150) + 'px'; tip.style.top = (y(best.v) * r.height / h - 56) + 'px';
  };
  svg.onpointerleave = () => { tip.style.display = 'none'; svg.querySelectorAll('#cx,#cd').forEach(n => n.setAttribute('visibility', 'hidden')); };
}

// trades by market: donut
{
  const cnt = {}; for (const t of T) cnt[t.symbol] = (cnt[t.symbol] || 0) + 1;
  const el = document.getElementById('donut');
  if (!T.length) el.innerHTML = empty('Noch keine Trades', NQ ? 'Dieser Bot handelt nur den Nasdaq 100.' : 'Hier steht, wie sich die Trades auf Gold, EURUSD und GBPUSD verteilen.');
  else {
    const keys = ['XAUUSD', 'EURUSD', 'GBPUSD', 'NAS100'].filter(k => cnt[k]).concat(Object.keys(cnt).filter(k => !MKT[k]));
    let a = -Math.PI / 2, arcs = '';
    const R = 62, r = 44, c = 75;
    for (const k of keys) {
      const f = cnt[k] / T.length, b = a + f * 2 * Math.PI - (keys.length > 1 ? .03 : 0), big = b - a > Math.PI ? 1 : 0;
      const P = (rad, ang) => [c + rad * Math.cos(ang), c + rad * Math.sin(ang)];
      const [x1, y1] = P(R, a), [x2, y2] = P(R, b), [x3, y3] = P(r, b), [x4, y4] = P(r, a);
      arcs += f >= .999 ? `<circle cx="${c}" cy="${c}" r="${(R + r) / 2}" fill="none" stroke="${mkt(k)[2]}" stroke-width="${R - r}"/>`
        : `<path d="M${x1},${y1}A${R},${R} 0 ${big} 1 ${x2},${y2}L${x3},${y3}A${r},${r} 0 ${big} 0 ${x4},${y4}Z" fill="${mkt(k)[2]}"><title>${esc(k)}: ${cnt[k]} Trades</title></path>`;
      a += f * 2 * Math.PI;
    }
    el.innerHTML = `<div class="donut"><svg viewBox="0 0 150 150" width="150" height="150">${arcs}<text x="75" y="72" text-anchor="middle" fill="var(--ink2)" font-size="12">Trades</text><text x="75" y="92" text-anchor="middle" fill="var(--ink)" font-size="22" font-weight="700">${T.length}</text></svg>`
      + `<div class="legend">${keys.map(k => { const s = T.filter(t => t.symbol === k), sum = s.reduce((x, t) => x + t.pnl, 0); return `<div><i style="background:${mkt(k)[2]}"></i>${esc(k)}<span class="num">${Math.round(cnt[k] / T.length * 100)} % · <b class="${cls(sum)}">${esc(pct(sum))}</b></span></div>`; }).join('')}</div></div>`;
  }
}

// signals = latest setups with grade and decision
{
  const el = document.getElementById('signals');
  const DEC = {approved: ['freigegeben', 'ok'], vetoed: ['abgelehnt', 'no'], skipped: ['Regel-Filter', '']};
  el.innerHTML = D.setups.length ? '<div class="rows">' + D.setups.map(s => {
    const m = mkt(s.symbol), d = DEC[s.decision] || [s.decision || '', ''];
    return `<div class="row"><div class="sym"><i style="background:${m[2]}">${esc(m[1])}</i><div>${esc(s.symbol)}<div class="dim" style="font-weight:400;font-size:12.5px">${esc(dt(s.t))} · ${s.session === 'london' ? 'London' : 'New York'}</div></div></div>`
      + `<div class="${s.side === 1 ? 'up' : 'down'}">${s.side === 1 ? 'Long' : 'Short'}</div>`
      + `<div><span class="pill ${d[1]}">${esc(d[0])}</span></div><div><span class="grade" title="Note, nur Aufzeichnung">${esc(s.grade || '–')}</span></div></div>`;
  }).join('') + '</div>' : empty('Noch keine Setups', NQ ? 'Der Bot prüft an vollen US-Börsentagen alle 15 Minuten von 16:00 bis 21:00, ob der Nasdaq ausbricht.' : 'Der Scanner prüft jede 15-Minuten-Kerze in der London- und New-York-Session.');
}

// weekly result bars (last 12 weeks with trades)
{
  const el = document.getElementById('weeks');
  const wk = {};
  for (const t of T) { const d = new Date(t.day + 'T12:00:00'); d.setDate(d.getDate() - ((d.getDay() + 6) % 7)); const k = d.toISOString().slice(0, 10); (wk[k] ||= {pnl: 0, n: 0}); wk[k].pnl += t.pnl; wk[k].n++; }
  const ks = Object.keys(wk).sort().slice(-12);
  if (!ks.length) el.innerHTML = empty('Noch keine Wochen', 'Pro Woche ein Balken: grün im Plus, rot im Minus.');
  else {
    const mx = Math.max(...ks.map(k => Math.abs(wk[k].pnl))) || 1;
    el.innerHTML = `<div style="display:grid;grid-template-columns:repeat(${ks.length},minmax(0,1fr));gap:6px;align-items:center;height:180px">` + ks.map(k => {
      const v = wk[k].pnl, hgt = Math.max(2, Math.abs(v) / mx * 80);
      return `<div title="Woche ab ${esc(dayFmt(k))}: ${esc(pct(v))}, ${wk[k].n} Trades" style="height:100%;display:grid;grid-template-rows:1fr 1fr">`
        + `<div style="display:flex;align-items:flex-end;justify-content:center;border-bottom:1px solid var(--line)">${v > 0 ? `<div style="width:70%;max-width:28px;height:${hgt}%;background:var(--up);border-radius:4px 4px 0 0"></div>` : ''}</div>`
        + `<div style="display:flex;align-items:flex-start;justify-content:center">${v < 0 ? `<div style="width:70%;max-width:28px;height:${hgt}%;background:var(--down);border-radius:0 0 4px 4px"></div>` : ''}</div></div>`;
    }).join('') + `</div><div style="display:grid;grid-template-columns:repeat(${ks.length},minmax(0,1fr));gap:6px;font-size:11px;color:var(--ink3);text-align:center;margin-top:4px">${ks.map(k => `<div>${esc(k.slice(8,10) + '.' + k.slice(5,7) + '.')}</div>`).join('')}</div>`;
  }
}

// recent trades
{
  const el = document.getElementById('recent');
  const R = T.slice(-6).reverse();
  el.innerHTML = R.length ? '<div class="rows">' + R.map(t => { const m = mkt(t.symbol); return `<div class="row"><div class="sym"><i style="background:${m[2]}">${esc(m[1])}</i><div>${esc(t.symbol)}<div class="dim" style="font-weight:400;font-size:12.5px">${esc(dt(t.exit))}</div></div></div><div class="${t.side === 1 ? 'up' : 'down'}">${t.side === 1 ? 'Long' : 'Short'}</div><div class="num ${cls(t.r)}">${esc(rr(t.r))}</div><div class="num ${cls(t.pnl)}" style="font-weight:600">${esc(pct(t.pnl))}</div></div>`; }).join('') + '</div>'
    : empty('Noch keine Trades', 'Abgeschlossene Trades erscheinen hier mit Ergebnis in R und in Prozent.');
}

// bots + kill switch
{
  const NAMES = {feed: 'Datenfeed', scanner: 'Scanner', rater: 'Rater', risk: 'Risk Manager', executor: 'Executor', tracker: 'Tracker'};
  if (NQ) delete NAMES.rater;
  const by = Object.fromEntries(D.bots.map(b => [b.bot, b]));
  document.getElementById('bots').innerHTML = Object.entries(NAMES).map(([k, n]) => {
    const b = by[k];
    let col = 'var(--down)', txt = 'kein Lebenszeichen';
    if (b) {
      const fresh = b.age < 300 || D.mode === 'replay' || D.mode === 'paper_test';
      col = b.status !== 'ok' ? 'var(--down)' : fresh ? 'var(--up)' : 'var(--warn)';
      txt = b.status === 'stale' ? 'Kurse veraltet' : b.age < 90 ? 'gerade eben' : b.age < 3600 ? `vor ${Math.round(b.age / 60)} min` : `vor ${Math.round(b.age / 3600)} h`;
    }
    return `<div class="bot"><i class="dot" style="background:${col}"></i>${n}<span>${esc(txt)}</span></div>`;
  }).join('');
}

const ro = new ResizeObserver(() => { drawSparks(); drawEq(); }); ro.observe(document.getElementById('kpis')); ro.observe(box);
drawSparks(); drawEq();
}

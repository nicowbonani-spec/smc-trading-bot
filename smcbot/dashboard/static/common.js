const D = JSON.parse(document.getElementById('data').textContent);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const pct = (x, d = 2) => (x > 0 ? '+' : x < 0 ? '−' : '±') + Math.abs(x).toFixed(d).replace('.', ',') + ' %';
const rr = x => (x > 0 ? '+' : x < 0 ? '−' : '±') + Math.abs(x).toFixed(2).replace('.', ',') + 'R';
const cls = x => x > 0 ? 'up' : x < 0 ? 'down' : 'muted';
const MKT = {XAUUSD: ['Gold', 'Au', 'var(--orange)'], EURUSD: ['Euro / Dollar', '€$', 'var(--blue)'], GBPUSD: ['Pfund / Dollar', '£$', 'var(--aqua)'], NAS100: ['Nasdaq 100', 'NQ', '#9887ef']};
const mkt = s => MKT[s] || [s, s.slice(0, 2), 'var(--ink2)'];
const dt = s => { const d = new Date(s); return d.toLocaleString('de-CH', {day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit'}); };
const dayFmt = s => new Date(s + 'T12:00:00').toLocaleDateString('de-CH', {day: 'numeric', month: 'short'});
function equity(trades) { let e = 100; return trades.map(t => (e *= 1 + t.pnl / 100, {t: new Date(t.exit), v: e, tr: t})); }
function byDay(trades) {
  const m = {};
  for (const t of trades) { const d = m[t.day] ||= {pnl: 0, n: 0, w: 0, l: 0}; d.pnl += t.pnl; d.n++; t.r > 0 ? d.w++ : d.l++; }
  return m;
}
function pf(trades) { const w = trades.filter(t => t.r > 0).reduce((a, t) => a + t.r, 0), l = -trades.filter(t => t.r < 0).reduce((a, t) => a + t.r, 0); return l ? w / l : null; }
function spark(svg, vals, color) {
  const w = svg.clientWidth || 200, h = 42;
  svg.setAttribute('viewBox', `0 0 ${w} ${h}`);
  if (vals.length < 2) { svg.innerHTML = `<line x1="0" x2="${w}" y1="${h - 2}" y2="${h - 2}" stroke="var(--line)" stroke-dasharray="3 4"/>`; return; }
  const lo = Math.min(...vals), hi = Math.max(...vals), sp = hi - lo || 1;
  const pts = vals.map((v, i) => [i / (vals.length - 1) * w, h - 3 - (v - lo) / sp * (h - 6)]);
  const p = pts.map((q, i) => (i ? 'L' : 'M') + q[0].toFixed(1) + ',' + q[1].toFixed(1)).join('');
  const id = 'g' + Math.random().toString(36).slice(2, 7);
  svg.innerHTML = `<defs><linearGradient id="${id}" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="${color}" stop-opacity=".28"/><stop offset="1" stop-color="${color}" stop-opacity="0"/></linearGradient></defs>`
    + `<path d="${p}L${w},${h}L0,${h}Z" fill="url(#${id})"/><path d="${p}" fill="none" stroke="${color}" stroke-width="2"/>`;
}
function empty(title, text) { return `<div class="empty"><div><b>${esc(title)}</b>${esc(text)}</div></div>`; }

{
const T = D.closed, days = byDay(T);
const lastT = T.length ? T[T.length - 1].day : D.today;
let ym = (new URLSearchParams(location.search).get('m') || lastT).slice(0, 7);
const MONTHS = ['Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli', 'August', 'September', 'Oktober', 'November', 'Dezember'];
const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

function render() {
  const [Y, M] = ym.split('-').map(Number);
  const inMonth = T.filter(t => t.day.startsWith(ym));
  const tot = inMonth.reduce((a, t) => a + t.pnl, 0), P = pf(inMonth);
  const holds = inMonth.filter(t => t.hold !== null).map(t => t.hold);
  const avgHold = holds.length ? Math.round(holds.reduce((a, b) => a + b, 0) / holds.length) : null;
  const dk = Object.keys(days).filter(k => k.startsWith(ym));
  const best = dk.length ? dk.reduce((a, b) => days[b].pnl > days[a].pnl ? b : a) : null;
  document.getElementById('head').innerHTML =
    `<div><div class="month">${MONTHS[M - 1]}</div><div class="yr">${Y} · ${esc(D.mode === 'paper' ? 'Paper-Konto' : D.mode === 'replay' ? 'Replay' : D.mode)}</div></div>`
    + `<div class="tot"><div class="muted">Ergebnis im Monat</div><div class="v num ${cls(tot)}">${inMonth.length ? esc(pct(tot)) : '±0,00 %'}</div></div>`;
  const k = [['Trades', String(inMonth.length), ''], ['Ø Haltedauer', avgHold === null ? '–' : avgHold >= 120 ? (avgHold / 60).toFixed(1).replace('.', ',') + ' h' : avgHold + ' min', ''],
    ['Profit-Faktor', P === null ? '–' : P.toFixed(2).replace('.', ','), P === null ? '' : P >= 1 ? 'up' : 'down'],
    ['Bester Tag', best && days[best].pnl > 0 ? pct(days[best].pnl) : '–', best && days[best].pnl > 0 ? 'up' : '', best && days[best].pnl > 0 ? dayFmt(best) : '']];
  document.getElementById('mk').innerHTML = k.map(x => `<div class="panel kpi c3"><h2>${esc(x[0])}</h2><div class="v num ${x[2]}">${esc(x[1])}</div><div class="d">${esc(x[3] || '')}</div></div>`).join('');

  // weeks Monday..Friday covering the month
  const first = new Date(Y, M - 1, 1), start = new Date(first); start.setDate(1 - ((first.getDay() + 6) % 7));
  let html = ['Mo', 'Di', 'Mi', 'Do', 'Fr'].map(d => `<div class="hd">${d}</div>`).join('') + '<div class="hd w">Woche</div>';
  for (let w = new Date(start); w.getMonth() === M - 1 || w < first; w.setDate(w.getDate() + 7)) {
    let wp = 0, wn = 0, ww = 0, wl = 0;
    for (let i = 0; i < 5; i++) {
      const d = new Date(w); d.setDate(w.getDate() + i);
      const key = iso(d), v = days[key], out = d.getMonth() !== M - 1;
      if (v && !out) { wp += v.pnl; wn += v.n; v.pnl > 0 ? ww++ : v.pnl < 0 ? wl++ : 0; }
      const c = v ? (v.pnl > 0 ? 'win' : v.pnl < 0 ? 'loss' : '') : '';
      html += `<div class="day ${c} ${out ? 'out' : ''} ${key === D.today ? 'today' : ''}"><span class="n">${d.getDate()}</span>`
        + (v ? `<span class="p num">${esc(pct(v.pnl))}</span><span class="t">${v.n} Trade${v.n > 1 ? 's' : ''}</span>` : '') + '</div>';
    }
    html += `<div class="wk"><span class="p num ${cls(wp)}">${wn ? esc(pct(wp)) : '±0,00 %'}</span><span class="t">${wn ? `${ww} Gewinn- / ${wl} Verlusttage` : 'keine Trades'}</span></div>`;
  }
  document.getElementById('cal').innerHTML = html;
  history.replaceState(null, '', `?mode=${encodeURIComponent(D.mode)}&m=${ym}`);
}
document.getElementById('nav').addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b) return;
  const [Y, M] = ym.split('-').map(Number);
  const d = b.dataset.v === 'now' ? new Date() : new Date(Y, M - 1 + +b.dataset.v, 1);
  ym = iso(d).slice(0, 7); render();
});
render();
}

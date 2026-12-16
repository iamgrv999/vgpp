/* Drawn size of a work against its planned quantity, the same way on every screen (Step 4, Block / District
   review, Returned works). Areas are always in hectares; lengths follow the plan (km when planned in km,
   otherwise metres). The difference is signed: +12% = drawn larger than planned, -40% = smaller.
   More than ±20% is flagged for the reviewer; it never stops the plan from being sent.
   Geometry: { type: 'point' | 'line' | 'area', coords } with [lat, lng] pairs. No other library needed. */
const VGSIZE = (function () {
  const TOL = 20, R = 6371008.8, rad = (d) => d * Math.PI / 180;
  const hav = (a, b) => { const dLa = rad(b[0] - a[0]), dLo = rad(b[1] - a[1]);
    const h = Math.sin(dLa / 2) ** 2 + Math.cos(rad(a[0])) * Math.cos(rad(b[0])) * Math.sin(dLo / 2) ** 2; return 2 * R * Math.asin(Math.sqrt(h)); };
  const length = (pts) => pts.slice(1).reduce((s, p, i) => s + hav(pts[i], p), 0);
  /* small polygons (a few km at most): flat projection around the centre is accurate to well under 1% */
  const area = (pts) => { if (pts.length < 3) return 0; const lat0 = rad(pts.reduce((s, p) => s + +p[0], 0) / pts.length);
    const xy = pts.map(p => [rad(+p[1]) * R * Math.cos(lat0), rad(+p[0]) * R]); let s = 0;
    xy.forEach((p, i) => { const q = xy[(i + 1) % xy.length]; s += p[0] * q[1] - q[0] * p[1]; }); return Math.abs(s) / 2; };
  const num = (x, d) => x.toLocaleString('en-IN', { minimumFractionDigits: d, maximumFractionDigits: d });
  /* unit of the plan from the unit code (Step 2) or the printed quantity ("200 Metres", "1.5 Km", "2 Hectare") */
  const unitOf = (u) => { u = String(u || ''); return /kilomet|\bkm\b/i.test(u) ? 'km' : /met(re|er)/i.test(u) ? 'm' : /hectare|\bha\b/i.test(u) ? 'ha' : ''; };
  const fmtLen = (m, unit) => unitOf(unit) === 'km' || (unitOf(unit) !== 'm' && m >= 1000) ? `${num(m / 1000, m < 100 ? 3 : 2)} km` : `${num(Math.round(m), 0)} m`;
  const fmtArea = (m2) => { const ha = m2 / 10000; return `${num(ha, ha >= 10 ? 2 : ha >= 0.01 ? 3 : 4)} ha`; };
  const fmt = (v, unit) => v.m != null ? fmtLen(v.m, unit) : fmtArea(v.m2);
  const measure = (g) => !g ? null : g.type === 'line' ? { m: length(g.coords) } : g.type === 'area' ? { m2: area(g.coords) } : null;
  const planned = (qty, unit) => { const q = +qty, u = unitOf(unit); if (!(q > 0)) return null;
    return u === 'km' ? { m: q * 1000 } : u === 'm' ? { m: q } : u === 'ha' ? { m2: q * 10000 } : null; };
  /* { drawn, planned, d (signed %), off (beyond ±20%), text } or null when the work has no comparable size */
  function compare(g, qty, unit) {
    const v = measure(g), p = planned(qty, unit);
    if (!v || !p || (v.m != null) !== (p.m != null)) return null;
    const d = Math.round(100 * ((v.m != null ? v.m / p.m : v.m2 / p.m2) - 1)), off = Math.abs(d) > TOL;
    const pct = d === 0 ? 'same as plan' : `${d > 0 ? '+' : '−'}${Math.abs(d)}% vs plan`;
    return { drawn: fmt(v, unit), planned: fmt(p, unit), d, off, pct, text: `Drawn ${fmt(v, unit)} · Planned ${fmt(p, unit)} · ${pct}${off ? (d > 0 ? ' · larger than planned' : ' · smaller than planned') : ''}` };
  }
  const TITLE = `Difference between the drawn size and the planned quantity. Up to ±${TOL}% is acceptable; beyond that the work is flagged for the reviewer, but the plan can still be sent.`;
  const html = (c) => !c ? '' : `Drawn <b>${c.drawn}</b> · Planned <b>${c.planned}</b> · <span class="${c.off ? 'pct-off' : 'pct-ok'}" title="${TITLE}">${c.pct}${c.off ? (c.d > 0 ? ' · larger than planned' : ' · smaller than planned') : ''}</span>`;
  return { TOL, length, area, unitOf, fmtLen, fmtArea, fmt, measure, planned, compare, html, TITLE };
})();

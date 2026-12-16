/* External data from the government APIs, served by our own server (never fetched from the APIs directly).
   Estimates (DoRD Model Sharing), e-Jal recommended works, eGramSwaraj assets, Jal Shakti water sources.
   Requires shell.js (VG). */
const VGX = (function () {
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const UNIT = { hectare: 'hectare', hectares: 'hectare', ha: 'hectare', meters: 'metre', meter: 'metre', metres: 'metre', kilometers: 'km', km: 'km' };
  const u = (x) => UNIT[String(x || '').trim().toLowerCase()] || String(x || '').trim().toLowerCase();

  /* ₹ with Indian digit grouping: 12,34,567 */
  function inr(v) {
    const n = Math.round(+v || 0), s = String(Math.abs(n));
    const out = s.length > 3 ? s.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ',') + ',' + s.slice(-3) : s;
    return (n < 0 ? '-' : '') + '₹ ' + out;
  }

  let estP = null;
  const estimates = () => estP || (estP = firstLoad('data/estimates').then(r => (r.items ? r : { items: {}, status: null })));

  /* Same rule as the server (integrations/estimates.py): unit size given -> cost x quantity / unit size; else cost per work x quantity */
  function estimateFor(t, qty, workUnit) {
    if (!t || !(+qty > 0)) return null;
    let q = +qty;
    if (t.unit_value) { if (u(workUnit) === 'km' && u(t.unit) === 'metre') q *= 1000; if (u(workUnit) === 'metre' && u(t.unit) === 'km') q /= 1000; q /= +t.unit_value; }
    const r = (v) => Math.round((+v || 0) * q);
    return { total: r(t.total), labour: r((+t.unskilled || 0) + (+t.semi_skilled || 0) + (+t.skilled || 0)), material: r(t.material),
      persondays: Math.round((+t.persondays || 0) * q), basis: t.unit_value ? `${inr(t.total)} per ${t.unit_value} ${t.unit}` : `${inr(t.total)} per work`,
      labour_pct: t.labour_pct, material_pct: t.material_pct, as_of: t.as_of };
  }

  /* The model estimate chosen for a work (its saved template id), or the newest one for that work */
  function pickTemplate(est, cid, tid) {
    const t = (est || {})[cid];
    if (!t) return null;
    return (tid && (t.options || []).find(o => String(o.template_id) === String(tid))) || t;
  }
  /* estimate of a planned work row (uses the row's chosen model estimate) */
  const estimateOf = (est, r) => estimateFor(pickTemplate(est, r.cid, r.tid), r.qty, r.unit);

  /* "Updated 20 Nov, 4:10 PM · sample data" line under a list or map */
  function statusLine(st, name) {
    if (!st) return `<span class="muted">${esc(name)}: could not be loaded (the server did not answer, or your session has ended). Reload the page, or sign in again.</span>`;
    const when = st.updated_at ? new Date(st.updated_at).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }) : null;
    const bits = [`Source: ${esc(name)}`];
    bits.push(when ? `updated ${when}` : (st.refreshing ? 'loading for the first time…' : 'not loaded yet'));
    if (st.refreshing && when) bits.push('refreshing');
    if (st.mode === 'sample') bits.push(st.fallback ? '<b>sample data</b> (live API not reachable, retrying)' : '<b>sample data</b>');
    let html = bits.join(' · ');
    if (st.last_error) html += ` <span class="badge pending plain" title="${esc(st.last_error)}">Last refresh failed, showing saved data</span>`;
    return html;
  }

  /* On the very first visit nothing is saved yet: the server starts loading in the background, so ask again shortly. */
  async function firstLoad(path, tries = 12) {
    for (let i = 0, fails = 0; ; i++) {
      let r;
      try { r = await VG.api(path); } catch (e) {
        /* the server may still be starting (just after run_local.py starts) or briefly busy: try again a few times */
        if (e.status === 401 || e.status === 403 || ++fails > 5) return { items: [], status: null, error: e.status === 401 ? 'signin' : e.status === 403 ? 'access' : 'server' };
        await new Promise(ok => setTimeout(ok, 2000 * fails)); continue;
      }
      const st = r.status || {};
      if (!(st.refreshing && !st.updated_at) || i >= tries) return r;
      await new Promise(ok => setTimeout(ok, 2500));
    }
  }
  const assets = (gp) => firstLoad(`data/assets/${gp}`);
  const water = (gp) => firstLoad(`data/water/${gp}`);
  const photoUrl = (gp, id) => `${window.VGPP_API}data/assets/${gp}/photo/${encodeURIComponent(id)}`;
  /* <img> of an asset's photo, or nothing; a photo the source cannot give is simply removed */
  const photoImg = (gp, a, cls = 'pop-photo') => a && a.photo && a.src !== 'local' && gp
    ? `<img class="${cls}" alt="Photo of ${esc(a.work || 'asset')}" loading="lazy" src="${photoUrl(gp, a.id)}" onerror="this.remove()">` : '';
  const nrisAssets = (gp) => firstLoad(`data/nris-assets/${gp}`);
  /* NRIS duplicate check of one point; never throws (an error comes back in .error) */
  const nrisCheck = (gp, lat, lng) => VG.api('data/nris/feasibility', { method: 'POST', json: { gp, lat, lng } })
    .catch(e => ({ feasible: null, asset: null, error: e.message }));
  const recommendations = (gp) => VG.api(`data/recommendations/${gp}`);
  const runRecommendations = (gp) => VG.api(`data/recommendations/${gp}/run`, { method: 'POST' });

  /* eGramSwaraj asset status codes: only 178 (Completed) is documented so far */
  const STATUS = { '178': 'Completed' };
  const assetStatus = (c) => STATUS[c] || (c ? `Status code ${c}` : '');

  /* Buffer (m) per permissible work for the duplicate check; 100 m (GIZ flow 9.4.3) unless DoRD gives one per asset type */
  let bufP = null;
  const buffers = () => bufP || (bufP = VG.api('data/buffers').catch(() => ({ default_m: 100, by_work: {} })));
  const bufferFor = (cfg, cid) => { const c = cfg || { default_m: 100, by_work: {} }; return +((c.by_work || {})[String(cid)] || c.default_m || 100); };

  /* NRIS IDs of the works of a plan, by work id ({} when NRIS is not reachable) */
  const nrisWorks = (level, unit, fy) => VG.api(`data/nris/works/${level}/${unit}/${fy}`)
    .then(r => Object.fromEntries((r.items || []).map(x => [x.work_id, x]))).catch(() => ({}));
  /* one short line for a work: its NRIS ID, or why it has none yet */
  function nrisLabel(n) {
    if (!n) return 'NRIS ID: assigned at approval';
    if (n.approved_id) return `NRIS ID: ${n.approved_id}`;
    if (n.temp_id) return `NRIS temp ID: ${n.temp_id}`;
    if (n.status === 'duplicate') return 'NRIS: possible duplicate, no ID';
    if (n.status === 'failed') return 'NRIS ID: request failed, will retry';
    return 'NRIS ID: requested';
  }

  return { photoImg, photoUrl, esc, inr, estimates, estimateFor, pickTemplate, estimateOf, buffers, bufferFor, nrisWorks, nrisLabel, statusLine, assets, water, nrisAssets, nrisCheck, photoUrl, recommendations, runRecommendations, assetStatus };
})();

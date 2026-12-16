/* Live Block / District dashboard in the wireframe layout (sidebar sections): Overview, Approval Pipeline,
   Gram Panchayats, My Resolutions, Returned / rejected works. Data: GET /api/dashboard/{block|district}. Requires shell.js (VG). */
(function () {
  const LEVEL = document.body.dataset.role === 'district' ? 'district' : 'block';
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const review = (code, src) => `block-review.html?${LEVEL === 'district' ? 'level=district&' : ''}gp=${code}${src === 'block' ? '&src=block' : ''}`;
  const tag = (x) => x.src === 'block' ? '<div style="color:#7892a5">Block resolution</div>' : '';
  const STATE = { not_started: ['', 'Not started'], planning: ['Pending', 'Planning'], waiting: ['Ready', 'Waiting for you'], with_gp: ['returned', 'With the GP'], done: ['approved', 'Reviewed'] };
  const LV = { block: 'Block', district: 'District' };
  let D = null;
  function show(sec) {
    document.querySelectorAll('[data-sec]').forEach(b => { b.classList.toggle('on', b.dataset.sec === sec); b.setAttribute('aria-current', b.dataset.sec === sec ? 'page' : 'false'); });
    document.querySelectorAll('[data-panel]').forEach(p => { p.hidden = p.dataset.panel !== sec; });
    if (history.replaceState) history.replaceState(null, '', '#' + sec);
    if (window.vgppNotes && sec === 'queue') window.vgppNotes.readKinds(['review_waiting', 'resent']);
  }
  document.querySelector('.wf-nav').onclick = (e) => { const b = e.target.closest('[data-sec]'); if (b) show(b.dataset.sec); };
  function drawList() {
    const q = (document.getElementById('q').value || '').toLowerCase(), f = document.getElementById('st').value;
    const rows = D.blocks.flatMap(b => b.panchayats.map(p => ({ ...p, block: b.name }))).filter(p => (!q || (p.name + ' ' + p.code).toLowerCase().includes(q)) && (!f || p.state === f));
    document.getElementById('all').innerHTML = rows.slice(0, 400).map(p => { const [cls, lab] = STATE[p.state] || ['', p.state], c = p.counts || {};
      return `<tr><td style="color:#8399ac">${esc(p.code)}</td><td><b>${esc(p.name)}</b>${LEVEL === 'district' ? `<div style="color:#7892a5">${esc(p.block)} block</div>` : ''}</td><td style="text-align:right">${p.annual || '—'}</td>
        <td><span class="pill ${cls}">${esc(p.label || lab)}</span>${p.counts ? `<div style="color:#7892a5;margin-top:3px">${c.approved || 0} approved · ${(c.pending_block || 0) + (c.pending_district || 0)} in review · ${(c.returned || 0) + (c.correcting || 0)} returned · ${c.rejected || 0} rejected</div>` : ''}</td>
        <td>${p.counts ? `<a class="wf-link" href="${review(p.code)}">${p.waiting ? 'Review' : 'View'}</a>` : ''}</td></tr>`; }).join('')
      || '<tr><td colspan="5" class="empty">No Panchayats match.</td></tr>';
  }
  async function load() {
    try { D = await VG.api(`dashboard/${LEVEL}`); } catch (e) { document.getElementById('kpis').innerHTML = `<div class="wf-info" style="grid-column:1/-1">Could not load the dashboard: ${esc(e.message || '')}. Reload or sign in again.</div>`; return; }
    const t = D.totals;
    document.getElementById('unit-name').textContent = `${D.unit_name} ${LV[LEVEL]}`;
    document.getElementById('sync').textContent = 'Updated ' + new Date().toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' });
    const nq = document.getElementById('n-queue'); nq.textContent = t.waiting || ''; nq.hidden = !t.waiting;
    const nr = document.getElementById('n-ret'); const nret = D.decided.length; nr.textContent = nret || ''; nr.hidden = !nret;
    const ns = document.getElementById('n-res'); ns.textContent = D.my_resolutions.length || ''; ns.hidden = !D.my_resolutions.length;
    const IC = { people: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="9" cy="8" r="3"/><path d="M3 20v-2a6 6 0 0 1 12 0v2"/></svg>', doc: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M7 3h7l5 5v13H7z"/></svg>',
      clock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>', ok: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="9"/><path d="m8 12 2.5 2.5L16 9"/></svg>', ret: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 11a8 8 0 1 1 2 6M4 5v6h6"/></svg>' };
    const inr = (v) => { const s = String(Math.round(+v || 0)); return '₹ ' + (s.length > 3 ? s.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ',') + ',' + s.slice(-3) : s); };
    document.getElementById('kpis').innerHTML = [
      ['PANCHAYATS SUBMITTED', t.submitted, `of ${t.panchayats} Panchayats · ${t.started} have started planning`, '', IC.people],
      ['TOTAL ANNUAL WORKS', t.annual_works || 0, 'in submitted Gram Sabha resolutions', '', IC.doc],
      ['TOTAL ESTIMATED COST', inr(t.est_cost), t.est_missing ? `${t.est_missing} work${t.est_missing === 1 ? '' : 's'} without a model estimate` : 'DoRD model estimates', '', IC.doc],
      ['WAITING FOR YOU', t.works_waiting, `works in ${t.waiting} plan${t.waiting === 1 ? '' : 's'}`, 'o', IC.clock],
      [LEVEL === 'district' ? 'APPROVED' : 'FORWARDED TO DISTRICT', LEVEL === 'district' ? t.approved : t.forwarded, 'works', 'g', IC.ok], ['RETURNED', t.returned + t.rejected, `${t.returned} with the GP for correction`, 'r', IC.ret],
    ].map(([k, v, d, c, ic]) => `<article class="wf-kpi ${c}"><h2>${k}</h2><span class="ic">${ic}</span><div class="v">${v}</div><div class="d">${esc(d)}</div></article>`).join('');
    document.getElementById('wait-n').textContent = `${D.queue.length} plan${D.queue.length === 1 ? '' : 's'}`;
    document.getElementById('wait').innerHTML = D.queue.map(p => `<tr><td><b>${esc(p.name)}</b>${tag(p)}</td><td>${esc(p.submitted_on || '—')}<div style="color:#7892a5">${p.age_days} day${p.age_days === 1 ? '' : 's'} ago</div></td><td style="text-align:right">${p.waiting}</td><td><a class="btn sm" href="${review(p.code, p.src)}">Review</a></td></tr>`).join('')
      || '<tr><td colspan="4" class="empty">Nothing to review. All submitted works are decided.</td></tr>';
    const max = Math.max(1, ...D.age_buckets), lab = ['0–15 days', '16–30 days', '31–60 days', '60+ days'], col = ['#0b6094', '#d18925', '#c25b40', '#a94535'];
    document.getElementById('ages').innerHTML = D.age_buckets.map((n, i) => `<div class="agerow"><span>${lab[i]}</span><div class="bar"><span style="width:${100 * n / max}%;background:${col[i]}"></span></div><b>${n}</b></div>`).join('');
    document.getElementById('pipe').innerHTML = [['', t.submitted, 'plans submitted'], ['o', t.works_waiting, 'works waiting for you'], ['', t.forwarded, LEVEL === 'district' ? 'works reviewed by Block' : 'works forwarded to District'], ['g', t.approved, 'approved by District'], ['r', t.returned + t.rejected, 'returned']]
      .map(([c, v, l]) => `<div class="${c}"><b>${v}</b><small>${l}</small></div>`).join('');
    const all = D.blocks.flatMap(b => b.panchayats).filter(p => p.counts).concat(D.block_resolutions || []);
    document.getElementById('queue-rows').innerHTML = all.sort((a, b) => (b.waiting || 0) - (a.waiting || 0)).map(p => `<tr><td><b>${esc(p.name)}</b>${tag(p)}</td><td>${esc(p.submitted_on || '—')}</td><td><span class="pill ${(STATE[p.state] || [''])[0]}">${esc(p.label)}</span></td><td style="text-align:right">${p.waiting || 0}</td><td><a class="wf-link" href="${review(p.code, p.src)}">${p.waiting ? 'Review' : 'View'}</a></td></tr>`).join('')
      || '<tr><td colspan="5" class="empty">No Gram Sabha resolution has been submitted yet.</td></tr>';
    document.getElementById('res-rows').innerHTML = D.my_resolutions.map(r => `<tr><td><b>${esc(r.res_id)}</b><div style="color:#7892a5">${esc(r.unit_name)}</div></td><td>${esc(r.fy_display)}</td><td><span class="pill ${r.status}">${esc(r.status)}</span></td>
      <td>${r.approved_at ? `${esc(r.approved_by || '—')}<div style="color:#7892a5">${esc(r.approved_at)}</div>` : '—'}</td><td>${r.submitted_at ? `${esc(r.submitted_by || '—')}<div style="color:#7892a5">${esc(r.submitted_at)}</div>` : '—'}</td>
      <td style="white-space:nowrap"><a class="wf-link" href="approval.html?level=${LEVEL}">View</a>${r.approved_at ? ` · <a class="wf-link" href="${VG.a0Url(null, r.id)}" target="_blank" rel="noopener">A0 map</a>` : ''}</td></tr>`).join('')
      || `<tr><td colspan="6" class="empty">You have no ${LV[LEVEL]} resolution yet. Plan works with “Start planning”, then use the ${LV[LEVEL]} Panchayat approval.</td></tr>`;
    document.getElementById('ret-rows').innerHTML = D.decided.map(x => { const st = x.status, back = st.state === 'correcting' ? 'Corrected, not sent yet' : st.state === 'returned' ? `With the ${x.src === 'block' ? 'Block' : 'GP'} for correction` : 'Final';
      return `<tr class="ret"><td><b>${esc(x.gp)}</b><div style="color:#7892a5">${esc(x.res_id)} · ${esc(x.no)}</div>${tag(x)}</td><td>${esc(x.local || x.work)}<div style="color:#7892a5">${esc(x.work)}</div></td>
      <td><span class="pill ${st.state}">${esc(st.state === 'rejected' ? 'Rejected' : 'Returned')}</span></td><td style="color:#b64d37">${esc(st.reason || '—')}</td><td>${esc(back)}</td><td><a class="wf-link" href="${review(x.gp_code, x.src)}">View</a></td></tr>`; }).join('')
      || '<tr><td colspan="6" class="empty">You have not returned or rejected any work.</td></tr>';
    const n = (D.queue.length ? [`${D.queue.length} Gram Panchayat plan${D.queue.length > 1 ? 's' : ''} waiting for your review`] : []);
    /* the Block's own works the District returned: correct them from here */
    const fd = D.from_district || [];
    if (fd.length) {
      const rows = document.getElementById('ret-rows');
      if (!D.decided.length) rows.innerHTML = '';
      rows.insertAdjacentHTML('afterbegin', fd.map(x => `<tr class="ret"><td><b>${esc(x.gp)}</b><div style="color:#7892a5">${esc(x.res_id)} · ${esc(x.no)}</div><div style="color:#b64d37">Your Block resolution</div></td><td>${esc(x.local || x.work)}<div style="color:#7892a5">${esc(x.work)}</div></td>
        <td><span class="pill ${x.status.state}">${x.status.state === 'rejected' ? 'Rejected by District' : 'Returned by District'}</span></td><td style="color:#b64d37">${esc(x.status.reason || '—')}</td><td>${x.status.state === 'correcting' ? 'Corrected, not sent yet' : x.status.state === 'returned' ? 'Waiting for your correction' : 'Final'}</td>
        <td>${x.status.state === 'rejected' ? '' : `<a class="wf-link" href="returned.html?res=${x.resolution}&gp=${x.gp_code}">Correct →</a>`}</td></tr>`).join(''));
      nr.textContent = D.decided.length + fd.length; nr.hidden = false;
      n.push(`${fd.length} of your Block works came back from the District`);
    }
    drawList();
    document.getElementById('notes').innerHTML = n.map(x => `<a class="wf-note" href="#${/came back/.test(x) ? 'returned' : 'queue'}" onclick="document.querySelector('[data-sec=${/came back/.test(x) ? 'returned' : 'queue'}]').click()">${esc(x)} · Open →</a>`).join('');
  }
  document.getElementById('q').oninput = drawList; document.getElementById('st').onchange = drawList;
  window.addEventListener('vgpp-notes', () => { if (D) load(); });
  show(['overview', 'queue', 'gps', 'resolutions', 'returned'].includes(location.hash.slice(1)) ? location.hash.slice(1) : 'overview');
  load();
})();

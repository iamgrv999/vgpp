/* VGPP prototype – shared page shell, state and map helpers.
   Each page sets data-* attributes on <body>; this script draws the
   government header, application bar, stepper, action bar and footer. */
(function () {
  const B = document.body.dataset;
  const html = document.documentElement;
  const EMBED = new URLSearchParams(location.search).has('embed');
  if (EMBED) { document.body.style.background = '#f3f5f8'; }

  /* ---------- accessibility preferences ---------- */
  const fs = localStorage.getItem('vgpp.fs'); if (fs) html.classList.add(fs);
  if (localStorage.getItem('vgpp.contrast') === '1') html.classList.add('contrast');
  window.vgppFont = (c) => { html.classList.remove('fs-sm', 'fs-lg'); if (c) html.classList.add(c); localStorage.setItem('vgpp.fs', c || ''); };
  /* Short forms: the first use on a page gets its full form as a tooltip (dotted underline). */
  const ABBR = { GP: 'Gram Panchayat', FY: 'Financial Year', AAP: 'Annual Action Plan', WBM: 'Water Bound Macadam', IHHL: 'Individual Household Latrine', SLWM: 'Solid and Liquid Waste Management', PMGSY: 'Pradhan Mantri Gram Sadak Yojana', NRSC: 'National Remote Sensing Centre', LULC: 'Land Use / Land Cover', SHG: 'Self Help Group' };
  function markAbbr() {
    const seen = new Set(), re = new RegExp('\\b(' + Object.keys(ABBR).join('|') + ')\\b');
    const w = document.createTreeWalker(document.getElementById('main') || document.body, NodeFilter.SHOW_TEXT), todo = []; let n;
    while ((n = w.nextNode())) { const pe = n.parentElement; if (!pe || pe.closest('script,style,abbr,option,select,textarea,input,.leaflet-container,button')) continue; const m = n.nodeValue.match(re); if (m && !seen.has(m[1])) { seen.add(m[1]); todo.push([n, m]); } }
    todo.forEach(([n, m]) => { const after = n.splitText(m.index); after.nodeValue = after.nodeValue.slice(m[1].length); const a = document.createElement('abbr'); a.title = ABBR[m[1]]; a.textContent = m[1]; n.parentNode.insertBefore(a, after); });
  }
  window.addEventListener('load', () => setTimeout(markAbbr, 1200));
  window.vgppContrast = () => { const on = html.classList.toggle('contrast'); localStorage.setItem('vgpp.contrast', on ? '1' : '0'); };

  /* ---------- users by role ---------- */
  const USERS = {  // only used before sign-in: no person or place is assumed
    gp:       { name: 'Panchayat Planner', role: 'Gram Panchayat Planner', init: 'GP', crumbs: [] },
    block:    { name: 'Block Programme Officer', role: 'Block Approver', init: 'BP', crumbs: [] },
    district: { name: 'District Programme Coordinator', role: 'District Approver', init: 'DC', crumbs: [] },
  };
  /* Signed-in user from the API (stored at sign-in). The server checks the role and area on every call. */
  const SU = (() => { try { return JSON.parse(sessionStorage.getItem('vgpp.user') || 'null'); } catch (e) { return null; } })();
  const ROLE_LABEL = { gp: 'Gram Panchayat Planner', block: 'Block Approver', district: 'District Authority', mord: 'MoRD', state: 'State Admin', ministry: 'Ministry Official', sysadmin: 'System Admin' };
  const ROLE = SU ? SU.role : (B.role || 'gp');
  /* Block and District users plan with the same five steps inside a chosen Panchayat ("higher-level planning"). */
  const BLOCK_MODE = (ROLE === 'block' || ROLE === 'district') && B.nav === 'planning';
  const LV = ROLE === 'district' ? 'District' : 'Block';
  const STEPS = [
    ['step1-assets.html', 'Available Assets'],
    ['step2-requirements.html', 'New Requirements'],
    ['step3-familiarisation.html', 'Familiarisation'],
    ['step4-mapping.html', 'VGPP Mapping'],
    BLOCK_MODE ? ['step5-resolution.html', LV + ' Panchayat Resolution'] : ['step5-resolution.html', 'Gram Sabha Resolution'],
  ];
  /* Block planning needs a Panchayat chosen on Select Panchayat (held in the server session). */
  if (BLOCK_MODE && SU && !SU.planning_gp && !EMBED) { location.replace('block-select.html'); return; }
  /* Each page is only for the roles that use it; anyone else is taken to their own dashboard. (The server checks every call too.) */
  const PAGE = location.pathname.split('/').pop() || 'index.html';
  const HOME_OF = { gp: 'dashboard.html', block: 'block-dashboard.html', district: 'district-dashboard.html', mord: 'overview.html', state: 'overview.html', ministry: 'overview.html', sysadmin: 'admin-users.html' };
  const ALLOW = { 'dashboard.html': ['gp'], 'block-dashboard.html': ['block'], 'block-select.html': ['block', 'district'], 'district-dashboard.html': ['district'], 'block-review.html': ['block', 'district'], 'data-sources.html': ['district', 'sysadmin'], 'admin-users.html': ['sysadmin'], 'overview.html': ['state', 'ministry', 'mord'] };
  const allowed = ALLOW[PAGE] || (/^step\d|^approval\.html$/.test(PAGE) ? ['gp', 'block', 'district'] : null);
  if (SU && !EMBED && allowed && !allowed.includes(SU.role) && HOME_OF[SU.role]) {
    sessionStorage.setItem('vgpp.flash', JSON.stringify({ msg: 'That page is not part of your role, so your dashboard has been opened.', kind: 'warn' }));
    location.replace(HOME_OF[SU.role]); return;
  }
  if (BLOCK_MODE) { ['nextLabel', 'prevLabel'].forEach(k => { if (B[k]) B[k] = B[k].replace('Gram Sabha', LV + ' Panchayat'); }); }
  /* Approval process: four informational stages (not links), replacing the five planning steps. */
  const APPROVAL_STAGES = [['View'], ['Approve'], ['Print'], ['Upload']];

  const strip = `
  <a class="skip" href="#main">Skip to main content</a>
  <div class="gov-strip"><div class="wrap">
    <div class="left"><b>Government of India</b></div>
    <div class="tools" role="toolbar" aria-label="Accessibility options">
      <a href="#main">Skip to main content</a>
      <a href="#" onclick="return false">Screen Reader Access</a>
      <span class="fs"><button onclick="vgppFont('fs-sm')" aria-label="Decrease text size">A-</button><button onclick="vgppFont('')" aria-label="Normal text size">A</button><button onclick="vgppFont('fs-lg')" aria-label="Increase text size">A+</button></span>
      <button onclick="vgppContrast()" aria-label="Toggle high contrast"><svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.5" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M8 1.5a6.5 6.5 0 0 1 0 13Z" fill="currentColor"/></svg> Contrast</button>
    </div>
  </div></div>
  <header class="gov-header"><div class="wrap">
    <a class="brand" href="index.html" aria-label="Department of Rural Development – VGPP home">
      <img src="assets/img/emblem.png" alt="National Emblem of India">
      <div class="names">
        <div class="dept-en">Department of Rural Development</div>
        <div class="ministry">Ministry of Rural Development, Government of India</div>
      </div>
    </a>
    <div class="header-right">
      <div class="app-mark"><div class="t1">Viksit Gram Panchayat Planning</div><div class="t2">VGPP · VB-G RAM G</div></div>
      <img class="partner" src="assets/img/nrsc-bhuvan.png" alt="NRSC Bhuvan">
    </div>
  </div></header>
  <div class="tricolor" aria-hidden="true"></div>`;

  /* Full-screen work layout (as in the original wireframe) for the planning steps, approval and review pages:
     one slim header with the step tracker, a location row, the work area filling the screen, and the bottom bar.
     Home, sign-in and dashboards keep the full government header. */
  const FOCUS = !EMBED && B.shell === 'app' && !!(B.step || B.approval || B.focus);
  let top = strip;
  if (FOCUS) {
    document.body.classList.add('focus'); html.classList.add('focus');
    const u = SU ? { crumbs: SU.crumbs.slice() } : { crumbs: (USERS[ROLE] || USERS.gp).crumbs.slice() };
    if (BLOCK_MODE) u.crumbs.push((SU && SU.planning_gp && SU.planning_gp.name) || '');
    const home = ROLE === 'block' ? 'block-dashboard.html' : ROLE === 'district' ? 'district-dashboard.html' : 'dashboard.html';
    const links = ROLE === 'gp'
      ? [['dashboard.html', 'Dashboard'], ['step1-assets.html', 'Plan'], ['approval.html', 'Approval']]
      : ROLE === 'block'
        ? [['block-dashboard.html', 'Dashboard'], ['block-select.html', 'Plan'], ['approval.html?level=block', 'Approval'], ['block-review.html', 'Review']]
        : [['district-dashboard.html', 'Dashboard'], ['block-review.html?level=district', 'Review'], ['data-sources.html', 'Data sources']];
    let track = '';
    if (B.step) {
      const s = +B.step;
      track = `<nav class="fx-track" aria-label="Planning steps"><ol>${STEPS.map(([h, en], i) => {
        const cls = i + 1 < s ? 'done' : i + 1 === s ? 'now' : '';
        return `<li class="${cls}"><a href="${h}" ${i + 1 === s ? 'aria-current="step"' : ''} title="${en}"><span class="n">${i + 1 < s ? '✓' : i + 1}</span><span class="lbl">${en}</span></a></li>`;
      }).join('')}</ol></nav>`;
    } else if (B.approval) {
      track = `<nav class="fx-track" aria-label="Approval stages (information only)"><ol id="approval-stages">${APPROVAL_STAGES.map(([en], i) =>
        `<li data-stage="${i + 1}"><span class="st-item" title="${en}"><span class="n">${i + 1}</span><span class="lbl">${en}</span></span></li>`).join('')}</ol></nav>`;
    } else if (B.focusSteps) {
      const names = B.focusSteps.split('|'), s = +(B.focusActive || 1);
      track = `<nav class="fx-track" aria-label="Review stages (information only)"><ol id="focus-stages">${names.map((en, i) =>
        `<li data-stage="${i + 1}" class="${i + 1 < s ? 'done' : i + 1 === s ? 'now' : ''}"><span class="st-item"><span class="n">${i + 1 < s ? '✓' : i + 1}</span><span class="lbl">${en}</span></span></li>`).join('')}</ol></nav>`;
    }
    top = `
  <a class="skip" href="#main">Skip to main content</a>
  <header class="fx-head">
    <a class="fx-brand" href="${home}" aria-label="VGPP dashboard"><img src="assets/img/emblem.png" alt="National Emblem of India"><span>Ministry of Rural<br>Development</span></a>
    <div class="fx-mid"><p class="fx-title">Viksit Gram Panchayat Planning</p>${track}</div>
    <div class="fx-right">
      <span class="fx-tools" role="toolbar" aria-label="Accessibility options"><button onclick="vgppFont('fs-sm')" aria-label="Decrease text size">A-</button><button onclick="vgppFont('')" aria-label="Normal text size">A</button><button onclick="vgppFont('fs-lg')" aria-label="Increase text size">A+</button><button onclick="vgppContrast()" aria-label="Toggle high contrast" title="Contrast"><svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.5" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M8 1.5a6.5 6.5 0 0 1 0 13Z" fill="currentColor"/></svg></button></span>
<button type="button" class="vg-bell" id="vg-bell" aria-label="Notifications" title="Notifications" hidden><svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/></svg><span class="vg-cnt" id="vg-cnt" hidden></span></button>
      <a class="fx-out" href="login.html" id="sign-out">Sign out</a>
      <img class="fx-partner" src="assets/img/nrsc-bhuvan.png" alt="NRSC Bhuvan">
    </div>
  </header>
  <div class="fx-ctx">
    <svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M12 21s7-6 7-12a7 7 0 1 0-14 0c0 6 7 12 7 12Z"/><circle cx="12" cy="9" r="2.5"/></svg>
    <div class="fx-chips" aria-label="Location">${u.crumbs.map((c, i) => (i ? '<span class="sep">›</span>' : '') + `<span class="chip${i === u.crumbs.length - 1 ? ' on' : ''}">${c}</span>`).join('')}</div>
    <span class="fx-page" id="fx-page"></span>
    <div class="fx-acts" id="fx-acts"></div>
    <nav class="fx-links" aria-label="Main">${links.map(([h, l]) => `<a href="${h}">${l}</a>`).join('')}</nav>
  </div>`;
  } else if (B.shell === 'app') {
    const base = USERS[ROLE] || USERS.gp;
    const u = SU ? { name: SU.name, role: ROLE_LABEL[SU.role] + (SU.role === 'block' && SU.crumbs[2] ? ' · ' + SU.crumbs[2] : SU.role === 'district' && SU.crumbs[1] ? ' · ' + SU.crumbs[1] : ''), init: SU.name.split(/\s+/).map(w => w[0]).join('').slice(0, 2).toUpperCase(), crumbs: SU.crumbs.slice() } : { ...base, crumbs: base.crumbs.slice() };
    /* Planning pages show the active plan's location: a block approver plans inside the chosen Panchayat. */
    if (BLOCK_MODE) u.crumbs.push((SU && SU.planning_gp && SU.planning_gp.name) || '');
    const nav = ROLE === 'gp'
      ? [['dashboard.html', 'Dashboard', 'dashboard'], ['step1-assets.html', 'Plan Preparation', 'planning'], ['approval.html', 'Gram Sabha Approval', 'resolutions']]
      : ROLE === 'block'
        ? [['block-dashboard.html', 'Dashboard', 'dashboard'], ['block-select.html', 'Block Planning', 'planning'], ['approval.html?level=block', 'Block Panchayat Approval', 'resolutions'], ['block-review.html', 'Review Queue', 'review']]
        : ROLE === 'sysadmin'
          ? [['admin-users.html', 'User Management', 'users'], ['data-sources.html', 'Data Sources', 'data']]
          : ['state', 'ministry', 'mord'].includes(ROLE)
            ? [['overview.html', 'Overview', 'overview']]
            : [['district-dashboard.html', 'Dashboard', 'dashboard'], ['block-select.html', 'District Planning', 'planning'], ['approval.html?level=district', 'District Panchayat Approval', 'resolutions'], ['block-review.html?level=district', 'Review Queue', 'review'], ['data-sources.html', 'Data Sources', 'data']];
    top += `
    <div class="appbar"><div class="wrap">
      <div class="app-name">VGPP <span>Portal</span></div>
      <nav aria-label="Main">${nav.map(([h, l, k]) => `<a href="${h}" class="${B.nav === k ? 'on' : ''}">${l}</a>`).join('')}</nav>
      <div class="user"><div class="who">${u.name}<small>${u.role}</small></div><button type="button" class="vg-bell" id="vg-bell" aria-label="Notifications" title="Notifications" hidden><svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/></svg><span class="vg-cnt" id="vg-cnt" hidden></span></button><div class="avatar" aria-hidden="true">${u.init}</div><a class="out" href="login.html" id="sign-out">Sign out</a></div>
    </div></div>
    <div class="context"><div class="wrap">
      <div class="crumbs" aria-label="Location"><svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true" style="color:var(--muted)"><path d="M12 21s7-6 7-12a7 7 0 1 0-14 0c0 6 7 12 7 12Z"/><circle cx="12" cy="9" r="2.5"/></svg>${u.crumbs.map((c, i) => (i ? '<span class="sep">›</span>' : '') + (i === u.crumbs.length - 1 ? `<b>${c}</b>` : `<span>${c}</span>`)).join('')}</div>
      <div class="meta">${B.context || `<span>Financial Year <b>2027–28</b></span>${BLOCK_MODE ? `<span><span class="badge info">${LV} planning</span></span>` : ''}`}</div>
    </div></div>`;
    if (B.approval) {
      top += `<nav class="stepper approval-stages" aria-label="Approval stages (information only)"><ol id="approval-stages">${APPROVAL_STAGES.map(([en], i) =>
        `<li data-stage="${i + 1}"><span class="st-item"><span class="n">${i + 1}</span><span class="lbl"><b>${en}</b></span></span></li>`).join('')}</ol></nav>`;
    }
    if (B.step) {
      const s = +B.step;
      top += `<nav class="stepper" aria-label="Planning steps"><ol>${STEPS.map(([h, en], i) => {
        const cls = i + 1 < s ? 'done' : i + 1 === s ? 'now' : '';
        return `<li class="${cls}"><a href="${h}" ${i + 1 === s ? 'aria-current="step"' : ''}><span class="n">${i + 1 < s ? '✓' : i + 1}</span><span class="lbl"><b>${en}</b></span></a></li>`;
      }).join('')}</ol></nav>`;
    }
  } else {
    top += `
    <div class="appbar"><div class="wrap">
      <div class="app-name">VGPP <span>Portal</span></div>
      <nav aria-label="Main">${[['index.html', 'Home', 'home'], ['index.html#about', 'About VGPP', 'about'], ['index.html#process', 'Planning Process', 'process'], ['#', 'Guidelines', 'g'], ['#', 'Help & Contact', 'h']].map(([h, l, k]) => `<a href="${h}" class="${B.nav === k ? 'on' : ''}">${l}</a>`).join('')}</nav>
      <div class="user"><a class="out" href="login.html">Sign in</a></div>
    </div></div>`;
  }
  const BARE = EMBED || B.shell === 'none';  // stand-alone sheets (e.g. the A0 map sheet) draw no portal chrome
  if (!BARE) document.body.insertAdjacentHTML('afterbegin', top);
  /* ---------- in-app notifications: bell with the unread count, a short list, and badges on dashboard tabs ---------- */
  if (!BARE && SU) setTimeout(() => {
    const bell = document.getElementById('vg-bell'); if (!bell) return;
    bell.hidden = false;
    const esc = (t) => String(t == null ? '' : t).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const panel = document.createElement('div'); panel.className = 'vg-notes'; panel.hidden = true; panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-label', 'Notifications');
    document.body.appendChild(panel);
    let last = { unread: 0, items: [], by_kind: {} };
    const paint = () => {
      const c = document.getElementById('vg-cnt'); c.hidden = !last.unread; c.textContent = last.unread > 9 ? '9+' : last.unread;
      bell.title = last.unread ? `${last.unread} new notification${last.unread > 1 ? 's' : ''}` : 'Notifications';
      document.querySelectorAll('[data-note-kinds]').forEach(el => { const n = el.dataset.noteKinds.split(',').reduce((t, k) => t + (last.by_kind[k] || 0), 0); el.textContent = n || ''; el.hidden = !n; });
      panel.innerHTML = `<div class="vg-notes-h"><b>Notifications</b>${last.unread ? '<button type="button" id="vg-readall">Mark all as read</button>' : ''}</div>`
        + (last.items.length ? last.items.map(n => `<a href="${esc(n.link || '#')}" data-nid="${n.id}" class="${n.read ? '' : 'new'}"><b>${esc(n.title)}</b><span>${esc(n.message)}</span><small>${esc(n.at)}</small></a>`).join('') : '<p class="muted small" style="padding:12px">No notifications yet.</p>');
    };
    const load = () => VG.api('notifications').then(r => { last = r; paint(); window.dispatchEvent(new CustomEvent('vgpp-notes', { detail: r })); }).catch(() => null);
    bell.onclick = (e) => { e.stopPropagation(); panel.hidden = !panel.hidden; const b = bell.getBoundingClientRect(); panel.style.top = (b.bottom + 6 + window.scrollY) + 'px'; panel.style.right = Math.max(8, innerWidth - b.right - 8) + 'px'; };
    document.addEventListener('click', (e) => { if (!panel.hidden && !panel.contains(e.target) && e.target !== bell) panel.hidden = true; });
    panel.addEventListener('click', async (e) => {
      if (e.target.id === 'vg-readall') { e.preventDefault(); await VG.api('notifications/read-all', { method: 'POST', json: { kinds: [] } }).catch(() => null); load(); return; }
      const a = e.target.closest('a[data-nid]'); if (!a) return;
      e.preventDefault(); await VG.api(`notifications/${a.dataset.nid}/read`, { method: 'POST' }).catch(() => null);
      const href = a.getAttribute('href'); if (href && href !== '#') location.href = href; else load();
    });
    window.vgppNotes = { load, readKinds: (kinds) => VG.api('notifications/read-all', { method: 'POST', json: { kinds } }).then(load).catch(() => null) };
    load(); setInterval(load, 60000);
  }, 0);
  if (FOCUS) {
    const h1 = document.querySelector('.page-head h1'), fp = document.getElementById('fx-page');
    const name = h1 ? (h1.firstChild && h1.firstChild.nodeType === 3 ? h1.firstChild.textContent : h1.textContent).trim() : document.title.split('|')[0].replace(/^Step \d+ · /, '').trim();
    fp.textContent = name;
    /* Keep the page title in step with pages that rename it (e.g. Block Panchayat Resolution). */
    if (h1) new MutationObserver(() => { fp.textContent = (h1.firstChild && h1.firstChild.nodeType === 3 ? h1.firstChild.textContent : h1.textContent).trim(); }).observe(h1, { childList: true, subtree: true, characterData: true });
    const p = document.querySelector('.page-head p'); if (p && !p.title) p.title = p.textContent.trim();
    /* more room for the work: the page's buttons go into the location bar and the intro line is dropped */
    const ph = document.querySelector('.page-head'), acts = ph && ph.querySelector('.actions');
    if (acts) document.getElementById('fx-acts').append(...acts.children);
    if (ph) ph.style.display = 'none';
    /* Collapsible side panel next to the map (the wireframe's "Works" tab): gives the map the full width. */
    document.querySelectorAll('.work-area').forEach((wa) => {
      const kids = [...wa.children], side = kids[0], mapCard = kids.find(k => k.classList.contains('map-card'));
      if (!side || !mapCard || side === mapCard) return;
      const h = side.querySelector('.card-head h3'), label = side.dataset.panel || (h ? h.firstChild.textContent.trim() : 'List');
      const btn = document.createElement('button');
      btn.type = 'button'; btn.className = 'fx-panel-toggle no-print'; btn.setAttribute('aria-expanded', 'true');
      btn.title = 'Hide or show the ' + label.toLowerCase() + ' panel'; btn.innerHTML = '<span></span>';
      btn.querySelector('span').textContent = label;
      btn.onclick = () => { const c = wa.classList.toggle('panel-hidden'); btn.setAttribute('aria-expanded', String(!c)); setTimeout(() => window.dispatchEvent(new Event('resize')), 30); };
      mapCard.appendChild(btn); mapCard.classList.add('has-panel-toggle');
    });
  }

  /* ---------- action bar (planning steps) ---------- */
  if (!EMBED && (B.prev || B.next)) {
    document.body.insertAdjacentHTML('beforeend', `
    <div class="actionbar no-print"><div class="wrap">
      ${B.prev ? `<a class="btn outline" href="${B.prev}">← ${B.prevLabel || 'Previous'}</a>` : '<span></span>'}
      <div class="status" id="action-status">${B.status || 'All changes are saved automatically'}</div>
      <button class="btn ghost" type="button" onclick="vgppToast('Draft saved')">Save draft</button>
      ${B.next ? `<a class="btn" href="${B.next}">${B.nextLabel || 'Save & continue'} →</a>` : ''}
    </div></div>`);
  }

  /* ---------- footer (not on full-screen work pages) ---------- */
  if (!BARE && !FOCUS) document.body.insertAdjacentHTML('beforeend', `
  <footer class="gov-footer"><div class="wrap">
    <div class="links"><a href="#">Website Policies</a><a href="#">Terms of Use</a><a href="#">Privacy Policy</a><a href="#">Accessibility Statement</a><a href="#">Help</a><a href="#">Contact Us</a><a href="#">Feedback</a><a href="#">Sitemap</a></div>
    <div class="bottom">
      <span>Content owned by the Department of Rural Development, Ministry of Rural Development, Government of India.</span>
      <span class="proto">VGPP MVP · data from the government APIs</span> <span id="api-status" style="margin-left:12px;color:#b9c8da">API: checking…</span>
    </div>
  </div></footer>`);
  document.body.insertAdjacentHTML('beforeend', `<div id="toast" role="status" style="position:fixed;left:50%;bottom:76px;transform:translateX(-50%);background:#0a3f62;color:#fff;padding:8px 16px;border-radius:4px;font-size:.85rem;display:none;z-index:999"></div>`);
  /* API base is relative to the app path, e.g. /vbgramg/vgpp/ -> /vbgramg/vgpp/api/ */
  window.VGPP_API = new URL('api/', location.href.replace(/[^/]*$/, '')).pathname;
  fetch(window.VGPP_API + 'health').then(r => r.ok ? r.json() : Promise.reject()).then(j => { const e = document.getElementById('api-status'); if (e) { e.textContent = 'API: connected (' + j.version + ')'; e.style.color = '#8fd19e'; } })
    .catch(() => { const e = document.getElementById('api-status'); if (e) e.textContent = 'API: not reachable'; });
  window.vgppToast = (m) => { const t = document.getElementById('toast'); t.textContent = m; t.style.display = 'block'; clearTimeout(t._h); t._h = setTimeout(() => (t.style.display = 'none'), 2200); };
  window.VGPP_BLOCK_MODE = BLOCK_MODE;
  window.VGPP_PLAN_LEVEL = BLOCK_MODE ? (ROLE === 'district' ? 'district' : 'block') : 'gp';
  /* District planning reuses the Block planning screens: their wording says "District" instead of "Block".
     A "Block" followed by a zero-width space names the real Block (for example its works) and is kept. */
  const districtWords = ROLE === 'district' && (BLOCK_MODE || B.nav === 'select' || (PAGE === 'approval.html' && /level=district/.test(location.search)));
  if (districtWords) {
    const swap = (t) => t.replace(/\bBlock(?!\u200b)\b/g, 'District').replace(/\bBLOCK(?!\u200b)\b/g, 'DISTRICT').replace(/\bblock(?!\u200b) (works|requirements|plan|perspective|annual|approval|resolution|planning)\b/g, 'district $1');
    const CODE = /^(SCRIPT|STYLE|TEXTAREA|INPUT)$/;  /* never touch page code or what people type */
    const walk = (root) => { if (CODE.test(root.nodeName)) return; const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, { acceptNode: (t) => CODE.test((t.parentNode || {}).nodeName) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT }); let n; while ((n = w.nextNode())) { const v = swap(n.nodeValue); if (v !== n.nodeValue) n.nodeValue = v; }
      root.querySelectorAll && root.querySelectorAll('[placeholder],[title],[aria-label]').forEach(el => ['placeholder', 'title', 'aria-label'].forEach(a => { const v = el.getAttribute(a); if (v && swap(v) !== v) el.setAttribute(a, swap(v)); })); };
    const main = document.body; walk(main); document.title = swap(document.title);
    const tt = document.querySelector('title'); if (tt) new MutationObserver(() => { const v = swap(document.title); if (v !== document.title) document.title = v; }).observe(tt, { childList: true, characterData: true, subtree: true });
    new MutationObserver((ms) => ms.forEach(m => { m.addedNodes.forEach(n => { if (n.nodeType === 3 && !CODE.test((n.parentNode || {}).nodeName)) { const v = swap(n.nodeValue); if (v !== n.nodeValue) n.nodeValue = v; } else if (n.nodeType === 1) walk(n); });
      if (m.type === 'characterData' && !CODE.test((m.target.parentNode || {}).nodeName)) { const v = swap(m.target.nodeValue); if (v !== m.target.nodeValue) m.target.nodeValue = v; } })).observe(main, { childList: true, subtree: true, characterData: true });
  }

  if (ROLE === 'district' && BLOCK_MODE) {
    const names = { '[data-origin="gp"]': 'Panchayat & Block\u200b works', '[data-pt="gp"]': 'Panchayat & Block\u200b works',
      '[data-l="gp"]': 'PANCHAYAT & BLOCK\u200b PERSPECTIVE', '[data-r="gp"]': 'PANCHAYAT & BLOCK\u200b ANNUAL PLAN' };
    const relabel = () => Object.entries(names).forEach(([sel, t]) => document.querySelectorAll('button' + sel).forEach(b => { if (b.textContent !== t) b.textContent = t; }));
    window.addEventListener('load', () => setTimeout(relabel, 0)); document.addEventListener('DOMContentLoaded', relabel);
  }

  /* ---------- sign out (server session) ---------- */
  const so = document.getElementById('sign-out');
  if (so) so.addEventListener('click', (e) => {
    e.preventDefault();
    const tok = (document.cookie.match(/(?:^|;\s*)vgpp_csrftoken=([^;]+)/) || [])[1] || '';
    fetch(window.VGPP_API + 'auth/logout', { method: 'POST', credentials: 'same-origin', headers: { 'X-CSRFToken': decodeURIComponent(tok) } })
      .catch(() => null).finally(() => { sessionStorage.removeItem('vgpp.user'); location.href = 'login.html'; });
  });

  /* ---------- approval stage indicator: informational only ---------- */
  window.vgppStage = (n) => document.querySelectorAll('#approval-stages li').forEach((li) => {
    const i = +li.dataset.stage; li.className = i < n ? 'done' : i === n ? 'now' : '';
    li.querySelector('.n').textContent = i < n ? '✓' : i;
    if (i === n) li.setAttribute('aria-current', 'step'); else li.removeAttribute('aria-current');
  });
  if (B.approval) window.vgppStage(1);

  /* ---------- alerts: close after 10 seconds or with X ---------- */
  document.body.insertAdjacentHTML('beforeend', '<div id="vg-alerts" class="vg-alerts" aria-live="polite"></div><div id="vg-tip" class="vg-tip" role="tooltip" hidden></div>');
  window.vgppAlert = (msg, kind = 'err') => {
    const box = document.getElementById('vg-alerts'), el = document.createElement('div');
    el.className = 'vg-alert ' + kind; el.setAttribute('role', kind === 'err' ? 'alert' : 'status');
    el.innerHTML = '<span class="m"></span><button type="button" class="x" aria-label="Close alert">×</button>';
    el.querySelector('.m').textContent = msg;
    const close = () => { clearTimeout(el._t); el.remove(); };
    el.querySelector('.x').onclick = close; el._t = setTimeout(close, 10000);
    box.appendChild(el); return close;
  };
  /* one-time message carried across a page change, e.g. after deleting a resolution */
  const flash = sessionStorage.getItem('vgpp.flash');
  if (flash) { sessionStorage.removeItem('vgpp.flash'); const f = JSON.parse(flash); setTimeout(() => window.vgppAlert(f.msg, f.kind || 'ok'), 50); }

  /* ---------- confirmation dialogue: stays open until the user chooses ---------- */
  window.vgppConfirm = ({ title, message, ok = 'OK', cancel = 'Cancel', danger = false }) => new Promise((resolve) => {
    const d = document.createElement('dialog'); d.className = 'vg-dialog';
    d.innerHTML = `<h2></h2><p></p><div class="act"><button type="button" class="btn outline" data-v="0"></button><button type="button" class="btn ${danger ? 'danger-solid' : ''}" data-v="1"></button></div>`;
    d.querySelector('h2').textContent = title; d.querySelector('p').textContent = message;
    d.querySelector('[data-v="0"]').textContent = cancel; d.querySelector('[data-v="1"]').textContent = ok;
    const done = (v) => { d.close(); d.remove(); resolve(v); };
    d.addEventListener('cancel', (e) => { e.preventDefault(); done(false); });
    d.querySelectorAll('[data-v]').forEach(b => b.onclick = () => done(b.dataset.v === '1'));
    document.body.appendChild(d); d.showModal(); d.querySelector('[data-v="0"]').focus();
  });

  /* ---------- tooltips for [data-tip]: hover and keyboard focus, kept inside the viewport ---------- */
  const tip = document.getElementById('vg-tip');
  const showTip = (t) => {
    tip.textContent = t.dataset.tip; tip.hidden = false;
    const r = t.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight;
    let x = Math.min(Math.max(8, r.left + r.width / 2 - w / 2), innerWidth - w - 8), y = r.bottom + 6;
    if (y + h > innerHeight - 8) y = r.top - h - 6;
    tip.style.left = x + 'px'; tip.style.top = y + 'px';
  };
  const hideTip = () => { tip.hidden = true; };
  ['mouseover', 'focusin'].forEach(ev => document.addEventListener(ev, (e) => { const t = e.target.closest && e.target.closest('[data-tip]'); if (t) showTip(t); }));
  ['mouseout', 'focusout'].forEach(ev => document.addEventListener(ev, (e) => { const t = e.target.closest && e.target.closest('[data-tip]'); if (t) hideTip(); }));
  window.addEventListener('scroll', hideTip, true);

  /* ---------- image slots: show the asset once it exists ---------- */
  document.querySelectorAll('.img-slot[data-img]').forEach((el) => {
    const im = new Image(); im.alt = el.dataset.alt || ''; im.onload = () => { el.appendChild(im); el.classList.add('has-img'); }; im.src = 'assets/img/' + el.dataset.img;
  });
})();

/* ================= shared data helpers ================= */
const VG = (function () {
  const D = window.VGPP_DATA || { catalogue: [] };
  D.assets = []; D.boundary = []; D.place = null;
  /* The Panchayat being planned or reviewed: its boundary (if loaded) and existing assets from the APIs
     (NRIS, eGramSwaraj, added by the Panchayat). Loaded before the page script runs; never sample data. */
  /* The state's own values for the permissible works (range, rate, limit, unit, shape) from the NREGA
     Permissible Works API, when the server has them; otherwise the national list in data.js stays as it is. */
  (function loadStateWorks() {
    let su = null; try { su = JSON.parse(sessionStorage.getItem('vgpp.user') || 'null'); } catch (e) { /* signed out */ }
    if (!su) return;
    const page = location.pathname.split('/').pop();
    if (!/^step|^block-review|^returned|^approval|^data-sources/.test(page)) return;
    const st = String((su.planning_gp && su.planning_gp.code) || su.gp_code || su.block_code || su.district_code || su.state_code || '').slice(0, 2);
    if (!/^\d{2}$/.test(st)) return;
    try {
      const x = new XMLHttpRequest(); x.open('GET', new URL('api/', location.href.replace(/[^/]*$/, '')).pathname + 'data/works/' + st, false); x.send();
      if (x.status !== 200) return;
      const w = JSON.parse(x.responseText).works || {};
      D.catalogue.forEach((c) => { const v = w[c.id]; if (!v) return;
        ['min', 'max', 'rate', 'limit'].forEach((k) => { if (v[k] != null) c[k] = String(v[k]); });
        if (v.unit) c.unit = v.unit; if (v.udesc) c.udesc = v.udesc; if (v.shape) c.shape = v.shape; c.stateValues = st; });
    } catch (e) { /* the national list is used */ }
  })();
  (function loadPlace() {
    let su = null; try { su = JSON.parse(sessionStorage.getItem('vgpp.user') || 'null'); } catch (e) { /* signed out */ }
    if (!su) return;
    const q = new URLSearchParams(location.search), page = location.pathname.split('/').pop();
    const gp = (/block-review|returned/.test(page) && q.get('gp')) || (su.planning_gp && su.planning_gp.code) || su.gp_code;
    if (!gp || !/^step|^block-review|^returned|^approval/.test(page)) return;
    try {
      const x = new XMLHttpRequest(); x.open('GET', new URL('api/', location.href.replace(/[^/]*$/, '')).pathname + 'data/place/' + gp, false); x.send();
      if (x.status !== 200) return;
      const r = JSON.parse(x.responseText), T = { water: 'Water Security', live: 'Livelihood', infra: 'Rural Infrastructure', dis: 'Disaster Preparedness' };
      D.place = r; D.boundary = r.boundary || [];
      D.assets = (r.assets || []).map(a => ({ ...a, theme: T[a.theme] || a.theme }));
    } catch (e) { /* the page still works without them */ }
  })();
  /* first visit to a Panchayat: the APIs are still being read in the background, so the page can open with 0 assets.
     Ask again every 3 s (Step 1 redraws itself); once the data is in, offer a reload instead of reloading under the user. */
  (function waitForFirstLoad() {
    const st = (D.place && D.place.status) || {}, page = location.pathname.split('/').pop();
    if (/^step1/.test(page) || !D.place || !Object.values(st).some(s => s && s.refreshing)) return;
    const url = new URL('api/', location.href.replace(/[^/]*$/, '')).pathname + 'data/place/' + D.place.code, n0 = D.assets.length;
    let tries = 0;
    const tick = () => setTimeout(async () => {
      let r; try { r = await fetch(url, { credentials: 'same-origin' }).then(x => x.ok ? x.json() : Promise.reject()); } catch (e) { return; }
      if (Object.values(r.status || {}).some(s => s && s.refreshing)) { if (++tries < 20) tick(); return; }
      if ((r.assets || []).length === n0 || document.getElementById('place-loaded')) return;
      document.body.insertAdjacentHTML('beforeend', `<div id="place-loaded" class="notice" role="status" style="position:fixed;left:50%;top:12px;transform:translateX(-50%);z-index:1000;background:#fff;box-shadow:0 2px 10px rgba(0,0,0,.2)"><div>The Panchayat's existing assets have just been loaded (${(r.assets || []).length}). <button class="btn sm" onclick="location.reload()">Reload to show them</button></div></div>`);
    }, 3000);
    tick();
  })();
  const themeKey = (t) => /water/i.test(t) ? 'water' : /livelihood/i.test(t) ? 'live' : /infra/i.test(t) ? 'infra' : 'dis';
  const catTheme = { 'Category 1': 'water', 'Category 2': 'infra', 'Category 3': 'live', 'Category 4': 'dis' };
  const themeOfCat = (c) => catTheme[(c || '').slice(0, 10)] || 'water';
  const THEME_NAME = { water: 'Water Security', infra: 'Rural Infrastructure', live: 'Livelihood-related Infrastructure', dis: 'Disaster Preparedness' };
  const COLORS = { water: '#1687cb', infra: '#a42eff', live: '#10a54c', dis: '#f26c21' };  // as in the original wireframe
  const byName = (n) => D.catalogue.find((c) => c.name.toLowerCase() === n.toLowerCase());
  const unitLabel = (u) => ({ 'No.': 'Number', Hectare: 'Hectare', Meters: 'Metre', ' Meters': 'Metre', cum: 'Cubic metre', Kilometers: 'Kilometre', Plants: 'Plants' }[u] || u);

  /* no demo works: every plan starts empty */
  const SEED_UNUSED = [
    { name: 'Construction of Farm Pond for Individual', local: 'Mandavi Para farm pond', qty: 200, lat: 20.25660, lng: 81.29897 },
    { name: 'Construction of Cyclone Shelter for Community', local: 'Koliyari cyclone shelter', qty: 1, lat: 20.24620, lng: 81.31060 },
    { name: 'Construction of Main Canal for Community', local: 'Sureli main canal', qty: 150, line: [[20.2551, 81.2987], [20.2538, 81.3009], [20.2527, 81.3031]] },
    { name: 'Construction of WBM Road for Community', local: 'School Para WBM road', qty: 200, line: [[20.2489, 81.3141], [20.2476, 81.3158]] },
    { name: 'Construction of Masonry Check Dam for Community', local: 'Nala check dam', qty: 1, lat: 20.25190, lng: 81.30330 },
  ];
  /* ---------- who is planning what ----------
     A Panchayat planner edits the Gram Panchayat's plan (level gp).
     A block approver edits the block's own works (level block) inside the Panchayat chosen on Select Panchayat;
     the Panchayat's works are shown read-only. */
  const FY = '2027-28';
  const user = () => { try { return JSON.parse(sessionStorage.getItem('vgpp.user') || 'null'); } catch (e) { return null; } };
  const mode = () => window.VGPP_PLAN_LEVEL || (window.VGPP_BLOCK_MODE ? 'block' : 'gp');
  const levelName = (l = mode()) => ({ gp: 'Gram Panchayat', block: 'Block', district: 'District' }[l]);
  const planningGp = () => { const u = user(); return (u && u.planning_gp && u.planning_gp.code) || (u && u.gp_code) || '3310014060'; };
  const planKey = (level = mode()) => { const u = user();
    return level === 'block' ? { level, unit: planningGp(), fy: FY }  /* one Block plan per Panchayat */ : level === 'district' ? { level, unit: planningGp(), fy: FY }
      : { level: 'gp', unit: level === 'gp' && mode() !== 'gp' ? planningGp() : ((u && u.gp_code) || '3310014060'), fy: FY }; };
  /* the browser copy is kept per plan (level/unit/year), so one Panchayat never sees another's works */
  const reqKey = (level) => 'vgpp.req.' + planId(level);
  const orderKey = (level) => 'vgpp.order.' + planId(level);

  function requirements(level = mode()) {
    let r = JSON.parse(localStorage.getItem(reqKey(level)) || 'null');
    if (!r) {
      r = true ? [] : SEED_UNUSED.map((s, i) => { const c = byName(s.name) || D.catalogue[i]; return { id: 'R' + (101 + i), cid: c.id, name: c.name, cat: c.cat, unit: c.unit, local: s.local, qty: s.qty, lat: s.lat, lng: s.lng, line: s.line, annual: i !== 2 }; });
      localStorage.setItem(reqKey(level), JSON.stringify(r));
    }
    return r;
  }
  function order(level = mode()) {
    const req = requirements(level), ids = new Set(req.map(r => r.id));
    const o = JSON.parse(localStorage.getItem(orderKey(level)) || 'null') || req.filter(r => r.annual).map(r => r.id);
    return o.filter(id => ids.has(id));
  }
  /* Which saved copy this browser's copy is based on ({ plan: 'gp/<code>/<fy>', at: updated_at }), and whether it has
     changes not yet saved on the server (an edit counter). The server copy is the record: a browser copy wins only
     when it holds unsaved edits made on top of the latest saved copy. */
  const baseKey = (level) => 'vgpp.base.' + level, dirtyKey = (level) => 'vgpp.dirty.' + level;
  const planId = (level) => { const k = planKey(level); return `${k.level}/${k.unit}/${k.fy}`; };
  const getBase = (level) => { try { const b = JSON.parse(localStorage.getItem(baseKey(level)) || 'null'); return b && b.plan === planId(level) ? b : null; } catch (e) { return null; } };
  const setBase = (level, at) => localStorage.setItem(baseKey(level), JSON.stringify({ plan: planId(level), at: at || '' }));
  const dirty = (level) => +(localStorage.getItem(dirtyKey(level)) || 0);
  const touch = (level) => localStorage.setItem(dirtyKey(level), String(dirty(level) + 1));
  const saveReq = (r, level = mode()) => { localStorage.setItem(reqKey(level), JSON.stringify(r)); touch(level); schedulePush(level); };
  const saveOrder = (o, level = mode()) => { localStorage.setItem(orderKey(level), JSON.stringify(o)); touch(level); schedulePush(level); };
  const resetDemo = () => { ['vgpp.req', 'vgpp.req.block', 'vgpp.review', 'vgpp.review.d', 'vgpp.order', 'vgpp.order.block', 'vgpp.stage',
    'vgpp.base.gp', 'vgpp.base.block', 'vgpp.dirty.gp', 'vgpp.dirty.block'].forEach(k => localStorage.removeItem(k)); location.reload(); };

  /* ---------- API ---------- */
  const csrf = () => decodeURIComponent((document.cookie.match(/(?:^|;\s*)vgpp_csrftoken=([^;]+)/) || [])[1] || (user() || {}).csrf || '');
  async function api(path, { method = 'GET', json, form } = {}) {
    const headers = { 'X-CSRFToken': csrf() };
    if (json !== undefined) headers['Content-Type'] = 'application/json';
    let r;
    try { r = await fetch(window.VGPP_API + path, { method, credentials: 'same-origin', headers, body: json !== undefined ? JSON.stringify(json) : form }); }
    catch (e) { const err = new Error('network'); err.status = 0; throw err; }
    if (r.status === 401) sessionStorage.removeItem('vgpp.user');
    const ct = r.headers.get('content-type') || '';
    const body = ct.includes('json') ? await r.json().catch(() => ({})) : null;
    if (!r.ok) { const err = new Error((body && (typeof body.detail === 'string' ? body.detail : null)) || `HTTP ${r.status}`); err.status = r.status; throw err; }
    return body;
  }

  /* ---------- plan sync: browser copy for editing, server copy is the record and holds the lock ---------- */
  const pushTimers = {};
  function schedulePush(level) {
    if (!user()) return;
    clearTimeout(pushTimers[level]);
    /* never save before this page has loaded the saved copy, so a sample or old copy cannot replace it */
    pushTimers[level] = setTimeout(() => (level === mode() ? planState() : Promise.resolve()).then(() => pushPlan(level)).catch(() => null), 500);
  }
  async function pushPlan(level = mode()) {
    if (!user()) return null;
    const k = planKey(level), edits = dirty(level), b = getBase(level);
    try {
      const p = await api(`plans/${k.level}/${k.unit}/${k.fy}`, { method: 'PUT', json: { works: requirements(level), annual_order: order(level), base: b ? b.at : '' } });
      setBase(level, p.updated_at);
      if (dirty(level) === edits) localStorage.removeItem(dirtyKey(level));  // no newer edit while saving
      return p;
    } catch (e) {
      if (e.status === 409) { window.vgppAlert(e.message); await pullPlan(level, true).catch(() => null); setTimeout(() => location.reload(), 2500); }
      throw e;
    }
  }
  async function pullPlan(level = mode(), force = false) {
    if (!user()) return null;
    const k = planKey(level);
    const p = await api(`plans/${k.level}/${k.unit}/${k.fy}`);
    if (p.exists) {
      const b = getBase(level);
      /* Keep this browser's copy only when it has unsaved edits made on top of the latest saved copy. */
      const keepLocal = !force && !p.lock.locked && dirty(level) && b && b.at === p.updated_at;
      if (!keepLocal) {
        localStorage.setItem(reqKey(level), JSON.stringify(p.works));
        localStorage.setItem(orderKey(level), JSON.stringify(p.annual_order));
        localStorage.removeItem(dirtyKey(level));
      }
      setBase(level, p.updated_at);
    } else if (!getBase(level)) {
      /* nothing saved yet. A copy left in this browser for another plan (another user or Panchayat) is dropped,
         so the sample works are shown; they become the first saved copy at the first change. */
      if (localStorage.getItem(baseKey(level))) { [reqKey(level), orderKey(level), dirtyKey(level)].forEach(x => localStorage.removeItem(x)); }
      setBase(level, '');
    }
    return p;
  }
  let stateP = null;
  const planState = () => stateP || (stateP = pullPlan().catch(() => null));
  /* Panchayat works seen by a block approver (read only): from the server, else this browser's sample copy. */
  async function panchayatPlan() {
    const k = planKey('gp');
    let p = null;
    try { const x = await api(`plans/gp/${k.unit}/${k.fy}`); if (x.exists) p = x; } catch (e) { /* fall back to sample data */ }
    p = p || { works: [], annual_order: [], resolution: null, lock: { locked: false } };
    p.works = p.works.map(w => ({ ...w, origin: 'Panchayat' }));
    /* District planning: the Block's works in this Panchayat are shown too (read only) */
    if (mode() === 'district') {
      try { const b = await api(`plans/block/${k.unit}/${k.fy}`);
        const bw = (b.works || []).filter(w => w.gp === k.unit).map(w => ({ ...w, origin: 'Block\u200b' }));
        p.works = p.works.concat(bw); p.annual_order = (p.annual_order || []).concat((b.annual_order || []).filter(id => bw.some(w => w.id === id))); p.block_plan = b;
      } catch (e) { /* no Block plan yet */ }
    }
    return p;
  }
  /* Reference plans beside a higher-level planner's own work (read only): the Panchayat's plan, and for the
     District also the Block's works in this Panchayat. Opened from the right-edge tab on every planning step. */
  async function referenceDrawer() {
    if (mode() === 'gp' || document.getElementById('ref-drawer')) return;
    const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const tab = document.createElement('button'); tab.type = 'button'; tab.className = 'ref-tab no-print'; tab.innerHTML = '<span>Reference plans</span>';
    tab.setAttribute('aria-expanded', 'false'); tab.title = 'Show the Panchayat plan' + (mode() === 'district' ? ' and the Block plan' : '') + ' beside your work (view only)';
    const box = document.createElement('aside'); box.id = 'ref-drawer'; box.className = 'ref-drawer'; box.setAttribute('aria-label', 'Reference plans');
    document.body.append(tab, box);
    const tabs = ['Panchayat'].concat(mode() === 'district' ? ['Block\u200b'] : []);
    let on = tabs[0], plan = null;
    const draw = () => {
      if (!plan) { box.innerHTML = '<div class="ref-h"><b>Reference plans</b></div><p class="muted small" style="padding:12px">Loading…</p>'; return; }
      const list = plan.works.filter(w => w.origin === on), ord = plan.annual_order || [];
      const st = on === 'Panchayat' && plan.resolution ? plan.resolution.status : on !== 'Panchayat' && plan.block_plan && plan.block_plan.resolution ? plan.block_plan.resolution.status : 'Planning';
      const res = on === 'Panchayat' ? plan.resolution : plan.block_plan && plan.block_plan.resolution;
      const resLink = res && res.doc ? `<a class="btn outline sm" href="${window.VGPP_API}resolutions/${res.id}/document" target="_blank" rel="noopener">Open signed resolution ${esc(res.res_id)}</a>`
        : `<span class="muted small">${res ? `Resolution ${esc(res.res_id)} is ${esc(res.status)}; the signed copy can be opened once uploaded.` : 'No resolution yet.'}</span>`;
      box.innerHTML = `<div class="ref-h"><b>Reference plans</b><span class="muted small">view only</span><button type="button" class="x" data-ref-close aria-label="Close">×</button></div>
        <div class="seg" style="margin:8px 12px">${tabs.map(t => `<button type="button" data-ref-tab="${t}" class="${t === on ? 'on' : ''}">${t === 'Panchayat' ? 'Panchayat plan' : 'Block\u200b plan'}</button>`).join('')}</div>
        <div class="small muted" style="padding:0 12px 8px">${list.length} works · ${list.filter(w => w.lat != null || w.line || w.area).length} plotted · ${list.filter(w => ord.includes(w.id)).length} in the annual plan · resolution: ${esc(st)}</div>
        <div style="padding:0 12px 10px">${resLink}</div>
        <div class="ref-list">${list.map(w => { const pr = ord.indexOf(w.id) + 1; return `<div class="ref-row"><div><b>${esc(w.local || w.name)}</b><div class="small muted">${esc(w.name)} · ${fmt(w.qty)} ${esc(unitLabel(w.unit).toLowerCase())}</div></div>
          <div class="small" style="text-align:right">${pr ? `<span class="badge ok plain">Annual #${pr}</span>` : '<span class="muted">Perspective</span>'}${w.lat != null || w.line || w.area ? '' : '<div class="muted">not plotted</div>'}</div></div>`; }).join('') || '<p class="muted small" style="padding:12px">No works in this plan yet.</p>'}</div>`;
    };
    tab.onclick = async () => { const open = box.classList.toggle('open'); tab.setAttribute('aria-expanded', String(open)); tab.classList.toggle('open', open);
      if (open && !plan) { draw(); plan = await panchayatPlan(); } draw(); };
    box.addEventListener('click', (e) => { const t = e.target.closest('[data-ref-tab]'); if (t) { on = t.dataset.refTab; draw(); }
      if (e.target.closest('[data-ref-close]')) tab.click(); });
  }
  if (document.readyState !== 'loading') setTimeout(referenceDrawer, 0); else document.addEventListener('DOMContentLoaded', referenceDrawer);
  /* Proximity flags for block works (B4-07, B5-12): within about 100 m of an existing asset or a comparable
     planned work. "match" = same kind of work (possible duplicate), "near" = any nearby source. Never blocks saving. */
  /* shape of a planned work or an asset: { pts: [[lat, lng], ...], kind: 'point' | 'line' | 'area' } */
  function shapeOf(w) {
    if (!w) return null;
    if (w.area && w.area.length >= 3) return { pts: w.area, kind: 'area' };
    if (w.line && w.line.length >= 2) return { pts: w.line, kind: 'line' };
    if (w.coords && w.coords.length >= 2 && (w.shape === 'line' || w.shape === 'area' || w.shape === 'polygon')) return { pts: w.coords, kind: w.shape === 'line' ? 'line' : 'area' };
    if (w.lat != null && w.lng != null) return { pts: [[+w.lat, +w.lng]], kind: 'point' };
    return null;
  }
  /* Edge-to-edge distance in metres between two shapes (GIZ flow 9.4.3): 0 when they touch, cross or one lies inside the other. */
  function gap(a, b) {
    a = a && a.pts ? a : shapeOf(a); b = b && b.pts ? b : shapeOf(b); if (!a || !b) return Infinity;
    const o = a.pts[0], kx = 111320 * Math.cos(o[0] * Math.PI / 180), ky = 110540;
    const xy = (p) => [(p[1] - o[1]) * kx, (p[0] - o[0]) * ky];
    const segs = (s) => { const q = s.pts.map(xy); if (q.length === 1) return [[q[0], q[0]]];
      const out = []; for (let i = 0; i < q.length - 1; i++) out.push([q[i], q[i + 1]]); if (s.kind === 'area') out.push([q[q.length - 1], q[0]]); return out; };
    const pseg = (p, s) => { const [a1, a2] = s, dx = a2[0] - a1[0], dy = a2[1] - a1[1], L2 = dx * dx + dy * dy;
      const t = L2 ? Math.max(0, Math.min(1, ((p[0] - a1[0]) * dx + (p[1] - a1[1]) * dy) / L2)) : 0;
      return Math.hypot(p[0] - a1[0] - t * dx, p[1] - a1[1] - t * dy); };
    const cross = (s, t) => { const c = (p, q, r) => (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]);
      const d1 = c(t[0], t[1], s[0]), d2 = c(t[0], t[1], s[1]), d3 = c(s[0], s[1], t[0]), d4 = c(s[0], s[1], t[1]);
      return ((d1 > 0) !== (d2 > 0)) && ((d3 > 0) !== (d4 > 0)); };
    const within = (p, s) => { if (s.kind !== 'area') return false; const q = s.pts.map(xy); let c = false;
      for (let i = 0, j = q.length - 1; i < q.length; j = i++) if ((q[i][1] > p[1]) !== (q[j][1] > p[1]) && p[0] < (q[j][0] - q[i][0]) * (p[1] - q[i][1]) / (q[j][1] - q[i][1]) + q[i][0]) c = !c; return c; };
    const A = segs(a), B = segs(b);
    if (within(xy(a.pts[0]), b) || within(xy(b.pts[0]), a)) return 0;
    let best = Infinity;
    for (const s of A) for (const t of B) { if (cross(s, t)) return 0;
      best = Math.min(best, pseg(s[0], t), pseg(s[1], t), pseg(t[0], s), pseg(t[1], s)); }
    return best;
  }
  /* Possible duplicate (GIZ 9.4.3): the same permissible work within the buffer (100 m unless DoRD sets one per work)
     of an existing asset or of another planned work, edge to edge. Both planned works get flagged, since each one finds the other. */
  function dupCheck(w, others = [], buf = 100) {
    const me = shapeOf(w); if (!me) return null;
    const name = (w.name || '').toLowerCase(); let best = null, n = 0;
    const look = (q, label) => { const d = gap(me, q); if (d > buf) return; n++; if (!best || d < best.d) best = { d, label }; };
    (D.assets || []).forEach(a => { if (a.work && a.work.toLowerCase() === name) look(a, `an existing ${a.work.toLowerCase()} (${String(a.code || '').split('/').pop()})`); });
    others.forEach(o => { if (o === w || (o.id != null && o.id === w.id) || (o.name || '').toLowerCase() !== name) return; look(o, `planned work "${o.local || o.name}"${o.origin ? ' (' + o.origin + ')' : ''}`); });
    if (!best) return null;
    return { d: best.d, n, msg: `${Math.round(best.d)} m from ${best.label}; the buffer for this work is ${buf} m` + (n > 1 ? `; ${n - 1} more within it` : '') };
  }
  function proximity(w, others = [], radius = 100) {
    const p = shapeOf(w); if (!p) return null;
    const name = (w.name || '').toLowerCase();
    let match = null, near = null; const n = { match: 0, near: 0 };
    const consider = (q, label, same) => { if (!q) return; const d = gap(p, q); if (d > radius) return; n[same ? 'match' : 'near']++;
      if (same && (!match || d < match.d)) match = { d, label }; else if (!same && (!near || d < near.d)) near = { d, label }; };
    D.assets.forEach(a => consider(a, `existing asset ${a.code.split('/').pop()}`, a.work.toLowerCase() === name));
    others.filter(o => o !== w && o.id !== w.id).forEach(o => consider(o, `${o.origin || 'planned'} work "${o.local || o.name}"`, (o.name || '').toLowerCase() === name));
    const more = (k) => n[k] > 1 ? ` (+${n[k] - 1} more within ${radius} m)` : '';
    return match ? { kind: 'match', msg: `● Possible match: ${Math.round(match.d)} m from ${match.label}${more('match')}` } : near ? { kind: 'near', msg: `◌ Nearby source: ${Math.round(near.d)} m from ${near.label}${more('near')}` } : null;
  }
  function lockBanner(lock, extra = '') {
    if (!lock || !lock.locked || document.getElementById('lock-banner')) return;
    const h = document.querySelector('.page-head');
    (h || document.querySelector('main')).insertAdjacentHTML(h ? 'afterend' : 'afterbegin',
      `<div class="notice warn" id="lock-banner" style="margin-bottom:14px"><div><b>Locked for changes.</b> ${lock.message} ${extra}</div></div>`);
  }

  /* area covered by the assets, ignoring the few wrongly geotagged ones far away (the outer 3% on each side) */
  function assetBounds(list) {
    const cut = list.length >= 20 ? Math.ceil(list.length * 0.03) : 0;
    const side = (k) => { const v = list.map(a => +a[k]).sort((x, y) => x - y); return [v[cut], v[v.length - 1 - cut]]; };
    const la = side('lat'), ln = side('lng'); return L.latLngBounds([la[0], ln[0]], [la[1], ln[1]]);
  }
  function dist(a, b) { const R = 6371000, r = Math.PI / 180; const dLa = (b[0] - a[0]) * r, dLo = (b[1] - a[1]) * r;
    const h = Math.sin(dLa / 2) ** 2 + Math.cos(a[0] * r) * Math.cos(b[0] * r) * Math.sin(dLo / 2) ** 2; return 2 * R * Math.asin(Math.sqrt(h)); }
  function inside(pt, poly) { if (!poly || poly.length < 3) return true; /* no boundary loaded: nothing to check against */ let c = false; for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [yi, xi] = poly[i], [yj, xj] = poly[j];
    if ((yi > pt[0]) !== (yj > pt[0]) && pt[1] < ((xj - xi) * (pt[0] - yi)) / (yj - yi) + xi) c = !c; } return c; }

  /* ---------- Leaflet helpers ---------- */
  function map(el, opts = {}) {
    const m = L.map(el, { zoomControl: true, attributionControl: true, scrollWheelZoom: true, zoomSnap: 0.25 });
    const sat = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', { maxZoom: 19, attribution: 'Imagery © Esri' });
    const osm = L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, attribution: '© OpenStreetMap contributors' });
    (opts.base === 'map' ? osm : sat).addTo(m);
    const bnd = L.polygon(D.boundary, { color: opts.boundaryColor || '#d018dc', weight: 3, fill: false, dashArray: opts.dash ? '6 4' : null }).addTo(m);
    if (D.boundary.length >= 3) m.fitBounds(bnd.getBounds(), { padding: [16, 16] });
    else if (D.assets.length) m.fitBounds(assetBounds(D.assets), { padding: [40, 40], maxZoom: 16 });
    else m.setView([22.5, 79], 5);  /* no boundary and no assets yet: India */
    m.vg = { sat, osm, bnd, setBase(k) { if (k === 'map') { m.removeLayer(sat); osm.addTo(m); } else { m.removeLayer(osm); sat.addTo(m); } bnd.bringToFront(); } };
    return m;
  }
  const pin = (lat, lng, col, r = 5) => L.circleMarker([lat, lng], { radius: r, color: '#fff', weight: 1.5, fillColor: col, fillOpacity: 1 });
  const fmt = (n) => Number(n).toLocaleString('en-IN');

  /* A0 map sheet made on the server (PDF): view = assets | plan | annual, or a resolution id */
  const a0Url = (view, resId) => resId ? `${window.VGPP_API}maps-a0/resolution/${resId}` : (() => { const k = planKey();
    return `${window.VGPP_API}maps-a0/plan/${k.level}/${k.unit}/${k.fy}?view=${view}${k.level === 'block' ? '&gp=' + planningGp() : ''}`; })();
  const openA0 = (view, resId) => { if (!user()) { location.href = 'login.html'; return; } window.open(a0Url(view, resId), '_blank', 'noopener'); };
  return { a0Url, openA0, levelName, referenceDrawer, D, FY, themeKey, themeOfCat, THEME_NAME, COLORS, byName, unitLabel, requirements, order, saveReq, saveOrder, resetDemo, dist, inside, map, pin, fmt,
    user, mode, planKey, planningGp, api, pushPlan, pullPlan, planState, panchayatPlan, lockBanner, proximity, dupCheck, gap, shapeOf, assetBounds };
})();

const ICON = {
  search: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>',
  plus: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 5v14M5 12h14"/></svg>',
  edit: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 20h4L19 9l-4-4L4 16v4Z"/></svg>',
  trash: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/></svg>',
  pin: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 21s7-6 7-12a7 7 0 1 0-14 0c0 6 7 12 7 12Z"/><circle cx="12" cy="9" r="2.5"/></svg>',
  print: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M6 9V3h12v6M6 18H4v-7h16v7h-2M8 14h8v7H8z"/></svg>',
  download: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 4v11m-5-5 5 5 5-5M5 20h14"/></svg>',
  map: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="m9 4-6 2v14l6-2 6 2 6-2V4l-6 2-6-2Zm0 0v14m6-12v14"/></svg>',
  check: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"><path d="m5 12 5 5 9-10"/></svg>',
  back: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M10 6 4 12l6 6M4 12h16"/></svg>',
  upload: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20V9m-5 5 5-5 5 5M5 4h14"/></svg>',
  eye: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/></svg>',
  lock: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>',
  doc: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 3H6v18h12V7l-4-4Z"/><path d="M14 3v4h4M9 13h6M9 17h6"/></svg>',
  spark: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6"/></svg>',
};

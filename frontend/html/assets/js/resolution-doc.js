/* Gram Sabha / Block Panchayat resolution renderer.
   The server decides the content and the fixed pagination (pages[].sections). This file only draws it,
   so the on-screen preview and the printed document are the same pages. A4 portrait, 12 mm margins,
   QR code at the top right of every page (approved resolutions only), Res ID, FY and "Page X of Y" on every page. */
const RESDOC = (function () {
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fyD = (fy) => String(fy || '').replace('-', '–');

  /* MoRD Gram Sabha template v4 (doc.v === 4). Older approved snapshots keep the earlier layout below. */
  /* Gram Sabha: Annexure A and B. Block (template "block res temp-2"): A1/B1 = Block works (keys A, B), A2/B2 = Panchayat works. */
  const ANNEX = { A: 'annex_a', B: 'annex_b', A2: 'annex_a2', B2: 'annex_b2' };
  function annexTable4(doc, key, s) {
    const all = doc[ANNEX[key]] || [], rows = all.slice(s.start, s.end), gp = doc.show_gp_column, conv = key === 'A2';
    const T = doc.annex_titles || {};
    const title = esc(T[key] || (key === 'A' ? `Annexure-A: List of Approved Annual Plan Works for FY (${doc.fy})` : 'Annexure-B: List of Approved Perspective Plan Works [VGPP]'));
    const n = 7 + (gp ? 1 : 0) + (conv ? 2 : 0);
    return `<h3 class="rd-h">${title}${s.cont ? ' <span class="cont">(continued)</span>' : ''}</h3>
      <table class="rd-t"><thead><tr><th style="width:9mm">Sl. No.</th><th style="width:${conv ? 24 : 30}mm">Thematic Domain</th><th>Name of Proposed Work</th>${gp ? '<th style="width:20mm">Panchayat</th>' : ''}<th style="width:${conv ? 18 : 22}mm">Unit</th><th style="width:15mm">Category (New/ R&amp;M)</th><th style="width:16mm">Estimated Cost (₹)</th><th style="width:16mm">Priority Ranking (Year-wise Phasing)</th>${conv ? '<th style="width:17mm">Convergence Scheme</th><th style="width:17mm">Implementing Agency</th>' : ''}</tr></thead>
      <tbody>${rows.map((r, i) => `<tr><td>${s.start + i + 1}</td><td>${esc(r.theme)}</td><td>${esc(r.work)}${r.local ? ` <span class="loc">(${esc(r.local)})</span>` : ''}${!gp && r.gp ? ` <span class="loc">· ${esc(r.gp)} GP</span>` : ''}</td>${gp ? `<td>${esc(r.gp)}</td>` : ''}<td>${esc(r.qty)}</td><td>${esc(r.category || '')}</td><td>${esc(r.cost)}</td><td>${r.priority ? esc(r.priority) : ''}</td>${conv ? `<td>${esc(r.scheme || '')}</td><td>${esc(r.agency || '')}</td>` : ''}</tr>`).join('')
        || `<tr><td colspan="${n}" class="none">${all.length ? '' : (key.length > 1 ? 'No Gram Sabha resolution approved yet in this Block.' : 'No works in this annexure.')}</td></tr>`}</tbody></table>`;
  }

  function resolutionPage4(doc) {
    const sig = doc.signatories.map(([a, b]) => `<div class="sig"><div class="line">_____________________</div><div class="who"><b>${esc(a)}</b>${b ? `<span>${esc(b)}</span>` : ''}</div></div>`).join('');
    return `
      <div class="rd-hdr">${doc.header.map(([k, v]) => `<div><b>${esc(k)}:</b> ${esc(v)}</div>`).join('')}</div>
      <div class="rd-title">${esc(doc.title)}</div>
      <div class="rd-sub"><b>${esc(doc.subtitle)}</b></div>
      <div class="rd-sub rd-under">Under</div>
      <div class="rd-sub rd-act">${esc(String(doc.act || '').replace(/^Under\s+/, ''))}</div>
      <h3 class="rd-h">A. Resolution</h3><ol class="rd-paras">${doc.paragraphs.map(p => `<li>${esc(p)}</li>`).join('')}</ol>
      <h3 class="rd-h">B. Summary of VGPP</h3>${doc.summary_head ? `<div class="rd-note" style="margin-top:-2px">(${esc(doc.summary_head)})</div>` : ''}
      <table class="rd-t sum"><thead><tr><th>Thematic Domain</th><th style="width:30mm" class="n">Nos. of works proposed under Perspective VGPP</th><th style="width:22mm">Proposed Expenditure (₹)</th><th style="width:30mm" class="n">Nos. of works proposed under Annual Plan (FY ${esc(doc.fy)})</th><th style="width:22mm">Proposed Expenditure (₹)</th></tr></thead>
      <tbody>${doc.summary.map(r => `<tr class="${r.theme === 'Total' ? 'tot' : ''}"><td>${esc(r.theme)}</td><td class="n">${r.perspective}</td><td>${esc(r.exp_perspective || r.expenditure)}</td><td class="n">${r.annual}</td><td>${esc(r.exp_annual || r.expenditure)}</td></tr>`).join('')}</tbody></table>
      <div class="rd-note">${esc(doc.summary_note || 'Expenditure is left blank until work estimates are confirmed.')}</div>
      <h3 class="rd-h">C. Certification</h3><p>${esc(doc.certification)}</p>
      <div class="rd-sigs v4">${sig}</div>
      <h3 class="rd-h">D. Attendance of Members Present</h3>
      <table class="rd-t att v4"><thead><tr><th style="width:12mm">Sl. No.</th><th>Name</th><th style="width:70mm">Signature / Thumb Impression</th></tr></thead>
      <tbody>${Array.from({ length: doc.attendance_rows }, (_, i) => `<tr><td>${i + 1}</td><td></td><td></td></tr>`).join('')}</tbody></table>`;
  }

  function annexTable(doc, key, s) {
    if (doc.v === 4) return annexTable4(doc, key, s);
    const rows = (key === 'A' ? doc.annex_a : doc.annex_b).slice(s.start, s.end);
    const all = key === 'A' ? doc.annex_a : doc.annex_b;
    const gp = doc.show_gp_column;
    const title = key === 'A' ? 'Annexure A · Annual Action Plan Works' : 'Annexure B · Perspective Plan Works';
    return `<h3 class="rd-h">${title}${s.cont ? ' <span class="cont">(continued)</span>' : ''}</h3>
      <table class="rd-t"><thead><tr><th style="width:7mm">#</th><th style="width:30mm">Thematic domain</th><th>Proposed work · local name</th>${gp ? '<th style="width:22mm">Panchayat</th>' : ''}<th style="width:24mm">Quantity</th><th style="width:22mm">Type</th><th style="width:14mm">Est. cost</th></tr></thead>
      <tbody>${rows.map((r, i) => `<tr><td>${s.start + i + 1}</td><td>${esc(r.theme)}</td><td>${esc(r.work)}${r.local ? ` <span class="loc">(${esc(r.local)})</span>` : ''}</td>${gp ? `<td>${esc(r.gp)}</td>` : ''}<td>${esc(r.qty)}</td><td>${esc(r.type)}</td><td>${esc(r.cost)}</td></tr>`).join('')
        || `<tr><td colspan="${gp ? 7 : 6}" class="none">${all.length ? '' : 'No works in this annexure.'}</td></tr>`}</tbody></table>`;
  }

  function resolutionPage(doc) {
    if (doc.v === 4) return resolutionPage4(doc);
    const sig = doc.signatories.map(([a, b]) => `<div class="sig"><div class="who"><b>${esc(a)}</b>${b ? `<span>${esc(b)}</span>` : ''}</div><div class="line">Signature: ____________________</div></div>`).join('');
    return `
      <div class="rd-gov">GOVERNMENT OF INDIA · MINISTRY OF RURAL DEVELOPMENT</div>
      <div class="rd-title">${esc(doc.title)}</div>
      <div class="rd-sub">${esc(doc.subtitle)}</div>
      <div class="rd-unit">${esc(doc.unit_line)}</div>
      <div class="rd-fy">Financial year ${esc(fyD(doc.fy))} · Resolution ${esc(doc.res_id)}</div>
      ${doc.code ? `<div class="rd-code">Resolution code ${esc(doc.code)}<br>Approved ${esc(doc.approved_at)}</div>` : ''}
      <h3 class="rd-h">A. Resolution</h3>${doc.paragraphs.map(p => `<p>${esc(p)}</p>`).join('')}
      <h3 class="rd-h">B. Summary of VGPP</h3>${doc.summary_head ? `<div class="rd-note" style="margin-top:-2px">(${esc(doc.summary_head)})</div>` : ''}
      <table class="rd-t"><thead><tr><th>Thematic domain</th><th style="width:26mm" class="n">Perspective works</th><th style="width:24mm" class="n">Annual works</th><th style="width:34mm">Proposed expenditure</th></tr></thead>
      <tbody>${doc.summary.map(r => `<tr class="${r.theme === 'Total' ? 'tot' : ''}"><td>${esc(r.theme)}</td><td class="n">${r.perspective}</td><td class="n">${r.annual}</td><td>${esc(r.expenditure)}</td></tr>`).join('')}</tbody></table>
      <div class="rd-note">Expenditure is left blank until work estimates are confirmed.</div>
      <h3 class="rd-h">C. Certification</h3><p>${esc(doc.certification)}</p>
      <div class="rd-sigs">${sig}</div>
      <h3 class="rd-h">D. Attendance of Members Present</h3>
      <div class="rd-note" style="margin-top:0">Names and signatures are entered on the signed paper copy; they are not captured by the portal.</div>
      <table class="rd-t att"><thead><tr><th style="width:10mm">No.</th><th>Name</th><th style="width:70mm">Signature / thumb impression</th></tr></thead>
      <tbody>${Array.from({ length: doc.attendance_rows }, (_, i) => `<tr><td>${i + 1}</td><td></td><td></td></tr>`).join('')}</tbody></table>`;
  }

  /* pages(doc, qr): qr is the list of SVG data URIs, one per page; empty for a draft (no QR before approval). */
  function pages(doc, qr) {
    const n = doc.pages.length;
    return doc.pages.map((pg, i) => `
      <article class="rsheet${qr.length ? '' : ' draft'}" aria-label="Page ${i + 1} of ${n}">
        <header class="rd-top"><div class="rd-id"><b>${esc(doc.res_id)}</b> · FY ${esc(fyD(doc.fy))}<br><span>Page ${i + 1} of ${n}</span>${doc.code && doc.v === 4 ? `<br><span>Approved ${esc(doc.approved_at)}</span>` : ''}</div>
          ${qr[i] ? `<img class="rd-qr" alt="Verification QR code, page ${i + 1} of ${n}" src="${qr[i]}">` : '<div class="rd-noqr">DRAFT<br>not for signature</div>'}</header>
        <div class="rd-body">${pg.sections.map(s => s.kind === 'resolution' ? resolutionPage(doc) : annexTable(doc, s.annex, s)).join('')}</div>
        <footer class="rd-foot">${doc.code && doc.v === 4 ? `<span class="rd-fcode">Resolution code ${esc(doc.code)}</span>` : `<span>Template ${esc(doc.template)}</span><span>${esc(doc.res_id)} · FY ${esc(fyD(doc.fy))}</span>`}<span>Page ${i + 1} of ${n}</span></footer>
      </article>`).join('');
  }
  return { pages, esc, fyD };
})();

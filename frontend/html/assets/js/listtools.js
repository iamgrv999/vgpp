/* Print list and Export list for the planning screens (Steps 1, 2, 4, 5).
   VGList.csv(name, headers, rows)          downloads a CSV that opens in Excel (UTF-8 with BOM)
   VGList.print(title, sections)            opens a printable page; sections = [{ heading, headers, rows, note }]
   VGList.wire(onPrint, onExport)           sets up the page's #print-list-btn and #export-list-btn */
const VGList = (() => {
  /* kept now: a page script may declare its own global open() (Step 2 does), which replaces window.open */
  const winOpen = window.open.bind(window);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const today = () => new Date().toISOString().slice(0, 10);
  const placeName = () => (VG.D.place && VG.D.place.name) || '';
  const fileName = (name) => `${name}_${String(placeName() || 'plan').replace(/[^A-Za-z0-9]+/g, '_')}_${today()}.csv`;

  function csv(name, headers, rows) {
    const cell = (v) => `"${String(v == null ? '' : v).replace(/"/g, '""')}"`;
    const lines = [headers.map(cell).join(',')].concat(rows.map(r => r.map(cell).join(',')));
    const url = URL.createObjectURL(new Blob(['﻿' + lines.join('\r\n')], { type: 'text/csv;charset=utf-8' }));
    const link = Object.assign(document.createElement('a'), { href: url, download: fileName(name) });
    document.body.appendChild(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    if (typeof vgppToast === 'function') vgppToast(`Exported ${rows.length} row${rows.length === 1 ? '' : 's'}`);
  }

  function print(title, sections) {
    const w = winOpen('', '_blank');
    if (!w) { if (typeof vgppToast === 'function') vgppToast('Allow pop-ups to print the list'); return; }
    const u = (VG.user && VG.user()) || {}, fy = VG.FY || '';
    const sub = [placeName(), fy ? `FY ${fy}` : '', `Printed ${new Date().toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })}`, u.username ? `by ${u.username}` : ''].filter(Boolean).join(' · ');
    const body = sections.map(s => `<h2>${esc(s.heading)} <small>(${s.rows.length})</small></h2>
      ${s.rows.length ? `<table><thead><tr>${s.headers.map(h => `<th>${esc(h)}</th>`).join('')}</tr></thead>
      <tbody>${s.rows.map(r => `<tr>${r.map(c => `<td>${esc(c)}</td>`).join('')}</tr>`).join('')}</tbody></table>` : '<p class="none">No rows.</p>'}
      ${s.note ? `<p class="note">${esc(s.note)}</p>` : ''}`).join('');
    w.document.write(`<!doctype html><html lang="en"><head><meta charset="utf-8"><title>${esc(title)}</title><style>
      @page { size: A4 landscape; margin: 12mm; }
      body { font: 11px/1.4 Arial, Helvetica, sans-serif; color: #111; margin: 0; }
      h1 { font-size: 16px; margin: 0 0 2px; } .sub { color: #555; margin: 0 0 12px; }
      h2 { font-size: 13px; margin: 16px 0 6px; } h2 small { color: #666; font-weight: normal; }
      table { width: 100%; border-collapse: collapse; } th, td { border: 1px solid #999; padding: 4px 6px; text-align: left; vertical-align: top; }
      th { background: #eef1f5; } tr { page-break-inside: avoid; } thead { display: table-header-group; }
      .note, .none { color: #555; } .bar { margin-bottom: 10px; } @media print { .bar { display: none; } }
    </style></head><body><div class="bar"><button onclick="window.print()">Print</button></div>
    <h1>${esc(title)}</h1><p class="sub">${esc(sub)}</p>${body}</body></html>`);
    w.document.close(); w.onload = () => { w.focus(); w.print(); };
  }

  /* wire the static #print-list-btn / #export-list-btn buttons of a page (they may have been moved into the location bar) */
  function wire(onPrint, onExport) {
    const p = document.getElementById('print-list-btn'), e = document.getElementById('export-list-btn');
    if (p) { p.innerHTML = ICON.print + ' Print list'; p.onclick = onPrint; }
    if (e) { e.innerHTML = ICON.download + ' Export list'; e.onclick = onExport; }
  }
  return { csv, print, wire, esc };
})();

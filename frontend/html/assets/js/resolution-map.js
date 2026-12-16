/* VGPP – resolution map, shared by the approval Map tab and the A0 map sheet.
   Draws the works of a resolution document (annex_a = Annual Action Plan, annex_b = perspective-only works)
   from their plotted geometry ("geom") stored in the document. Needs Leaflet and shell.js (VG). */
const VGResMap = (function () {
  const THEME_COL = { 'Water Security': '#1687cb', 'Rural Infrastructure': '#a42eff', 'Livelihood-related Infrastructure': '#10a54c', 'Disaster Preparedness': '#f26c21',
    /* domain names of the MoRD v4 template */
    'Water Security through Water Related Works': '#1687cb', 'Core Rural Infrastructure': '#a42eff', 'Livelihood-Related Infrastructure': '#10a54c', 'Works for the Mitigation of Extreme Weather Events': '#f26c21' };
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  /* Works with their plan (annual / perspective) and serial number as printed in the annexures. */
  function works(doc) {
    const a = (doc.annex_a || []).map((r, i) => ({ ...r, plan: 'annual', no: 'A' + (i + 1) }));
    const b = (doc.annex_b || []).map((r, i) => ({ ...r, plan: 'perspective', no: 'B' + (i + 1) }));
    return [...a, ...b];
  }

  function layerFor(r, opts = {}) {
    const g = r.geom; if (!g || !g.coords) return null;
    const col = THEME_COL[r.theme] || '#0b6094', annual = r.plan === 'annual';
    const w = opts.scale || 1;
    let l;
    if (g.type === 'point') l = L.circleMarker(g.coords, { radius: (annual ? 8 : 6) * w, color: '#fff', weight: 2 * w, fillColor: col, fillOpacity: annual ? 1 : .55 });
    else if (g.type === 'line') l = L.polyline(g.coords, { color: col, weight: (annual ? 5 : 3) * w, opacity: annual ? 1 : .6, dashArray: annual ? null : `${6 * w} ${4 * w}` });
    else l = L.polygon(g.coords, { color: col, weight: (annual ? 3 : 2) * w, fillOpacity: annual ? .25 : .1, dashArray: annual ? null : `${6 * w} ${4 * w}` });
    l.bindPopup(`<b>${esc(r.no)} · ${esc(r.local || r.work)}</b><br>${esc(r.work)}<br>${annual ? 'Annual Action Plan' : 'Perspective plan'} · ${esc(r.qty)}`);
    if (opts.labels) l.bindTooltip(r.no, { permanent: true, direction: 'right', className: 'rm-label', offset: [6 * w, 0] });
    return l;
  }

  /* Draw a map into el. show: 'annual' | 'perspective' | 'all'. Returns { map, set(show), counts }. */
  function draw(el, doc, opts = {}) {
    const m = VG.map(el, { boundaryColor: opts.boundaryColor || '#d018dc' });
    const grp = L.featureGroup().addTo(m), all = works(doc);
    const set = (show) => {
      grp.clearLayers();
      all.filter(r => show === 'all' || r.plan === show).forEach(r => { const l = layerFor(r, opts); if (l) grp.addLayer(l); });
      if (opts.fit !== false && grp.getLayers().length) m.fitBounds(grp.getBounds().extend(m.vg.bnd.getBounds()), { padding: [24, 24] });
    };
    set(opts.show || 'all');
    return { map: m, set, works: all, plotted: all.filter(r => r.geom).length };
  }

  function legendHtml(doc) {
    const themes = [...new Set(works(doc).map(r => r.theme))];
    return `<b>Legend</b>${themes.map(t => `<div><span class="dot" style="background:${THEME_COL[t] || '#0b6094'}"></span>${esc(t)}</div>`).join('')}
      <div><span style="display:inline-block;width:16px;border-top:4px solid #57778f;margin-right:6px;vertical-align:middle"></span>Annual Action Plan</div>
      <div><span style="display:inline-block;width:16px;border-top:3px dashed #57778f;margin-right:6px;vertical-align:middle"></span>Perspective plan only</div>
      <div><span style="display:inline-block;width:16px;border-top:3px solid #d018dc;margin-right:6px;vertical-align:middle"></span>Panchayat boundary</div>`;
  }

  return { works, draw, legendHtml, THEME_COL, esc };
})();

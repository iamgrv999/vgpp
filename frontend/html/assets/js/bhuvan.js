/* NRSC Bhuvan and India-WRIS layers for any Panchayat.
   Layer names were read from the GetCapabilities documents of
   bhuvan-vec1 and bhuvan-vec2 (16 Nov 2026) and each one was checked with a
   GetMap request over Sureli GP. Note: on Bhuvan "CH" is Chhattisgarh and
   "CG" is Chandigarh for most thematic layers (watershed is the exception).
   India-WRIS layers (rivers, stream order, water bodies, watersheds) come from
   the India-WRIS ArcGIS WMS, checked the same way on 23 Nov 2026. Its WMS layer
   names are numbers (6 = Stream Order, 13 = Waterbody, 15 = Watershed, 1 = River polygon).
   All tiles, legends and "what is here" answers come from OUR server (/api/maps/...), which keeps a
   saved copy of each tile and fetches from Bhuvan / India-WRIS only when it has none (see
   backend/integrations/maps.py; the layer ids must match its LAYERS list).
   Requires Leaflet and shell.js (VG). */
const BHUVAN = (function () {
  const HOST = { vec1: 'https://bhuvan-vec1.nrsc.gov.in/bhuvan/wms', vec2: 'https://bhuvan-vec2.nrsc.gov.in/bhuvan/wms',
                 wris: 'https://arc.indiawris.gov.in/server/services/SubInfoSysLCC/River_StreamOrder/MapServer/WMSServer' };
  const SOURCE = { vec1: 'NRSC Bhuvan', vec2: 'NRSC Bhuvan', wris: 'India-WRIS' };
  const ATTRIB = { vec1: 'Thematic layers © NRSC / ISRO (Bhuvan)', vec2: 'Thematic layers © NRSC / ISRO (Bhuvan)', wris: 'Rivers and watersheds © India-WRIS' };
  
  /* id, host, WMS layer, title, group, source note, attribute formatter */
  const LAYERS = [
    { id: 'vill',   host: 'vec1',     title: 'Village boundaries',            group: 'Boundaries',      src: 'Bhuvan basemap', fmt: p => `Village: <b>${p.NEW_VILL || p.VILLAGE}</b><br>Tehsil: ${clean(p.TEHSIL)}` },
    { id: 'dist',   host: 'vec2',      title: 'District boundary (1:250K)',           group: 'Boundaries',      src: 'Bhuvan admin' },
    { id: 'taluk',  host: 'vec2',     title: 'Tehsil / taluk boundary (1:250K)',     group: 'Boundaries',      src: 'Bhuvan admin' },
    { id: 'ws',     host: 'vec2',            title: 'Micro-watersheds',                     group: 'Boundaries',      src: 'Watershed atlas', fmt: p => `Watershed code: <b>${p.WATERSHEDC}</b><br>NRIS code: ${p.NRISCODE}` },
    { id: 'lulc10', host: 'vec2',  title: 'Land use / land cover 1:10K (SIS-DP, district)', group: 'Land',     src: 'SIS-DP v2', fmt: p => `Land use: <b>${p.dscr1}</b>${p.dscr2 && p.dscr2 !== p.dscr1 ? ' – ' + p.dscr2 : ''}${p.dscr3 && p.dscr3 !== p.dscr2 ? ' – ' + p.dscr3 : ''}` },
    { id: 'lulc50', host: 'vec2',       title: 'Land use / land cover 1:50K (2015-16)', group: 'Land',            src: 'NRSC LULC', fmt: p => `Land use: <b>${p.DESCR_1}</b> – ${p.DESCR_2}` },
    { id: 'ld',     host: 'vec2',           title: 'Land degradation (2015-16)',           group: 'Land',            src: 'NRSC', fmt: p => `Land degradation: <b>${p.DS_1516_L1}</b>${p.DS_1516_L2 !== p.DS_1516_L1 ? ' – ' + p.DS_1516_L2 : ''}` },
    { id: 'ero',    host: 'vec2',     title: 'Soil erosion (2005-06)',               group: 'Land',            src: 'NRSC' },
    { id: 'wl',     host: 'vec2',    title: 'Wastelands (2015-16)',                 group: 'Land',            src: 'NRSC' },
    { id: 'slope',  host: 'vec1',               title: 'Slope',                                group: 'Terrain & water', src: 'Bhuvan SDV', fmt: p => `Slope: <b>${p.class}</b> (${p.range})` },
    { id: 'drn',    host: 'vec2',         title: 'Drainage (district)',                    group: 'Terrain & water', src: 'IWMP', fmt: p => `Drainage: <b>${p.Category}</b>${p.NAME ? ' – ' + p.NAME : ''}` },
    { id: 'gm',     host: 'vec2', title: 'Geomorphology (2005-06)',             group: 'Terrain & water', src: 'NRSC', fmt: p => `Geomorphology: <b>${p.Des}</b>` },
    { id: 'ln',     host: 'vec2',    title: 'Lineaments (2005-06)',                 group: 'Terrain & water', src: 'NRSC' },
    { id: 'water',  host: 'vec1',  title: 'Rivers and water bodies',              group: 'Rivers & watersheds', src: 'Bhuvan' },
    { id: 'stream', host: 'wris',  title: 'Streams with stream order (Strahler)', group: 'Rivers & watersheds', src: 'India-WRIS', fmt: p => `Stream order: <b>${p['Order number as per Strahler method']}</b>${(p['River Name'] || '').trim() ? '<br>River: ' + clean(p['River Name']) : ''}` },
    { id: 'wbody',  host: 'wris', title: 'Water bodies',                         group: 'Rivers & watersheds', src: 'India-WRIS' },
    { id: 'river',  host: 'wris',  title: 'River area (wide rivers)',             group: 'Rivers & watersheds', src: 'India-WRIS' },
    { id: 'wrisws', host: 'wris', title: 'Watersheds (basin / sub-basin)',       group: 'Rivers & watersheds', src: 'India-WRIS', fmt: p => `Watershed: <b>${clean(p['Watershed full Code'])}</b><br>${clean(p['Sub-Basin Code'])}, ${clean(p['Basin Code'])}` },
    { id: 'hab',    host: 'vec2',     title: 'PMGSY habitations',                    group: 'Infrastructure',  src: 'PMGSY' },
  ];
  const clean = (s) => String(s || '').replace(/[<>]/g, '');
  const SKIP = /shape|objectid|^area|leng|^id$|symid|symcode|correction|^test$|level\d|status|gridcode|webcode|_code$|code$/i;
  const generic = (p) => Object.entries(p).filter(([k, v]) => !SKIP.test(k) && v !== '' && v !== null).slice(0, 4).map(([k, v]) => `${k}: <b>${v}</b>`).join('<br>');
  const byId = Object.fromEntries(LAYERS.map((l) => [l.id, l]));
  /* attribute names differ between states: if the layer's own formatter finds none of its fields, list what is there */
  const shown = (d, p) => { let h = ''; try { h = d.fmt ? d.fmt(p) : ''; } catch (e) { h = ''; } return h && !/undefined|null/.test(h) ? h : generic(p); };

  /* The Panchayat being planned: Bhuvan publishes most layers per state and district, so the server finds the right
     layer for it (see maps.py). Layers that do not exist for this area are marked "not available" and not drawn. */
  const GP = () => (typeof VG === 'undefined' ? '' : (VG.D && VG.D.place && VG.D.place.code) || VG.planKey('gp').unit || '');
  let availP = null;
  const available = () => availP || (availP = VG.api(`maps/available/${GP()}`).then(r => { (r.offline || []).forEach(id => { r.layers[id] = null; }); r.layers._offline = r.offline || []; return r.layers; }).catch((e) => {
    if (e && e.status === 404 && window.vgppAlert) window.vgppAlert('Map layers cannot load: the server is running an older version of the app. Close run_local.py and start it again.');
    return null;
  }));
  const cache = {};
  /* only the squares around the Panchayat are asked for (district and tehsil lines are meant to be seen wide) */
  const around = () => { const D = typeof VG === 'undefined' ? null : VG.D;
    if (!D) return null;
    if (D.boundary && D.boundary.length >= 3) return L.latLngBounds(D.boundary).pad(1.5);
    return D.assets && D.assets.length ? VG.assetBounds(D.assets).pad(1.5) : null; };
  function layer(id, onStatus) {
    const d = byId[id];
    if (cache[id]) return cache[id];
    const t = L.tileLayer(`${window.VGPP_API}maps/tiles/${id}/{z}/{x}/{y}.png?gp=${GP()}`, { minZoom: 5, maxNativeZoom: 15, bounds: (id !== 'dist' && id !== 'taluk' && around()) || undefined, maxZoom: 20, opacity: d.opacity || 0.75, attribution: ATTRIB[d.host], zIndex: 300 });
    let errs = 0;
    t.on('loading', () => onStatus && onStatus(id, 'loading'));
    t.on('load', () => onStatus && onStatus(id, errs ? 'partial' : 'ok'));
    t.on('tileerror', () => { errs++; onStatus && onStatus(id, 'error'); });
    cache[id] = t;
    return t;
  }
  const legendUrl = (id) => `${window.VGPP_API}maps/legend/${id}.png?gp=${GP()}`;

  /* "What is here?" for the visible layers at a clicked point, answered by our server (cached there). */
  async function identify(map, latlng, ids) {
    const z = Math.min(18, Math.max(5, Math.round(map.getZoom())));
    const reqs = ids.map(async (id) => {
      const d = byId[id];
      try {
        const j = await VG.api(`maps/info/${id}?lat=${latlng.lat.toFixed(6)}&lng=${latlng.lng.toFixed(6)}&z=${z}&gp=${GP()}`);
        const p = j.properties;
        return p && Object.keys(p).length ? `<div style="margin-bottom:6px"><div style="color:#657286;font-size:.8rem">${d.title}</div>${shown(d, p)}</div>` : '';
      } catch (e) { return `<div style="margin-bottom:6px;color:#9a5b00;font-size:.8rem">${d.title}: no answer from ${SOURCE[d.host]}</div>`; }
    });
    return (await Promise.all(reqs)).join('');
  }
  return { LAYERS, byId, layer, legendUrl, identify, available, HOST, SOURCE };
})();

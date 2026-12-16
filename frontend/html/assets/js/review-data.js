/* Sample review statuses for Kanker block (deterministic, for the prototype only). */
(function () {
  const S = [
    ['Not started', 'draft'], ['Planning', 'info'], ['Planning', 'info'], ['Submitted by GP', 'pending'],
    ['Forwarded to District', 'ok'], ['Returned to GP', 'ret'], ['Planning', 'info'], ['Not started', 'draft'],
  ];
  const list = (window.KANKER ? KANKER.panchayats : []).map(([code, en, hi], i) => {
    const h = [...code].reduce((a, c) => (a * 31 + c.charCodeAt(0)) % 9973, 7);
    let [status, cls] = S[h % S.length];
    if (code === '3310014060') { status = 'Submitted by GP'; cls = 'pending'; }
    const works = cls === 'draft' ? 0 : 3 + (h % 9);
    const submitted = cls === 'pending' || cls === 'ok' || cls === 'ret' ? `${10 + (h % 18)} Nov 2026` : '—';
    return { code, en, hi, status, cls, works, submitted };
  });
  window.REVIEW = {
    list,
    count: (c) => list.filter((p) => p.cls === c).length,
    review: (lvl) => JSON.parse(localStorage.getItem('vgpp.review' + (lvl === 'district' ? '.d' : '')) || '{}'),
    saveReview: (r, lvl) => localStorage.setItem('vgpp.review' + (lvl === 'district' ? '.d' : ''), JSON.stringify(r)),
  };
})();

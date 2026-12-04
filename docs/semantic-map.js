/* Semantic map, shared by semantic-analysis.html and live.html.
   Embeds the values of a description field, lays them out in 2D (UMAP or PCA), finds topics at two levels
   (fine clusters and the broader topics they merge into), names each topic by its most distinctive words
   (class-based TF-IDF), and draws the map in the manner of datamapplot: small points coloured by topic,
   soft topic boundaries, and labels that change from broad topics to fine topics to single values as you zoom.
   Page API: SM.init({ getRecords, onBrowse, emptyText }), SM.draw(). */
const SM = (() => {
  const P = new URLSearchParams(location.search);
  const LIB_T = P.get('transformers') || 'https://cdn.jsdelivr.net/npm/@huggingface/transformers@3.8.1';
  const LIB_U = P.get('umap') || 'https://cdn.jsdelivr.net/npm/umap-js@1.4.0/lib/umap-js.min.js';
  const MODEL = 'Xenova/all-MiniLM-L6-v2';
  // topic colours, from the site palette: teal, caramel, olive, cafe, sea green, almond, deep teal, tan, brown, espresso, sage, moss
  const PAL = ['#1F6B5B', '#AC7845', '#6C6E36', '#8A4A22', '#44B39A', '#B89580', '#2F5C52', '#D9A86C', '#675647', '#7FA79A', '#9A9C5E', '#5E3A1E'];
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fmt = n => Number(n).toLocaleString('en-US');
  const FIELDS = [
    ['title', 'Title'], ['name', 'Object name'], ['medium', 'Medium'], ['culture', 'Culture'], ['period', 'Period'],
    ['date', 'Object date'], ['cls', 'Classification'], ['tags', 'Subject tags'], ['attr', 'Attribution (prefix + maker)'],
    ['combined', 'Combined description, one point per object']];
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const $ = id => document.getElementById(id);
  let cfg, ext = null, backendUsed = '', fallback = '';
  const cache = new Map();
  let M = null;
  const view = { s: 1, tx: 0, ty: 0 };
  let hover = -1, selected = -1, hits = [], focus = null; // focus: { lvl: 'c' | 'f', j }

  // ---------- small helpers
  function rng(seed) { let a = seed >>> 0; return () => { a |= 0; a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296 } }
  const quant = (a, p) => { const s = Float64Array.from(a).sort(); return s[Math.floor(p * (s.length - 1))] };
  const hex2rgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
  const rgb2hex = c => '#' + c.map(v => Math.round(Math.max(0, Math.min(255, v))).toString(16).padStart(2, '0')).join('');
  const mix = (h, to, f) => { const a = hex2rgb(h), b = hex2rgb(to); return rgb2hex(a.map((v, i) => v + (b[i] - v) * f)) };
  const rgba = (h, a) => { const c = hex2rgb(h); return `rgba(${c[0]},${c[1]},${c[2]},${a})` };
  const tick = () => new Promise(r => setTimeout(r, 0));

  // ---------- embedding back ends
  function hashVec(text) {
    const v = new Float32Array(512), t = ' ' + text.toLowerCase().replace(/\s+/g, ' ').trim() + ' ';
    const add = (s, w) => { let h = 2166136261; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619) } v[(h >>> 0) % 512] += (h & 1 ? 1 : -1) * w };
    for (let n = 3; n <= 5; n++) for (let i = 0; i + n <= t.length; i++) add(t.slice(i, i + n), 1);
    for (const w of t.split(' ').filter(Boolean)) add('w:' + w, 2);
    let s = 0; for (const x of v) s += x * x; s = Math.sqrt(s) || 1; for (let i = 0; i < 512; i++) v[i] /= s; return v;
  }
  async function getModel(note) {
    if (ext) return ext;
    note('Loading the language model (about 23 MB, downloaded once and cached by the browser)…');
    const T = await import(LIB_T);
    T.env.allowLocalModels = false;
    ext = await T.pipeline('feature-extraction', MODEL);
    return ext;
  }
  async function embed(texts, backend, note, prog) {
    const out = new Array(texts.length), todo = [];
    texts.forEach((t, i) => { const c = cache.get(backend + '\u0000' + t); if (c) out[i] = c; else todo.push(i) });
    if (backend === 'hash') { todo.forEach(i => { out[i] = hashVec(texts[i]); cache.set('hash\u0000' + texts[i], out[i]) }); backendUsed = 'character n-grams (512 dimensions, hashed)'; return out }
    let model;
    try { model = await getModel(note) } catch (e) {
      fallback = 'The language model could not be downloaded (' + (e.message || e) + '), so this map groups values by spelling, not meaning. ';
      note(fallback); return embed(texts, 'hash', note, prog);
    }
    backendUsed = MODEL + ' (384 dimensions)';
    const B = 32;
    for (let k = 0; k < todo.length; k += B) {
      const idx = todo.slice(k, k + B), res = await model(idx.map(i => texts[i] || ' '), { pooling: 'mean', normalize: true });
      const list = res.tolist(); idx.forEach((i, j) => { out[i] = Float32Array.from(list[j]); cache.set(backend + '\u0000' + texts[i], out[i]) });
      prog((k + idx.length) / todo.length * .6, `Embedding ${fmt(k + idx.length)} of ${fmt(todo.length)} new texts`);
      await tick();
    }
    return out;
  }

  // ---------- projection
  function pca2(vecs) {
    const n = vecs.length, d = vecs[0].length, mean = new Float64Array(d);
    vecs.forEach(v => { for (let j = 0; j < d; j++) mean[j] += v[j] / n });
    const X = vecs.map(v => { const r = new Float64Array(d); for (let j = 0; j < d; j++) r[j] = v[j] - mean[j]; return r });
    const comps = [];
    for (let c = 0; c < 2; c++) {
      let w = new Float64Array(d).map((_, j) => Math.sin(j * 12.9898 + c * 78.233));
      for (let it = 0; it < 60; it++) {
        const nw = new Float64Array(d);
        for (const x of X) { let p = 0; for (let j = 0; j < d; j++) p += x[j] * w[j]; for (let j = 0; j < d; j++) nw[j] += p * x[j] }
        for (const q of comps) { let p = 0; for (let j = 0; j < d; j++) p += nw[j] * q[j]; for (let j = 0; j < d; j++) nw[j] -= p * q[j] }
        let s = 0; for (let j = 0; j < d; j++) s += nw[j] * nw[j]; s = Math.sqrt(s) || 1; for (let j = 0; j < d; j++) nw[j] /= s; w = nw;
      }
      comps.push(w);
    }
    return X.map(x => comps.map(w => { let p = 0; for (let j = 0; j < d; j++) p += x[j] * w[j]; return p }));
  }
  function loadScript(src) { return new Promise((res, rej) => { if (window.UMAP) return res(); const s = document.createElement('script'); s.src = src; s.onload = res; s.onerror = () => rej(new Error('could not load ' + src)); document.head.appendChild(s) }) }
  async function umap2(vecs, prog) {
    await loadScript(LIB_U);
    const U = window.UMAP.UMAP || window.UMAP;
    // a seeded generator makes the same field give the same map; a small minDist packs topics into clear islands
    const u = new U({ nComponents: 2, nNeighbors: Math.min(15, vecs.length - 1), minDist: 0.05, spread: 1, random: rng(13) });
    const epochs = u.initializeFit(vecs.map(v => Array.from(v)));
    for (let i = 0; i < epochs; i++) { u.step(); if (i % 10 === 0) { prog(.6 + .3 * i / epochs, `Laying out the map: ${i} of ${epochs} steps`); await tick() } }
    return u.getEmbedding();
  }
  function normalise(xy) {
    const xs = xy.map(p => p[0]), ys = xy.map(p => p[1]);
    const x0 = quant(xs, .005), x1 = quant(xs, .995), y0 = quant(ys, .005), y1 = quant(ys, .995);
    const span = Math.max(x1 - x0, y1 - y0) || 1, cx = (x0 + x1) / 2, cy = (y0 + y1) / 2; // one scale for both axes
    return xy.map(([x, y]) => [Math.min(1.08, Math.max(-.08, .5 + (x - cx) / span)), Math.min(1.08, Math.max(-.08, .5 + (y - cy) / span))]);
  }

  // ---------- density grid (landscape, noise and topic boundaries), in map coordinates
  const G = 200, LO = -0.12, HI = 1.12, cell = (HI - LO) / (G - 1);
  function blurGrid(d, r) {
    const b = new Float32Array(G * G), at = i => Math.min(G - 1, Math.max(0, i));
    for (let pass = 0; pass < 3; pass++) { // three box blurs approximate a Gaussian
      for (let y = 0; y < G; y++) { let s = 0; for (let x = -r; x <= r; x++) s += d[y * G + at(x)]; for (let x = 0; x < G; x++) { b[y * G + x] = s / (2 * r + 1); s += d[y * G + at(x + r + 1)] - d[y * G + at(x - r)] } }
      for (let x = 0; x < G; x++) { let s = 0; for (let y = -r; y <= r; y++) s += b[at(y) * G + x]; for (let y = 0; y < G; y++) { d[y * G + x] = s / (2 * r + 1); s += b[at(y + r + 1) * G + x] - b[at(y - r) * G + x] } }
    }
    return d;
  }
  function grid(xy, w, pick) {
    const d = new Float32Array(G * G);
    xy.forEach(([x, y], i) => { if (pick && !pick(i)) return; const gx = Math.round((x - LO) / cell), gy = Math.round((y - LO) / cell); if (gx >= 0 && gy >= 0 && gx < G && gy < G) d[gy * G + gx] += w[i] });
    return d;
  }
  const gridAt = (d, x, y) => { const gx = Math.round((x - LO) / cell), gy = Math.round((y - LO) / cell); return gx >= 0 && gy >= 0 && gx < G && gy < G ? d[gy * G + gx] : 0 };
  function contour(d, L) { // marching squares, as line segments
    const seg = [];
    for (let j = 0; j < G - 1; j++) for (let i = 0; i < G - 1; i++) {
      const a = d[j * G + i], b = d[j * G + i + 1], c = d[(j + 1) * G + i + 1], e = d[(j + 1) * G + i];
      const k = (a > L) | (b > L) << 1 | (c > L) << 2 | (e > L) << 3; if (k === 0 || k === 15) continue;
      const t = (p, q) => (L - p) / (q - p || 1e-9), x0 = LO + i * cell, y0 = LO + j * cell;
      const E = { b: [x0 + t(a, b) * cell, y0], r: [x0 + cell, y0 + t(b, c) * cell], t: [x0 + t(e, c) * cell, y0 + cell], l: [x0, y0 + t(a, e) * cell] };
      const S = { 1: 'lb', 2: 'br', 3: 'lr', 4: 'rt', 5: 'ltbr', 6: 'bt', 7: 'lt', 8: 'tl', 9: 'tb', 10: 'trlb', 11: 'tr', 12: 'rl', 13: 'rb', 14: 'bl' }[k];
      for (let s = 0; s < S.length; s += 2) seg.push(E[S[s]], E[S[s + 1]]);
    }
    return seg;
  }

  // ---------- topics: fine clusters (weighted k-means++ in the layout), merged into broad topics (Ward)
  function kmeans(xy, w, k, idx, rand) {
    const n = idx.length, cs = [];
    cs.push(xy[idx[Math.floor(rand() * n)]].slice());
    const d2 = new Float64Array(n).fill(Infinity);
    while (cs.length < k) {
      const c = cs[cs.length - 1]; let tot = 0;
      for (let a = 0; a < n; a++) { const p = xy[idx[a]], d = (p[0] - c[0]) ** 2 + (p[1] - c[1]) ** 2; if (d < d2[a]) d2[a] = d; tot += d2[a] * w[idx[a]] }
      let r = rand() * tot, a = 0; for (; a < n - 1; a++) { r -= d2[a] * w[idx[a]]; if (r <= 0) break }
      cs.push(xy[idx[a]].slice());
    }
    const lab = new Int32Array(n);
    for (let it = 0; it < 40; it++) {
      let moved = 0;
      for (let a = 0; a < n; a++) { const p = xy[idx[a]]; let b = 0, bd = Infinity; for (let j = 0; j < k; j++) { const d = (p[0] - cs[j][0]) ** 2 + (p[1] - cs[j][1]) ** 2; if (d < bd) { bd = d; b = j } } if (lab[a] !== b) { lab[a] = b; moved++ } }
      const acc = cs.map(() => [0, 0, 0]); for (let a = 0; a < n; a++) { const q = acc[lab[a]], p = xy[idx[a]], ww = w[idx[a]]; q[0] += p[0] * ww; q[1] += p[1] * ww; q[2] += ww }
      acc.forEach((q, j) => { if (q[2]) cs[j] = [q[0] / q[2], q[1] / q[2]] });
      if (!moved && it) break;
    }
    return { lab, cs };
  }
  function ward(cents, wts, k) { // agglomerate fine centroids into k broad topics; returns parent index per fine cluster
    let groups = cents.map((c, i) => ({ c: c.slice(), w: wts[i], m: [i] }));
    while (groups.length > k) {
      let best = Infinity, bi = 0, bj = 1;
      for (let i = 0; i < groups.length; i++) for (let j = i + 1; j < groups.length; j++) {
        const a = groups[i], b = groups[j], cost = a.w * b.w / (a.w + b.w) * ((a.c[0] - b.c[0]) ** 2 + (a.c[1] - b.c[1]) ** 2);
        if (cost < best) { best = cost; bi = i; bj = j }
      }
      const a = groups[bi], b = groups[bj], W = a.w + b.w;
      groups[bi] = { c: [(a.c[0] * a.w + b.c[0] * b.w) / W, (a.c[1] * a.w + b.c[1] * b.w) / W], w: W, m: a.m.concat(b.m) };
      groups.splice(bj, 1);
    }
    const parent = new Int32Array(cents.length); groups.forEach((g, gi) => g.m.forEach(f => parent[f] = gi)); return parent;
  }

  // ---------- topic names: class-based TF-IDF over words and two-word phrases
  const STOP = new Set('a an and are as at be by for from in into is it its of on or the to with without his her their this that these those one two three four five six other some part parts probably possibly perhaps ca about early late mid middle century centuries half quarter third bce b.c a.d ad'.split(' '));
  function terms(text) {
    const w = String(text).toLowerCase().replace(/[“”"()[\]{}?!;:,./\\|]+/g, ' ').split(/\s+/).map(t => t.replace(/^[-']+|[-']+$/g, '')).filter(t => t.length > 2 && /[a-z]/.test(t) && !/^\d/.test(t));
    const out = new Set(); w.forEach((t, i) => { if (!STOP.has(t)) { out.add(t); const u = w[i + 1]; if (u && !STOP.has(u)) out.add(t + ' ' + u) } });
    return out;
  }
  const title = s => s.replace(/(^|[\s-])([a-z])/g, (m, a, b) => a + b.toUpperCase());
  function nameTopics(its, labOf, K, iw) {
    const tf = Array.from({ length: K }, () => new Map()), docf = new Map(), size = new Float64Array(K);
    its.forEach((it, i) => { const c = labOf(i); if (c < 0) return; size[c] += iw[i]; for (const t of it._t) tf[c].set(t, (tf[c].get(t) || 0) + iw[i]) });
    tf.forEach(m => m.forEach((v, t) => docf.set(t, (docf.get(t) || 0) + v)));
    const A = size.reduce((s, v) => s + v, 0) / Math.max(1, K);
    return tf.map((m, c) => {
      const sc = [...m].map(([t, v]) => [t, (v / (size[c] || 1)) * Math.log(1 + A / docf.get(t)) * (t.includes(' ') ? 1.25 : 1)]).sort((a, b) => b[1] - a[1]);
      const pick = [];
      for (const [t] of sc) { if (pick.length >= 3) break; if (pick.some(p => p.includes(t) || t.includes(p))) continue; if ((m.get(t) || 0) < .2 * size[c]) continue; pick.push(t) }
      if (!pick.length && sc.length) pick.push(sc[0][0]);
      return pick;
    });
  }

  // ---------- items for a field
  function items(records, field, limit) {
    if (field === 'combined') {
      const pool = records.filter(r => r.title || r.name), step = Math.max(1, pool.length / limit), pick = [];
      for (let i = 0; i < pool.length && pick.length < limit; i += step) pick.push(pool[Math.floor(i)]);
      return pick.map(r => ({ text: [r.title, r.name, r.medium, r.culture, r.period, (r.tags || []).join(', ')].filter(Boolean).join('. '), label: r.title || r.name, n: 1, ids: [r.id], group: r.name }));
    }
    const m = new Map();
    for (const r of records) {
      const vals = field === 'tags' ? (r.tags || []) : field === 'attr' ? (r.artist ? [((r.prefix || '') + ' ' + r.artist).trim()] : []) : [r[field]];
      for (const raw of vals) { const v = String(raw || '').replace(/\s+/g, ' ').trim(); if (!v) continue; if (!m.has(v)) m.set(v, { text: v, label: v, n: 0, ids: [] }); const it = m.get(v); it.n++; if (it.ids.length < 500) it.ids.push(r.id) }
    }
    return [...m.values()].sort((a, b) => b.n - a.n).slice(0, limit);
  }

  // ---------- build
  async function build() {
    const field = $('smField').value, backend = $('smBackend').value, proj = $('smProj').value, limit = +$('smLimit').value || 3000;
    const note = t => $('smNote').textContent = t;
    const prog = (f, t) => { $('smBar').style.width = (100 * f).toFixed(1) + '%'; note(t) };
    $('smBuild').disabled = true; $('smProg').hidden = false; selected = -1; hits = []; fallback = ''; focus = null;
    try {
      const t0 = performance.now(), recs = await cfg.getRecords();
      if (!recs.length) { note(cfg.emptyText || 'No records yet.'); return }
      const its = items(recs, field, limit);
      if (its.length < 5) { note('This field has fewer than 5 distinct values in the records loaded.'); return }
      prog(0, 'Embedding…');
      const vecs = await embed(its.map(i => i.text), backend, note, prog);
      let xy, projUsed = 'PCA';
      if (proj === 'umap' && its.length > 20) { try { xy = await umap2(vecs, prog); projUsed = 'UMAP' } catch (e) { fallback += 'UMAP could not load, so PCA was used. '; xy = pca2(vecs) } }
      else xy = pca2(vecs);
      prog(.93, 'Finding topics…'); await tick();
      M = model(its, vecs, normalise(xy), field);
      Object.assign(M, { backend: backendUsed, proj: projUsed, secs: ((performance.now() - t0) / 1000).toFixed(1), total: recs.length });
      const fname = FIELDS.find(f => f[0] === field)[1];
      $('smInfo').textContent = fallback + `${fmt(its.length)} ${field === 'combined' ? 'objects' : 'distinct values of ' + fname.toLowerCase()} from ${fmt(recs.length)} records, embedded with ${M.backend}, laid out with ${M.proj}, ${M.coarse.length} topics and ${M.fine.length} subtopics, in ${M.secs} s. Point size follows how often a value is used; grey points sit outside any topic.`;
      tree(); legend(); $('smProg').hidden = true; note(''); fit(false);
    } catch (e) { note('Could not build the map: ' + (e.message || e)); console.error(e) }
    finally { $('smBuild').disabled = false }
  }
  function model(its, vecs, xy, field) {
    const n = its.length, w = its.map(i => Math.log2(1 + i.n)), rand = rng(7);
    its.forEach(it => it._t = terms(it.text));
    // noise: points in thin regions of the density surface
    const dens = blurGrid(grid(xy, its.map(() => 1)), Math.max(2, Math.round(G / 70)));
    let mx = 0; for (const v of dens) mx = Math.max(mx, v);
    const local = xy.map(p => gridAt(dens, p[0], p[1]) / (mx || 1));
    const thr = Math.min(quant(local, .06), .02), core = [];
    for (let i = 0; i < n; i++) if (local[i] > thr || n < 60) core.push(i);
    // fine topics
    const kF = Math.max(4, Math.min(42, Math.round(Math.sqrt(core.length) / 1.5)));
    const { lab: lf, cs } = kmeans(xy, w, Math.min(kF, core.length), core, rand);
    const labF = new Int32Array(n).fill(-1); core.forEach((i, a) => labF[i] = lf[a]);
    // points far from their own topic's centre count as noise too
    const dist = core.map((i, a) => Math.hypot(xy[i][0] - cs[lf[a]][0], xy[i][1] - cs[lf[a]][1]));
    const med = cs.map((_, j) => { const d = dist.filter((_, a) => lf[a] === j); return d.length ? quant(d, .5) : 0 });
    core.forEach((i, a) => { if (dist[a] > Math.max(.05, 3.2 * med[lf[a]])) labF[i] = -1 });
    // broad topics
    const fw = cs.map((_, j) => { let s = 0; for (let i = 0; i < n; i++) if (labF[i] === j) s += w[i]; return s });
    const live = cs.map((_, j) => j).filter(j => fw[j] > 0);
    const kC = Math.max(2, Math.min(10, Math.round(Math.sqrt(live.length) * 1.35)));
    const par = ward(live.map(j => cs[j]), live.map(j => fw[j]), Math.min(kC, live.length));
    const parent = new Int32Array(cs.length).fill(-1); live.forEach((j, a) => parent[j] = par[a]);
    const K = Math.max(...par) + 1, labC = Int32Array.from(labF, f => f < 0 ? -1 : parent[f]);
    // names
    const iw = its.map(i => Math.log2(1 + i.n));
    const fineWords = nameTopics(its, i => labF[i], cs.length, iw), coarseWords = nameTopics(its, i => labC[i], K, iw);
    // order broad topics by size so the biggest gets the first colour
    const csize = new Float64Array(K); for (let i = 0; i < n; i++) if (labC[i] >= 0) csize[labC[i]] += its[i].n;
    const corder = [...Array(K).keys()].sort((a, b) => csize[b] - csize[a]), crank = new Int32Array(K); corder.forEach((c, r) => crank[c] = r);
    const box = mem => { const xs = mem.map(i => xy[i][0]), ys = mem.map(i => xy[i][1]); return [quant(xs, .03), quant(ys, .03), quant(xs, .97), quant(ys, .97)] };
    const anchor = mem => { // the member nearest the weighted centre, so a label sits on its points rather than in a gap
      let sx = 0, sy = 0, sw = 0; mem.forEach(i => { sx += xy[i][0] * w[i]; sy += xy[i][1] * w[i]; sw += w[i] }); const cx = sx / sw, cy = sy / sw;
      let b = mem[0], bd = Infinity; mem.forEach(i => { const d = (xy[i][0] - cx) ** 2 + (xy[i][1] - cy) ** 2; if (d < bd) { bd = d; b = i } }); return [(xy[b][0] + cx) / 2, (xy[b][1] + cy) / 2];
    };
    const coarse = corder.map((c, r) => {
      const mem = []; for (let i = 0; i < n; i++) if (labC[i] === c) mem.push(i);
      const [x, y] = anchor(mem), uses = mem.reduce((s, i) => s + its[i].n, 0);
      return { j: r, words: coarseWords[c], text: title(coarseWords[c].slice(0, 2).join(' · ')), x, y, n: mem.length, uses, box: box(mem), color: PAL[r % PAL.length], fine: [] };
    });
    labC.forEach((c, i) => { if (c >= 0) labC[i] = crank[c] });
    const fine = [];
    const fmap = new Int32Array(cs.length).fill(-1);
    cs.forEach((_, f) => {
      const mem = []; for (let i = 0; i < n; i++) if (labF[i] === f) mem.push(i); if (!mem.length) return;
      const c = crank[parent[f]], uses = mem.reduce((s, i) => s + its[i].n, 0);
      // a subtopic dominated by one value is named after it; otherwise by its distinctive words
      const top = mem.reduce((b, i) => its[i].n > its[b].n ? i : b, mem[0]), lead = its[top].n / uses;
      const txt = field !== 'combined' && (lead > .4 || mem.length < 3) && its[top].label.length <= 34 ? its[top].label : title(fineWords[f].slice(0, 2).join(' · ') || its[top].label.slice(0, 30));
      const [x, y] = anchor(mem);
      fmap[f] = fine.length; fine.push({ j: fine.length, parent: c, text: txt, x, y, n: mem.length, uses, box: box(mem), color: null });
    });
    labF.forEach((f, i) => { labF[i] = f < 0 ? -1 : fmap[f] });
    // subtopic colours: shades of their topic's colour
    coarse.forEach(C => { C.fine = fine.filter(F => F.parent === C.j).sort((a, b) => b.uses - a.uses); C.fine.forEach((F, k) => { const t = C.fine.length > 1 ? k / (C.fine.length - 1) : 0; F.color = t < .5 ? mix(C.color, '#000000', (.5 - t) * .3) : mix(C.color, '#ffffff', (t - .5) * .5) }) });
    // soft boundaries: each topic's own density, outlined where it stands out
    const bounds = coarse.map(C => {
      const d = blurGrid(grid(xy, w, i => labC[i] === C.j), Math.max(2, Math.round(G / 90)));
      let m = 0; for (const v of d) m = Math.max(m, v); for (let i = 0; i < d.length; i++) d[i] /= (m || 1);
      return { d, line: contour(d, .07) };
    });
    // landscape (optional)
    const land = blurGrid(grid(xy, w), Math.max(2, Math.round(G / 60))); let lm = 0; for (const v of land) lm = Math.max(lm, v); for (let i = 0; i < land.length; i++) land[i] = Math.sqrt(land[i] / (lm || 1));
    const order = [...Array(n).keys()].sort((a, b) => (labF[b] < 0) - (labF[a] < 0) || its[a].n - its[b].n); // noise first, big points last
    const bxs = xy.map(p => p[0]), bys = xy.map(p => p[1]);
    return { bb: [quant(bxs, .002), quant(bys, .002), quant(bxs, .998), quant(bys, .998)], field, items: its, vecs, xy, labF, labC, coarse, fine, bounds, land, order, maxN: Math.max(...its.map(i => i.n)) };
  }

  // ---------- side panel: topic tree, legend chips
  function tree() {
    $('smPanel').innerHTML = `<p class="note">Topics, largest first. Click one to zoom to it; hover a point for its value, click it for its nearest neighbours.</p>
      <ul class="smtree">${M.coarse.map(C => `<li><a href="#semantic-map" data-c="${C.j}"><span class="smdot" style="background:${C.color}"></span><b>${esc(C.text)}</b></a> <span class="note">${fmt(C.n)}</span>
        <ul>${C.fine.map(F => `<li><a href="#semantic-map" data-f="${F.j}"><span class="smdot sm" style="background:${F.color}"></span>${esc(F.text)}</a> <span class="note">${fmt(F.n)}</span></li>`).join('')}</ul></li>`).join('')}</ul>`;
  }
  function legend() {
    $('smLegend').innerHTML = M.coarse.map(C => `<button type="button" class="smchip" data-c="${C.j}" aria-pressed="${focus && focus.lvl === 'c' && focus.j === C.j}"><span class="smdot" style="background:${C.color}"></span>${esc(C.text)} <span class="note">${fmt(C.n)}</span></button>`).join('');
  }
  function focusOn(lvl, j) {
    hits = [];
    if (focus && focus.lvl === lvl && focus.j === j) { focus = null; legend(); fit(); return }
    focus = { lvl, j }; legend();
    const bx = (lvl === 'c' ? M.coarse : M.fine)[j].box; animateTo(viewFor(bx[0] - .02, bx[1] - .02, bx[2] + .02, bx[3] + .02));
  }

  // ---------- view
  let cv, ctx, W = 0, H = 0, raf = 0, landImg = null, fillImg = null;
  const ext_ = () => M ? M.bb : [0, 0, 1, 1];
  const unit = () => { const b = ext_(); return Math.max(10, Math.min((W - 72) / Math.max(.05, b[2] - b[0]), (H - 72) / Math.max(.05, b[3] - b[1]))) };
  const ox = () => { const b = ext_(); return W / 2 - (b[0] + b[2]) / 2 * unit() }, oy = () => { const b = ext_(); return H / 2 - (1 - (b[1] + b[3]) / 2) * unit() };
  const sx = x => (ox() + x * unit()) * view.s + view.tx, sy = y => (oy() + (1 - y) * unit()) * view.s + view.ty;
  function animateTo(t, ms = 500) {
    cancelAnimationFrame(raf); if (reduced) { Object.assign(view, t); draw(); return }
    const f = { ...view }, t0 = performance.now();
    const step = now => { const p = Math.min(1, (now - t0) / ms), e = p < .5 ? 4 * p * p * p : 1 - (-2 * p + 2) ** 3 / 2; view.s = f.s + (t.s - f.s) * e; view.tx = f.tx + (t.tx - f.tx) * e; view.ty = f.ty + (t.ty - f.ty) * e; draw(); if (p < 1) raf = requestAnimationFrame(step) };
    raf = requestAnimationFrame(step);
  }
  function viewFor(x0, y0, x1, y1) {
    const s = Math.min(60, Math.max(.6, Math.min(W / ((x1 - x0) * unit() + 80), H / ((y1 - y0) * unit() + 80))));
    const cx = ox() + (x0 + x1) / 2 * unit(), cy = oy() + (1 - (y0 + y1) / 2) * unit();
    return { s, tx: W / 2 - cx * s, ty: H / 2 - cy * s };
  }
  function fit(anim = true) { const t = { s: 1, tx: 0, ty: 0 }; anim ? animateTo(t) : (Object.assign(view, t), draw()) }
  function resize() { if (!cv) return; const r = cv.getBoundingClientRect(), d = devicePixelRatio || 1; if (r.width < 2 || r.height < 2) return; W = r.width; H = r.height; cv.width = Math.round(W * d); cv.height = Math.round(H * d); ctx.setTransform(d, 0, 0, d, 0, 0); draw() }
  const pageDark = () => { const t = document.documentElement.dataset.theme; return t === 'dark' || (t !== 'light' && matchMedia('(prefers-color-scheme: dark)').matches) };
  function theme() {
    if (isFull()) return { dk: true, bg: '#000000', ink: '#ece8e1', mute: '#8d877e', noise: 'rgba(150,146,140,.32)' };
    const dk = pageDark(), st = getComputedStyle($('smStage').querySelector('.smmap'));
    return { dk, bg: st.backgroundColor, ink: getComputedStyle(document.body).color, mute: dk ? '#8d877e' : '#8a8278', noise: dk ? 'rgba(150,146,140,.35)' : 'rgba(120,112,104,.28)' };
  }
  const textCol = (hex, dk) => dk ? mix(hex, '#ffffff', .5) : mix(hex, '#000000', .38);
  function rasters(th) {
    const key = M.coarse.length + ':' + th.dk;
    if (fillImg && fillImg.key === key && fillImg.m === M) return;
    // topic tint: each cell takes the colour of the topic densest there
    const c = document.createElement('canvas'); c.width = G; c.height = G; const o = c.getContext('2d'), img = o.createImageData(G, G);
    const cols = M.coarse.map(C => hex2rgb(C.color));
    for (let j = 0; j < G; j++) for (let i = 0; i < G; i++) {
      let b = -1, bv = .05; M.bounds.forEach((B, k) => { const v = B.d[j * G + i]; if (v > bv) { bv = v; b = k } });
      if (b < 0) continue; const p = ((G - 1 - j) * G + i) * 4, col = cols[b];
      img.data[p] = col[0]; img.data[p + 1] = col[1]; img.data[p + 2] = col[2]; img.data[p + 3] = Math.round(255 * (th.dk ? .16 : .11) * Math.min(1, (bv - .05) / .2));
    }
    o.putImageData(img, 0, 0); fillImg = c; fillImg.key = key; fillImg.m = M;
    const l = document.createElement('canvas'); l.width = G; l.height = G; const lo = l.getContext('2d'), li = lo.createImageData(G, G), lc = th.dk ? [120, 108, 92] : [214, 200, 176];
    for (let j = 0; j < G; j++) for (let i = 0; i < G; i++) { const v = M.land[j * G + i], p = ((G - 1 - j) * G + i) * 4; li.data[p] = lc[0]; li.data[p + 1] = lc[1]; li.data[p + 2] = lc[2]; li.data[p + 3] = Math.round(255 * Math.min(.55, v * .6) * Math.min(1, v / .08)) }
    lo.putImageData(li, 0, 0); landImg = l;
  }
  const rad = i => (1.3 + 4.4 * Math.sqrt(Math.log2(1 + M.items[i].n) / Math.log2(1 + Math.max(2, M.maxN)))) * (M.items.length > 4000 ? .8 : 1) * Math.min(2.6, Math.pow(view.s, .42));
  const inFocus = i => !focus || (focus.lvl === 'c' ? M.labC[i] === focus.j : M.labF[i] === focus.j);
  const pointCol = (i, mode, th) => {
    if (mode === 'one') return th.dk ? '#44B39A' : '#1F6B5B';
    if (mode === 'freq') { const f = Math.log2(1 + M.items[i].n) / Math.log2(1 + Math.max(2, M.maxN)); return `hsl(166 ${35 + 40 * f}% ${th.dk ? 35 + 35 * f : 72 - 45 * f}%)` }
    const f = M.labF[i]; return f < 0 ? null : (mode === 'topic' ? M.coarse[M.labC[i]].color : M.fine[f].color);
  };
  function draw(target) {
    const c = target || ctx; if (!c || W < 2 || H < 2) return;
    const th = theme(); c.fillStyle = th.bg; c.fillRect(0, 0, W, H); if (!M) return;
    rasters(th);
    c.imageSmoothingEnabled = true; c.imageSmoothingQuality = 'high';
    const gx0 = sx(LO), gy0 = sy(HI), gw = sx(HI) - sx(LO), gh = sy(LO) - sy(HI);
    if ($('smLand').checked) { c.globalAlpha = Math.min(1, 1.4 / Math.sqrt(view.s)); c.drawImage(landImg, gx0, gy0, gw, gh); c.globalAlpha = 1 }
    const showB = $('smRegions').checked;
    if (showB) {
      c.drawImage(fillImg, gx0, gy0, gw, gh);
      c.lineWidth = 1.1; c.setLineDash([]);
      M.bounds.forEach((B, k) => { const C = M.coarse[k]; c.strokeStyle = rgba(C.color, th.dk ? .55 : .5) ; c.beginPath(); const s = B.line; for (let q = 0; q < s.length; q += 2) { c.moveTo(sx(s[q][0]), sy(s[q][1])); c.lineTo(sx(s[q + 1][0]), sy(s[q + 1][1])) } c.stroke() });
    }
    // points
    const mode = $('smColor').value, hitSet = new Set(hits.map(h => h[0]));
    for (const i of M.order) {
      const x = sx(M.xy[i][0]), y = sy(M.xy[i][1]); if (x < -20 || y < -20 || x > W + 20 || y > H + 20) continue;
      const dim = (hits.length && !hitSet.has(i)) || !inFocus(i), r = rad(i), col = pointCol(i, mode, th);
      c.globalAlpha = dim ? .12 : (col ? .86 : 1); c.fillStyle = col || th.noise;
      c.beginPath(); c.arc(x, y, col ? r : Math.max(1.2, r * .7), 0, 6.2832); c.fill();
      if (r > 4 && col && !dim) { c.globalAlpha = .9; c.lineWidth = .7; c.strokeStyle = th.bg; c.stroke() }
    }
    c.globalAlpha = 1;
    // labels: broad topics when zoomed out, subtopics in the middle, single values when close
    const taken = [], free = (x, y, w, h, pad = 3) => { if (x < 4 || y < 4 || x + w > W - 4 || y + h > H - 4) return false; for (const b of taken) if (x - pad < b[0] + b[2] && x + w + pad > b[0] && y - pad < b[1] + b[3] && y + h + pad > b[1]) return false; taken.push([x, y, w, h]); return true };
    const halo = (lines, x, y, lh, fill, align) => { c.textAlign = align; c.lineJoin = 'round'; c.lineWidth = Math.max(3, lh * .28); c.strokeStyle = th.bg; lines.forEach((t, k) => c.strokeText(t, x, y + k * lh)); c.fillStyle = fill; lines.forEach((t, k) => c.fillText(t, x, y + k * lh)) };
    const wrap = (t, max) => { if (t.length <= max) return [t]; const w = t.split(' '), out = ['']; w.forEach(x => { if ((out[out.length - 1] + ' ' + x).trim().length > max && out[out.length - 1]) out.push(x); else out[out.length - 1] = (out[out.length - 1] + ' ' + x).trim() }); return out.slice(0, 3) };
    c.textBaseline = 'middle';
    const s = view.s, aC = s < 1.9 ? 1 : Math.max(0, 1 - (s - 1.9) / .5), aF = s < 1.35 ? 0 : Math.min(1, (s - 1.35) / .6), aV = s < 3.4 ? 0 : Math.min(1, (s - 3.4) / .8);
    const sans = 'ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif';
    const keepC = C => !focus || (focus.lvl === 'c' ? C.j === focus.j : M.fine[focus.j].parent === C.j);
    const keepF = F => !focus || (focus.lvl === 'c' ? F.parent === focus.j : F.j === focus.j);
    const place = (L, fs, weight, max, alpha, family) => {
      if (!(L.parent === undefined ? keepC(L) : keepF(L))) return;
      const ax = sx(L.x), ay = sy(L.y); if (ax < 0 || ay < 0 || ax > W || ay > H) return; // no labels pinned to the edge for topics out of view
      c.font = `${weight} ${fs}px ${family || sans}`; const lines = wrap(L.text, max), lh = fs * 1.12, w = Math.max(...lines.map(t => c.measureText(t).width)), h = lh * lines.length;
      const x = Math.min(W - w / 2 - 8, Math.max(w / 2 + 8, sx(L.x))), y = sy(L.y) - h / 2 + lh / 2;
      if (!free(x - w / 2, y - lh / 2, w, h)) return;
      c.globalAlpha = alpha; halo(lines, x, y, lh, textCol(L.color, th.dk), 'center'); c.globalAlpha = 1;
    };
    const titled = isFull() || target; if (titled) taken.push([0, 0, 470, 76]);
    if (isFull() && !target) { const cr = cv.getBoundingClientRect(); ['.smside', '.smzoom', '.smtoggles'].forEach(q => { const el = stage().querySelector(q); if (!el || !el.offsetWidth) return; const r = el.getBoundingClientRect(); taken.push([r.left - cr.left, r.top - cr.top, r.width, r.height]) }) }
    if ($('smLabels').checked) {
      if (aC > .02) { const tot = M.items.length; M.coarse.forEach(C => place(C, Math.round(Math.max(15, Math.min(27, 14 + 15 * Math.sqrt(C.n / tot)))) , 700, 16, aC)) }
      if (aF > .02) { const fsF = Math.round(Math.min(15, 11.5 + (s - 1.35) * 1.2)); [...M.fine].sort((a, b) => b.uses - a.uses).forEach(F => place(F, fsF + (F.n > 30 ? 1 : 0), 600, 20, aF)) }
      if (aV > .02) {
        c.font = `400 12px ${sans}`; let shown = 0;
        for (let q = M.order.length - 1; q >= 0 && shown < 90; q--) {
          const i = M.order[q], x = sx(M.xy[i][0]), y = sy(M.xy[i][1]); if (x < 0 || y < 0 || x > W || y > H || !inFocus(i)) continue;
          const l = M.items[i].label, t = l.length > 40 ? l.slice(0, 39) + '…' : l, w = c.measureText(t).width, r = rad(i);
          if (free(x + r + 3, y - 8, w + 4, 16, 1)) { c.globalAlpha = aV; halo([t], x + r + 4, y, 14, th.dk ? '#d9d3c9' : '#3B3B3B', 'left'); c.globalAlpha = 1; shown++ }
        }
      }
    }
    const ring = (i, w) => { const r = rad(i) + 4; c.lineWidth = w; c.strokeStyle = th.ink; c.beginPath(); c.arc(sx(M.xy[i][0]), sy(M.xy[i][1]), r, 0, 6.2832); c.stroke() };
    hits.slice(0, 20).forEach(([i]) => ring(i, 1.5)); if (selected >= 0) ring(selected, 2); if (hover >= 0) ring(hover, 2);
    if (titled) { // title block, as in datamapplot
      const f = FIELDS.find(x => x[0] === M.field)[1];
      c.textAlign = 'left'; c.textBaseline = 'alphabetic';
      c.font = `400 26px "Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif`; c.fillStyle = th.ink; c.fillText(`Met Greek & Roman Art: ${f.toLowerCase()}`, 24, 42);
      c.font = `400 13px ${sans}`; c.fillStyle = th.mute; c.fillText(`${fmt(M.items.length)} ${M.field === 'combined' ? 'objects' : 'distinct values'} · ${M.coarse.length} topics · ${M.backend.split(' ')[0]} · ${M.proj}`, 24, 64);
    }
  }
  function tip(i, px, py) {
    const t = $('smTip'); if (i < 0 || !M) { t.hidden = true; return }
    const it = M.items[i], F = M.labF[i] >= 0 ? M.fine[M.labF[i]] : null, C = F ? M.coarse[F.parent] : null;
    t.innerHTML = `<b>${esc(it.label.slice(0, 120))}</b><span>${M.field === 'combined' ? '' : 'Used ' + fmt(it.n) + (it.n === 1 ? ' time' : ' times')}</span>${C ? `<span><i style="background:${C.color}"></i>${esc(C.text)} › ${esc(F.text)}</span>` : '<span>outside any topic</span>'}`;
    t.hidden = false; const tw = t.offsetWidth, th = t.offsetHeight;
    t.style.left = Math.max(6, Math.min(W - tw - 6, px + 14)) + 'px'; t.style.top = (py - th - 12 < 6 ? py + 18 : py - th - 12) + 'px';
  }
  function nearestPoint(mx, my) { if (!M) return -1; let b = -1, bd = 196; for (const i of M.order) { const d = (sx(M.xy[i][0]) - mx) ** 2 + (sy(M.xy[i][1]) - my) ** 2; if (d <= bd) { bd = d; b = i } } return b }
  const cos = (a, b) => { let s = 0; for (let i = 0; i < a.length; i++) s += a[i] * b[i]; return s };
  const neighbours = (v, skip, n = 10) => M.vecs.map((u, i) => [i, cos(v, u)]).filter(([i]) => i !== skip).sort((a, b) => b[1] - a[1]).slice(0, n);
  function select(i, fly) {
    selected = i; const it = M.items[i], nb = neighbours(M.vecs[i], i), sp = M.backend.startsWith('character');
    const F = M.labF[i] >= 0 ? M.fine[M.labF[i]] : null, C = F ? M.coarse[F.parent] : null;
    $('smPanel').innerHTML = `<p class="note"><a href="#semantic-map" data-back="1">← All topics</a></p><p class="note">${esc(FIELDS.find(f => f[0] === M.field)[1])} · ${C ? `<span class="smdot" style="background:${C.color}"></span> ${esc(C.text)} › ${esc(F.text)}` : 'outside any topic'}</p><h3>${esc(it.label)}</h3>
      ${M.field === 'combined' ? `<p class="note">${esc(it.text)}</p>` : `<table><tr><td>Times used</td><td class="r">${fmt(it.n)}</td></tr></table>`}
      <div class="filters"><button type="button" id="smBrowse">Show in Browse</button></div>
      <h4 class="smh4">${sp ? 'Nearest in spelling' : 'Nearest in meaning'}</h4>
      <ol class="smnb">${nb.map(([j, s]) => `<li><a href="#semantic-map" data-i="${j}">${esc(M.items[j].label.slice(0, 70))}</a> <span class="note mono">${M.field === 'combined' ? '' : fmt(M.items[j].n) + ' · '}${s.toFixed(2)}</span></li>`).join('')}</ol>`;
    $('smBrowse').onclick = () => { exitFull(); cfg.onBrowse(it.label) };
    if (fly) { const [x, y] = M.xy[i], s = Math.max(view.s, 4); animateTo({ s, tx: W / 2 - (ox() + x * unit()) * s, ty: H / 2 - (oy() + (1 - y) * unit()) * s }) } else draw();
  }
  async function search() {
    const q = $('smQ').value.trim(); if (!q || !M) return;
    const [v] = await embed([q], M.backend.startsWith('character') ? 'hash' : 'minilm', t => $('smNote').textContent = t, () => {});
    hits = neighbours(v, -1, 20); focus = null; legend();
    $('smPanel').innerHTML = `<p class="note"><a href="#semantic-map" data-back="1">← All topics</a></p><p class="note">Closest to "${esc(q)}"</p><ol class="smnb">${hits.map(([j, s]) => `<li><a href="#semantic-map" data-i="${j}">${esc(M.items[j].label.slice(0, 70))}</a> <span class="note mono">${s.toFixed(2)}</span></li>`).join('')}</ol><button type="button" id="smClear">Clear search</button>`;
    $('smClear').onclick = () => { hits = []; tree(); draw() };
    const top = hits.slice(0, 10).map(([i]) => M.xy[i]), xs = top.map(p => p[0]), ys = top.map(p => p[1]);
    animateTo(viewFor(Math.min(...xs) - .03, Math.min(...ys) - .03, Math.max(...xs) + .03, Math.max(...ys) + .03));
  }

  // ---------- full screen, on black (the browser's own, or a page-filling fallback)
  const stage = () => $('smStage');
  const isFull = () => !!stage() && (document.fullscreenElement === stage() || stage().classList.contains('smfull'));
  function enterFull() { const s = stage(); s.classList.add('smdark'); if (s.requestFullscreen) s.requestFullscreen().catch(() => { s.classList.add('smfull'); syncFull() }); else { s.classList.add('smfull'); syncFull() } }
  function exitFull() { if (document.fullscreenElement) document.exitFullscreen().catch(() => {}); stage().classList.remove('smfull'); syncFull() }
  function syncFull() { const f = isFull(); stage().classList.toggle('smdark', f); $('smFull').textContent = f ? 'Exit full screen' : 'Full screen'; $('smFull').setAttribute('aria-pressed', String(f)); document.body.style.overflow = stage().classList.contains('smfull') ? 'hidden' : ''; fillImg = null; setTimeout(resize, 30) }
  function download(name, text, type) { const u = URL.createObjectURL(new Blob([text], { type })); const a = document.createElement('a'); a.href = u; a.download = name; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(u), 2000) }

  function init(c) {
    cfg = c; cv = $('smCanvas'); ctx = cv.getContext('2d');
    $('smField').innerHTML = FIELDS.map(([v, l]) => `<option value="${v}">${esc(l)}</option>`).join(''); $('smField').value = FIELDS.some(f => f[0] === P.get('field')) ? P.get('field') : 'name';
    $('smBuild').onclick = build; $('smSearch').onclick = search; $('smQ').addEventListener('keydown', e => { if (e.key === 'Enter') search() });
    ['smLand', 'smRegions', 'smLabels', 'smColor'].forEach(id => $(id) && $(id).addEventListener('change', () => draw()));
    $('smFit').onclick = () => { focus = null; hits = []; if (M) { legend(); tree() } fit() };
    const zoom = (f, mx = W / 2, my = H / 2, anim = true) => { const ns = Math.min(60, Math.max(.6, view.s * f)), t = { s: ns, tx: mx - (mx - view.tx) * ns / view.s, ty: my - (my - view.ty) * ns / view.s }; anim ? animateTo(t, 240) : (Object.assign(view, t), draw()) };
    $('smIn').onclick = () => zoom(1.6); $('smOut').onclick = () => zoom(1 / 1.6);
    $('smFull').onclick = () => isFull() ? exitFull() : enterFull();
    document.addEventListener('fullscreenchange', syncFull);
    cv.addEventListener('wheel', e => { if (!M) return; e.preventDefault(); const r = cv.getBoundingClientRect(); zoom(Math.exp(-e.deltaY * (e.ctrlKey ? .01 : .0018)), e.clientX - r.left, e.clientY - r.top, false) }, { passive: false });
    let drag = null, pinch = null; const pts = new Map();
    cv.addEventListener('pointerdown', e => { pts.set(e.pointerId, [e.clientX, e.clientY]); cv.setPointerCapture(e.pointerId); if (pts.size === 2) { const [a, b] = [...pts.values()]; pinch = { d: Math.hypot(a[0] - b[0], a[1] - b[1]), s: view.s }; drag = null } else drag = { x: e.clientX, y: e.clientY, tx: view.tx, ty: view.ty, moved: false } });
    cv.addEventListener('pointermove', e => {
      const r = cv.getBoundingClientRect(); if (pts.has(e.pointerId)) pts.set(e.pointerId, [e.clientX, e.clientY]);
      if (pinch && pts.size === 2) { const [a, b] = [...pts.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]); zoom(pinch.s * d / pinch.d / view.s, (a[0] + b[0]) / 2 - r.left, (a[1] + b[1]) / 2 - r.top, false); return }
      if (drag) { const dx = e.clientX - drag.x, dy = e.clientY - drag.y; if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true; if (drag.moved) { view.tx = drag.tx + dx; view.ty = drag.ty + dy; tip(-1); draw() } return }
      const h = nearestPoint(e.clientX - r.left, e.clientY - r.top); if (h !== hover) { hover = h; cv.style.cursor = h >= 0 ? 'pointer' : 'grab'; draw() } tip(h, e.clientX - r.left, e.clientY - r.top);
    });
    const up = e => { const r = cv.getBoundingClientRect(); if (drag && !drag.moved && pts.size === 1) { const h = nearestPoint(e.clientX - r.left, e.clientY - r.top); if (h >= 0) select(h, false) } pts.delete(e.pointerId); if (pts.size < 2) pinch = null; drag = null };
    cv.addEventListener('pointerup', up); cv.addEventListener('pointercancel', up);
    cv.addEventListener('pointerleave', () => { hover = -1; tip(-1); draw() });
    cv.addEventListener('dblclick', e => { const r = cv.getBoundingClientRect(); zoom(2, e.clientX - r.left, e.clientY - r.top) });
    stage().addEventListener('keydown', e => { if (e.target.matches('input,select,textarea')) return; if (e.key === '+' || e.key === '=') zoom(1.6); else if (e.key === '-') zoom(1 / 1.6); else if (e.key === '0') $('smFit').click(); else if (e.key === 'f' || e.key === 'F') $('smFull').click(); else if (e.key === 'Escape' && stage().classList.contains('smfull')) exitFull() });
    cv.addEventListener('pointerdown', () => stage().focus({ preventScroll: true }));
    $('smPanel').addEventListener('click', e => {
      const a = e.target.closest('a[data-i],a[data-c],a[data-f],a[data-back]'); if (!a || !M) return; e.preventDefault();
      if (a.dataset.back) { selected = -1; hits = []; tree(); draw() } else if (a.dataset.i) select(+a.dataset.i, true); else if (a.dataset.c) focusOn('c', +a.dataset.c); else focusOn('f', +a.dataset.f);
    });
    $('smLegend').addEventListener('click', e => { const b = e.target.closest('[data-c]'); if (b && M) focusOn('c', +b.dataset.c) });
    $('smCsv').onclick = () => { if (!M) return; const q = v => '"' + String(v ?? '').replace(/"/g, '""') + '"'; download(`semantic_map_${M.field}.csv`, ['value,count,x,y,topic,subtopic', ...M.items.map((it, i) => { const F = M.labF[i] >= 0 ? M.fine[M.labF[i]] : null; return [q(it.label), it.n, M.xy[i][0].toFixed(4), M.xy[i][1].toFixed(4), q(F ? M.coarse[F.parent].text : ''), q(F ? F.text : '')].join(',') })].join('\n'), 'text/csv') };
    $('smJson').onclick = () => { if (!M) return; download(`semantic_embeddings_${M.field}.json`, JSON.stringify({ field: M.field, model: M.backend, projection: M.proj, topics: M.coarse.map(C => ({ topic: C.text, words: C.words, subtopics: C.fine.map(F => F.text) })), items: M.items.map((it, i) => { const F = M.labF[i] >= 0 ? M.fine[M.labF[i]] : null; return { value: it.label, text: it.text, count: it.n, object_ids: it.ids, x: M.xy[i][0], y: M.xy[i][1], topic: F ? M.coarse[F.parent].text : null, subtopic: F ? F.text : null, embedding: Array.from(M.vecs[i], x => +x.toFixed(5)) } }) }), 'application/json') };
    $('smPng').onclick = () => { // a 2x image with the title block
      if (!M) return; const d = 2, off = document.createElement('canvas'); off.width = W * d; off.height = H * d; const o = off.getContext('2d'); o.setTransform(d, 0, 0, d, 0, 0); draw(o);
      off.toBlob(b => { const u = URL.createObjectURL(b), a = document.createElement('a'); a.href = u; a.download = `semantic_map_${M.field}.png`; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(u), 2000) });
    };
    new ResizeObserver(resize).observe(cv);
    matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => { fillImg = null; draw() });
  }
  return { init, draw: () => resize() };
})();

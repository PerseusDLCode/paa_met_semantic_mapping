/* Published snapshot of Met records (docs/data/dept<N>/), written by .github/workflows/harvest.yml.
   The Met's API refuses requests made by web pages on other sites, so the browser pages load these instead.
   MetSnapshot.info(dept) -> manifest or null; MetSnapshot.load(dept, onBatch(records), onProgress(done, total)) */
const MetSnapshot = (() => {
  const here = document.currentScript ? document.currentScript.src : location.href;
  const url = (d, f) => new URL(`data/dept${d}/${f}`, here).href;
  async function info(dept = 13) {
    try { const r = await fetch(url(dept, 'manifest.json'), { cache: 'no-cache' }); return r.ok ? await r.json() : null } catch (e) { return null }
  }
  async function gunzipText(buf) {
    const b = new Uint8Array(buf);
    if (b[0] !== 0x1f || b[1] !== 0x8b) return new TextDecoder().decode(b); // already decoded by the server
    if (!('DecompressionStream' in window)) throw new Error('this browser cannot unpack gzip files; use a current Chrome, Edge, Firefox or Safari');
    return await new Response(new Blob([b]).stream().pipeThrough(new DecompressionStream('gzip'))).text();
  }
  async function load(dept = 13, onBatch, onProgress = () => {}) {
    const m = await info(dept); if (!m) throw new Error('No published snapshot yet. It appears after the "Harvest Met records" GitHub Action has run.');
    let done = 0; onProgress(0, m.records, m);
    for (const p of m.parts) {
      const r = await fetch(url(dept, p.file)); if (!r.ok) throw new Error(`could not download ${p.file} (HTTP ${r.status})`);
      const recs = (await gunzipText(await r.arrayBuffer())).split('\n').filter(Boolean).map(l => JSON.parse(l));
      await onBatch(recs); done += recs.length; onProgress(done, m.records, m);
      await new Promise(res => setTimeout(res, 0));
    }
    return m;
  }
  return { info, load };
})();

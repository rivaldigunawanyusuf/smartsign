'use strict';
/*
  Server demo SmartSign (mandiri).
  - Menerima vektor audiens (usia kasar dan jumlah perempuan/laki-laki) dari beberapa kamera, menggabungkannya (agregator),
    memutuskan konten untuk dua layar, lalu menyiarkan hasilnya lewat aliran langsung (SSE).
  - Iklan dipilih dari audiens yang terlihat kamera.
  - Tidak memakai data mall, dashboard, atau state server lain.
  node demo-server.js (berdiri sendiri) atau lewat server.js.
*/
const http = require('http');
const fs = require('fs');
const path = require('path');
const D = require('./demo-data.js');

const AGE = D.AGE, CAMPS = D.CAMPS, CAMP = Object.fromEntries(CAMPS.map((c) => [c.id, c]));
const TTL = 9000;      // kamera dianggap hilang bila tidak mengirim vektor selama ini (ms)
const TICK_MS = 3000;
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const f2 = (v) => v.toFixed(2).replace('.', ',');
const AGE_LABEL = { c: 'anak', t: 'remaja', a: 'dewasa', s: 'lansia' };

const S = { nodes: {}, screens: {}, catalog: {}, seq: 0 };
D.SCREENS.forEach((s) => { S.screens[s.id] = { camp: 'general', mode: 'general', why: 'Belum ada kamera aktif.', cands: [] }; });

function merged() {
  const now = Date.now(), ids = Object.keys(S.nodes), fresh = ids.filter((k) => now - S.nodes[k].at <= TTL);
  const counts = { c: 0, t: 0, a: 0, s: 0 }, gen = { f: 0, m: 0 }; let n = 0, conf = 0;
  fresh.forEach((k) => { const v = S.nodes[k].vec; AGE.forEach((a) => { counts[a] += v.age[a]; }); gen.f += v.gen.f; gen.m += v.gen.m; n += v.n; conf += v.conf; });
  return { total: ids.length, fresh: fresh.length, n, counts, gen, conf: fresh.length ? +(conf / fresh.length).toFixed(2) : 0 };
}
/* ringkasan siapa yang terlihat: dasar untuk bonus keluarga dan audiens perempuan */
function describe(m) {
  const gt = m.gen.f + m.gen.m, fshare = gt ? m.gen.f / gt : 0;
  const family = m.counts.c >= 0.5 && (m.counts.a + m.counts.s) >= 0.5;
  let label = 'Campuran';
  if (m.n < 0.5) label = 'Tidak ada audiens';
  else if (family) label = 'Keluarga (dewasa bersama anak)';
  else if (m.counts.c >= 0.5 && (m.counts.a + m.counts.s) < 0.5) label = 'Anak-anak tanpa dewasa';
  else if (m.n >= 1.5 && gt >= 1.5 && fshare >= 0.75) label = 'Rombongan perempuan';
  else if (gt >= 0.75 && fshare <= 0.25) label = m.n >= 1.5 ? 'Kelompok laki-laki' : 'Laki-laki sendiri';
  else if (m.n < 1.5) label = fshare >= 0.5 ? 'Perempuan sendiri' : 'Satu orang';
  return { label, family, fshare: +fshare.toFixed(2), gt };
}
const ageFit = (c, share) => c.ages.reduce((a, k) => a + share[k], 0);
function audScore(c, share, n, aud) {
  const parts = [];
  const a = 0.9 * ageFit(c, share) * (c.ages.length >= 3 ? 0.6 : 1); parts.push(['kelompok usia sesuai target', a]);
  const p = { s: 0.05, r: 0 }[c.prio]; parts.push(['prioritas kampanye', p]);
  const g = c.group && n >= 2.5 ? 0.2 : 0; parts.push(['rombongan 3 orang atau lebih', g]);
  const fam = c.family && aud.family ? 0.45 : 0; parts.push(['ada anak bersama dewasa (keluarga)', fam]);
  const kid = c.ages.includes('c') && share.c >= 0.15 ? 0.3 * Math.min(1, share.c / 0.3) : 0; parts.push(['ada anak di audiens', kid]);
  let fem = 0;
  if (c.gender === 'f' && aud.gt >= 0.75) fem = aud.fshare >= 0.6 ? 0.45 * aud.fshare : aud.fshare <= 0.25 ? -0.3 : 0;
  parts.push(['audiens didominasi perempuan', fem]);
  const top = parts.slice().sort((x, y) => y[1] - x[1])[0][0];
  return { s: a + p + g + fam + kid + fem, top };
}
const compShare = (counts) => { const t = AGE.reduce((a, k) => a + counts[k], 0) || 1; return AGE.filter((k) => counts[k] / t >= 0.05).sort((x, y) => counts[y] - counts[x]).map((k) => Math.round(counts[k] / t * 100) + '% ' + AGE_LABEL[k]).join(', '); };
/* penghalusan waktu (tetapan 2 detik): satu frame yang salah taksir tidak langsung mengganti iklan */
function smooth(m) {
  const now = Date.now();
  if (!S.ema) { S.ema = { t: now, n: m.n, c: Object.assign({}, m.counts), g: Object.assign({}, m.gen) }; return S.ema; }
  const a = 1 - Math.exp(-(now - S.ema.t) / 2000), e = S.ema;
  e.n += a * (m.n - e.n); AGE.forEach((k) => { e.c[k] += a * (m.counts[k] - e.c[k]); }); e.g.f += a * (m.gen.f - e.g.f); e.g.m += a * (m.gen.m - e.g.m); e.t = now;
  return e;
}

function decide() {
  const m = merged(), set = (id, o) => { S.screens[id] = o; };
  S.aud = describe(m);
  const general = (why) => { S.ema = null; S.curCat = null; S.catalog = {}; D.SCREENS.forEach((sc) => set(sc.id, { camp: 'general', mode: 'general', why, cands: [] })); return m; };
  if (!m.total) return general('Belum ada kamera aktif.');
  if (!m.fresh) return general('Semua kamera tidak merespons lebih dari ' + (TTL / 1000) + ' detik, layar menayangkan konten umum.');
  if (m.n === 0) return general('Tidak ada audiens terdeteksi, layar menayangkan konten umum.');
  if (m.conf < 0.5) return general('Deteksi tidak stabil (keyakinan ' + f2(m.conf) + '), layar menayangkan konten umum.');
  const e = smooth(m), sm = { n: e.n, counts: e.c, gen: e.g }, aud = describe(sm); S.aud = aud;
  const tot = AGE.reduce((a, k) => a + e.c[k], 0) || 1, share = AGE.reduce((o, k) => { o[k] = e.c[k] / tot; return o; }, {});
  const sc = {}; S.catalog = {};
  CAMPS.forEach((c) => { sc[c.id] = audScore(c, share, sm.n, aud); S.catalog[c.id] = +sc[c.id].s.toFixed(2); });
  /* 1) pilih JENIS iklan yang paling cocok dengan audiens */
  const byCat = D.CATS.map((cat) => { const ads = CAMPS.filter((c) => c.cat === cat).sort((x, y) => sc[y.id].s - sc[x.id].s); return { cat, ads, s: sc[ads[0].id].s }; });
  let best = byCat.slice().sort((x, y) => y.s - x.s)[0];
  if (S.curCat) { const cur = byCat.find((x) => x.cat === S.curCat); if (cur && cur.s >= best.s - 0.08) best = cur; }
  S.curCat = best.cat;
  /* 2) dalam jenis itu, kedua layar menayangkan brand berbeda: standee versi tegak, layar besar versi lebar */
  let A = best.ads[0], B = best.ads[1];
  const ps = S.screens.standee, pw = S.screens.wide;
  if (ps && pw && ps.mode === 'audience' && pw.mode === 'audience' && ps.cat === best.cat && pw.cat === best.cat && Math.abs(sc[A.id].s - sc[B.id].s) < 0.08) { A = CAMP[ps.camp]; B = CAMP[pw.camp]; }
  const ctx = ' (audiens: ' + aud.label.toLowerCase() + '; ' + compShare(e.c) + ')';
  set('standee', { camp: A.id, mode: 'audience', cat: best.cat, top: sc[A.id].top, cands: [],
    why: 'Jenis ' + best.cat + ' paling cocok' + ctx + '. Standee menayangkan ' + A.name + ' (video tegak), layar besar menayangkan brand lain: ' + B.name + '.' });
  set('wide', { camp: B.id, mode: 'audience', cat: best.cat, top: sc[B.id].top, cands: [],
    why: 'Jenis ' + best.cat + ' paling cocok' + ctx + '. Layar besar menayangkan ' + B.name + ' (video lebar), standee menayangkan brand lain: ' + A.name + '.' });
  return m;
}

function snapshot() {
  const m = merged(), now = Date.now();
  return {
    seq: ++S.seq, ts: now, state: !m.total ? 'none' : m.fresh ? 'edge' : 'lost', n: m.n, counts: m.counts, gen: m.gen, conf: m.conf, aud: S.aud || describe(m), cat: S.curCat || null,
    nodes: Object.keys(S.nodes).map((k) => { const x = S.nodes[k], ageMs = now - x.at; return { node: k, state: ageMs <= TTL ? 'edge' : 'lost', ts: x.ts, ageMs, n: x.vec.n, fps: x.fps, inferMs: x.inferMs, bytes: x.bytes, vec: x.vec }; }),
    catalog: S.catalog, screens: S.screens
  };
}

const clients = new Set();
function broadcast() { decide(); const data = 'event: state\ndata: ' + JSON.stringify(snapshot()) + '\n\n'; clients.forEach((res) => res.write(data)); }
setInterval(broadcast, TICK_MS).unref();
setInterval(() => clients.forEach((res) => res.write(': ping\n\n')), 15000).unref();

function ingest(b) {
  const v = b.vec || {}, a = v.age || {}, age = {}; let sum = 0;
  for (const k of AGE) { const x = Math.round(Number(a[k])); if (!Number.isFinite(x) || x < 0 || x > 40) return 'vektor usia tidak valid'; age[k] = x; sum += x; }
  if (sum > 40) return 'jumlah terlalu besar';
  const g = v.gen || {}, gf = Math.round(Number(g.f) || 0), gm = Math.round(Number(g.m) || 0);
  if (gf < 0 || gm < 0 || gf + gm > 40) return 'vektor gender tidak valid';
  const conf = Number(v.conf); if (!Number.isFinite(conf)) return 'conf tidak valid';
  const node = String(b.node || 'kamera').replace(/[^a-zA-Z0-9_-]/g, '').slice(0, 32) || 'kamera', prev = S.nodes[node];
  if (prev && Date.now() - prev.at < 150) return 'terlalu sering';
  if (!prev && Object.keys(S.nodes).length >= 4) return 'terlalu banyak kamera';
  S.nodes[node] = { vec: { n: sum, age, gen: { f: gf, m: gm }, conf: +clamp(conf, 0, 1).toFixed(2) }, at: Date.now(), ts: Number(b.ts) || Date.now(), fps: +Number(b.fps || 0).toFixed(1), inferMs: Math.round(Number(b.inferMs || 0)), bytes: Buffer.byteLength(JSON.stringify(b)) };
  return null;
}

const FILES = { '/demo': 'demo-inti.html', '/demo-inti.html': 'demo-inti.html', '/demo-data.js': 'demo-data.js' };
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'application/javascript; charset=utf-8' };
function json(res, code, obj) { res.writeHead(code, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' }); res.end(JSON.stringify(obj)); }

/* mengembalikan true bila permintaan ini milik demo */
function handle(req, res, standalone) {
  const url = req.url.split('?')[0];
  const file = FILES[url] || (standalone && url === '/' ? 'demo-inti.html' : null);
  if (req.method === 'GET' && file) {
    const full = path.join(__dirname, file);
    fs.readFile(full, (err, buf) => {
      if (err) { res.writeHead(500); res.end('berkas tidak ditemukan: ' + file); return; }
      res.writeHead(200, { 'Content-Type': TYPES[path.extname(full)] || 'text/plain', 'Cache-Control': 'no-store' }); res.end(buf);
    });
    return true;
  }
  if (req.method === 'GET' && url === '/demo/events') {
    res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-store', Connection: 'keep-alive' });
    res.write('retry: 2000\n\n'); decide(); res.write('event: state\ndata: ' + JSON.stringify(snapshot()) + '\n\n');
    clients.add(res); req.on('close', () => clients.delete(res)); return true;
  }
  if (req.method === 'GET' && url === '/demo/state') { decide(); json(res, 200, snapshot()); return true; }
  if (req.method === 'POST' && url === '/demo/ingest') {
    let buf = ''; req.on('data', (d) => { buf += d; if (buf.length > 4096) req.destroy(); });
    req.on('end', () => {
      let b; try { b = buf ? JSON.parse(buf) : {}; } catch (e) { json(res, 400, { error: 'JSON tidak valid' }); return; }
      const er = ingest(b); if (er) { json(res, 400, { error: er }); return; }
      broadcast(); json(res, 200, { ok: true, t: Date.now() });
    });
    return true;
  }
  return false;
}

module.exports = { handle };

if (require.main === module) {
  const PORT = Number(process.env.PORT) || 8787;
  http.createServer((req, res) => { if (!handle(req, res, true)) { res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' }); res.end('tidak ada'); } })
    .listen(PORT, '127.0.0.1', () => console.log('SmartSign Demo siap di http://127.0.0.1:' + PORT + '  (Ctrl+C untuk berhenti)'));
}

/* Mesin 3D ringan di Canvas 2D: proyeksi perspektif, kotak berbayang, garis, paket bergerak, dan label.
   Tanpa pustaka. Adegan dibangun ulang tiap bingkai dari fungsi murni (waktu, state) supaya mudah dibaca. */
(function () {
  "use strict";

  const SCENES = {};
  let canvas, ctx, raf = 0, paused = false, sceneName = "cover", state = {};
  let yaw = -0.5, pitch = 0.5, dist = 11.2, userZoom = false, dragging = false, lastX = 0, lastY = 0, userYaw = 0, userPitch = 0;
  let t0 = performance.now(), tFrozen = 0;
  // sudut kamera per adegan: grafik batang dilihat lebih frontal, adegan ruang dari sudut tiga perempat
  const CAMS = {
    cover: [-0.5, 0.5, 11.2], problem: [-0.5, 0.5, 10.8], market: [-0.12, 0.3, 9.6], existing: [-0.5, 0.5, 10.8],
    arch: [-0.45, 0.55, 10.2], edge: [-0.6, 0.4, 8.8], decide: [-0.42, 0.46, 10.2], privacy: [-0.5, 0.55, 8.6],
    energy: [-0.5, 0.5, 10.8], results: [-0.1, 0.32, 10.6], demo: [-0.5, 0.5, 11.2], roadmap: [-0.3, 0.38, 10.4], closing: [-0.4, 0.55, 9.6],
  };
  let cam = CAMS.cover.slice();
  let C = {};          // warna tema dari CSS
  let W = 0, H = 0, ratio = 1;
  let items = [];      // poligon, garis, titik untuk bingkai ini
  let labels = [];

  function readColors() {
    const cs = getComputedStyle(document.documentElement);
    const v = (n) => cs.getPropertyValue(n).trim();
    C = { accent: v("--accent"), green: v("--green"), amber: v("--amber"), rose: v("--rose"), violet: v("--violet"), text: v("--text"),
      muted: v("--muted"), line: v("--line"), panel: v("--panel"), panel2: v("--panel-2"), deck: v("--deck"), bad: v("--bad"),
      light: document.documentElement.dataset.scheme !== "dark" };
    // tema terang: aksen teks berwarna gelap (oker, hijau tua) terlalu berat sebagai isi objek 3D, jadi isinya memakai nada tengah
    if (C.light) Object.assign(C, { accent: "#c4563d", green: "#8a9f69", amber: "#c29148", rose: "#b57389", violet: "#7590b0" });
    C.body = C.light ? "#a19d95" : "#6c6963";
    C.dark = C.light ? "#2a2927" : "#0e0e0d";
    C.metal = C.light ? "#bdb9b0" : "#4a4844";
  }

  function hexToRgb(h) {
    h = h.replace("#", "");
    if (h.length === 3) h = h.split("").map((x) => x + x).join("");
    const n = parseInt(h, 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  }
  function shade(hex, k, a) {
    const [r, g, b] = hexToRgb(hex);
    const f = (x) => Math.max(0, Math.min(255, Math.round(x * k)));
    return `rgba(${f(r)},${f(g)},${f(b)},${a == null ? 1 : a})`;
  }

  // ---- proyeksi ----
  // Kamera mengorbit dan melihat ke BAWAH dari atas (pitch = sudut elevasi), seperti foto produk dari sudut tiga perempat.
  function view(p) {
    const cy = Math.cos(yaw + userYaw), sy = Math.sin(yaw + userYaw);
    const pt = Math.max(0.12, Math.min(1.15, pitch + userPitch));
    const cp = Math.cos(pt), sp = Math.sin(pt);
    const x = p[0], y = p[1] - 1.1, z = p[2];
    const x1 = x * cy - z * sy, z1 = x * sy + z * cy;
    return [x1, y * cp + z1 * sp, z1 * cp - y * sp];
  }
  function project(p) {
    const v = view(p);
    const zc = v[2] + dist, f = Math.min(W * 0.95, H * 1.15);
    return [W / 2 + (f * v[0]) / zc, H * 0.54 - (f * v[1]) / zc, zc];
  }
  // sisi yang membelakangi kamera tidak digambar: bentuk lebih bersih dan urutan gambar tidak keliru
  function facing(n, c) {
    const a = view([n[0], n[1] + 1.1, n[2]]), o = view([0, 1.1, 0]), cc = view(c);
    const nv = [a[0] - o[0], a[1] - o[1], a[2] - o[2]];
    return nv[0] * cc[0] + nv[1] * cc[1] + nv[2] * (cc[2] + dist) < 0;
  }

  // ---- primitif (dipakai adegan) ----
  const LIGHT = norm([0.45, 0.85, -0.35]);
  function norm(v) { const l = Math.hypot(v[0], v[1], v[2]) || 1; return [v[0] / l, v[1] / l, v[2] / l]; }

  function box(x, y, z, w, h, d, color, o) {
    o = o || {};
    const X0 = x - w / 2, X1 = x + w / 2, Y0 = y, Y1 = y + h, Z0 = z - d / 2, Z1 = z + d / 2;
    const faces = [
      [[X0, Y1, Z0], [X1, Y1, Z0], [X1, Y1, Z1], [X0, Y1, Z1], [0, 1, 0]],
      [[X0, Y0, Z0], [X1, Y0, Z0], [X1, Y1, Z0], [X0, Y1, Z0], [0, 0, -1]],
      [[X0, Y0, Z1], [X1, Y0, Z1], [X1, Y1, Z1], [X0, Y1, Z1], [0, 0, 1]],
      [[X0, Y0, Z0], [X0, Y0, Z1], [X0, Y1, Z1], [X0, Y1, Z0], [-1, 0, 0]],
      [[X1, Y0, Z0], [X1, Y0, Z1], [X1, Y1, Z1], [X1, Y1, Z0], [1, 0, 0]],
      [[X0, Y0, Z0], [X1, Y0, Z0], [X1, Y0, Z1], [X0, Y0, Z1], [0, -1, 0]],
    ];
    if (y <= 0.02 && !o.noShadow) shadow(x, z, w, d);
    for (const f of faces) {
      const n = f[4];
      if (!facing(n, [(f[0][0] + f[2][0]) / 2, (f[0][1] + f[2][1]) / 2, (f[0][2] + f[2][2]) / 2])) continue;
      const lit = o.emissive ? 1 : 0.5 + 0.55 * Math.max(0, n[0] * LIGHT[0] + n[1] * LIGHT[1] + n[2] * LIGHT[2]);
      let fill = o.front && n[2] === (o.frontZ || 1) ? o.front : color;
      const pts = f.slice(0, 4).map(project);
      const depth = pts.reduce((s, p) => s + p[2], 0) / 4;
      items.push({ k: "poly", pts, depth, fill: shade(fill, fill === o.front ? 1 : lit, o.alpha), edge: shade(fill, 0.62, 0.55), stroke: o.stroke ? shade(o.stroke, 1, 0.9) : null });
    }
    if (o.label) label([x, y + h + (o.labelUp || 0.25), z], o.label, o.labelColor || C.accent, o.labelStyle);
  }

  // bayangan kontak lembut di lantai, sedikit bergeser menjauhi arah cahaya
  function shadow(x, z, w, d) {
    const g = 0.12, ox = 0.12, oz = 0.16;
    for (let k = 0; k < 2; k++) {
      const e = g * (k + 1);
      const pts = [[x - w / 2 - e + ox, 0, z - d / 2 - e + oz], [x + w / 2 + e + ox, 0, z - d / 2 - e + oz], [x + w / 2 + e + ox, 0, z + d / 2 + e + oz], [x - w / 2 - e + ox, 0, z + d / 2 + e + oz]].map(project);
      items.push({ k: "poly", pts, depth: 1e5 - k, fill: C.light ? "rgba(40,30,20,0.07)" : "rgba(0,0,0,0.22)", flat: true });
    }
  }

  function line(a, b, color, o) {
    o = o || {};
    const pa = project(a), pb = project(b);
    items.push({ k: "line", a: pa, b: pb, depth: (pa[2] + pb[2]) / 2 + (o.bias || 0), color, width: o.width || 1.6, dash: o.dash, alpha: o.alpha == null ? 0.85 : o.alpha });
  }

  function dot(p, color, r, o) {
    o = o || {};
    const pp = project(p);
    items.push({ k: "dot", p: pp, depth: pp[2] - 0.01, color, r: (r || 5) * (dist / pp[2]), ring: o.ring || o.glow });
  }

  function label(p, text, color, style) {
    const pp = project(p);
    labels.push({ p: pp, text, color: color || C.accent, style: style || "pill" });
  }

  function along(path, u) {
    const seg = [];
    let total = 0;
    for (let i = 1; i < path.length; i++) {
      const l = Math.hypot(path[i][0] - path[i - 1][0], path[i][1] - path[i - 1][1], path[i][2] - path[i - 1][2]);
      seg.push(l);
      total += l;
    }
    let d = u * total;
    for (let i = 0; i < seg.length; i++) {
      if (d <= seg[i]) {
        const k = d / seg[i], a = path[i], b = path[i + 1];
        return [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k];
      }
      d -= seg[i];
    }
    return path[path.length - 1];
  }

  function wire(path, color, o) {
    for (let i = 1; i < path.length; i++) line(path[i - 1], path[i], color, Object.assign({ dash: [5, 6], alpha: 0.6, bias: 0.5 }, o));
  }

  function packets(path, t, color, n, speed, tag) {
    for (let i = 0; i < n; i++) {
      const u = (t * (speed || 0.25) + i / n) % 1;
      const p = along(path, u);
      dot(p, color, 5, { ring: true });
      if (tag && i === 0 && u > 0.45 && u < 0.75) label([p[0], p[1] + 0.35, p[2]], tag, color, "tiny");
    }
  }

  // lantai: pelat terang dengan garis grid halus; digambar paling awal
  function floor(size, step, z0, z1) {
    const zA = z0 == null ? -size : z0, zB = z1 == null ? size : z1;
    const pts = [[-size, 0, zA], [size, 0, zA], [size, 0, zB], [-size, 0, zB]].map(project);
    items.push({ k: "poly", pts, depth: 2e5, fill: C.light ? "#fbfaf7" : "#1d1d1b", edge: C.line, flat: true, edgeW: 1 });
    const a = C.light ? 0.5 : 0.35;
    for (let x = -size + step; x < size - 1e-6; x += step) items.push(gl([x, 0, zA], [x, 0, zB], a));
    for (let z = zA + step; z < zB - 1e-6; z += step) items.push(gl([-size, 0, z], [size, 0, z], a));
  }
  function gl(a, b, alpha) {
    const pa = project(a), pb = project(b);
    return { k: "line", a: pa, b: pb, depth: 1.5e5, color: C.line, width: 1, alpha };
  }

  function person(x, z, kind, color) {
    const h = kind === "c" ? 0.85 : 1.55, w = kind === "c" ? 0.32 : 0.42;
    box(x, 0, z, w, h * 0.8, 0.28, color || C.body);
    box(x, h * 0.8 + 0.02, z, w * 0.62, h * 0.2, 0.26, C.light ? "#d9b99b" : "#c79f80");
  }

  function camera(x, y, z, o) {
    o = o || {};
    line([x, 0, z], [x, y, z], C.metal, { width: 3, alpha: 0.9 });
    box(x, y, z, 0.8, 0.42, 0.42, C.light ? "#e9e6df" : "#d6d3cc", { label: o.label || "CCTV", labelColor: o.labelColor });
    box(x + 0.48, y + 0.1, z, 0.18, 0.22, 0.24, C.dark);
    dot([x + 0.58, y + 0.21, z], C.rose, 3);
  }

  function screen(x, z, kind, fill, o) {
    o = o || {};
    if (kind === "portrait") {
      box(x, 0, z, 0.95, 2.1, 0.16, C.dark, { front: fill, frontZ: o.face || 1, emissive: false, label: o.label, labelColor: o.labelColor, labelUp: 0.3 });
    } else {
      line([x - 1, 0, z], [x - 1, 1.3, z], C.metal, { width: 3 });
      line([x + 1, 0, z], [x + 1, 1.3, z], C.metal, { width: 3 });
      box(x, 1.3, z, 2.8, 1.6, 0.14, C.dark, { front: fill, frontZ: o.face || 1, label: o.label, labelColor: o.labelColor, labelUp: 0.3 });
    }
  }

  function node(x, z, w, h, color, text, o) {
    box(x, 0, z, w, h, w * 0.9, color, Object.assign({ label: text, labelColor: color }, o || {}));
  }

  const CAT = () => ({ Anak: C.amber, Perhiasan: C.rose, Pasangan: C.violet, Olahraga: C.green, Umum: C.accent });

  // ---- adegan ----
  SCENES.cover = (t) => {
    floor(6, 1, -3, 4);
    camera(-4.6, 3, -2.4, { label: "CCTV (sudah ada)" });
    node(0, -2.6, 1.1, 0.9, C.accent, "Agregator");
    const walk = ((t * 0.35) % 1) * 10 - 5;
    person(walk, 1.2, "a", C.violet);
    person(walk + 0.55, 1.25, "a", C.rose);
    screen(3.8, 0.4, "portrait", C.violet, { label: "Standee", face: -1 });
    screen(-1.2, 2.8, "wide", C.violet, { label: "Layar lebar", face: -1 });
    const p1 = [[-4.6, 3.2, -2.4], [-2, 2, -2.6], [0, 1.1, -2.6]];
    wire(p1, C.accent);
    packets(p1, t, C.green, 3, 0.4, "276 B");
    const p2 = [[0, 0.9, -2.6], [3.8, 1.2, 0.3]], p3 = [[0, 0.9, -2.6], [-1.2, 2.1, 2.7]];
    wire(p2, C.accent); wire(p3, C.accent);
    packets(p2, t + 0.3, C.accent, 2, 0.3);
    packets(p3, t + 0.6, C.accent, 2, 0.3);
  };

  SCENES.problem = (t) => {
    floor(6, 1, -3, 4);
    const pulse = 0.75 + 0.25 * Math.sin(t * 3);
    screen(3, 0.2, "portrait", C.amber, { label: "Menyala · 0 penonton", labelColor: C.amber, face: -1 });
    screen(-1.5, 2.4, "wide", C.amber, { label: "Menyala · 0 penonton", labelColor: C.amber, face: -1 });
    for (let i = 0; i < 4; i++) {
      const u = (t * 0.25 + i / 4) % 1;
      dot([3 + Math.sin(i * 2) * 0.3, 2.3 + u * 2.2, 0.2], C.amber, 4 * pulse * (1 - u) + 1);
      dot([-1.5 + Math.cos(i * 2) * 0.8, 3 + u * 2, 2.4], C.amber, 4 * pulse * (1 - u) + 1);
    }
    camera(-4.6, 3, -2.4, { label: "CCTV hanya merekam" });
    label([1.2, 0.1, -2.6], "lorong kosong", C.muted, "tiny");
  };

  SCENES.market = (t) => {
    floor(4, 1, -2, 2);
    const vals = [27.66, 29.98, 32.5, 35.23, 38.18, 41.39];
    vals.forEach((v, i) => {
      const grow = Math.min(1, (t * 0.8) - i * 0.12);
      const h = Math.max(0.05, (v / 41.39) * 4.2 * Math.max(0, grow));
      const x = -3.1 + i * 1.25;
      box(x, 0, 0, 0.75, h, 0.75, i === 0 ? C.accent : i === 5 ? C.green : C.metal, { label: grow >= 1 ? (i === 0 || i === 5 ? `${2025 + i}: ${v.toFixed(1).replace(".", ",")}` : `${2025 + i}`) : null, labelColor: i === 5 ? C.green : i === 0 ? C.accent : C.muted, labelStyle: i === 0 || i === 5 ? "pill" : "tiny" });
    });
    label([0, 5.4, 0], "CAGR 8,39% (Mordor Intelligence)", C.muted, "tiny");
  };

  SCENES.existing = (t) => {
    floor(6, 1, -3, 4);
    camera(-4.4, 3, -2.2, { label: "CCTV · sudah ada", labelColor: C.green });
    box(-2.4, 0, -0.2, 1.4, 0.5, 0.9, C.metal, { label: "Jaringan · sudah ada", labelColor: C.green });
    screen(3.6, 0.6, "portrait", C.green, { label: "Layar · sudah ada", labelColor: C.green, face: -1 });
    screen(-0.6, 3, "wide", C.green, { label: "Layar · sudah ada", labelColor: C.green, face: -1 });
    const bob = 0.15 * Math.sin(t * 2);
    box(0.9, 0.4 + bob, -2.6, 0.9, 0.9, 0.9, C.accent, { label: "SmartSign (perangkat lunak)", stroke: C.accent });
    const hub = [0.9, 0.85 + bob, -2.6];
    [[-4.4, 3.2, -2.2], [-2.4, 0.5, -0.2], [3.6, 1.4, 0.5], [-0.6, 2.1, 2.9]].forEach((p, i) => {
      wire([p, hub], C.accent, { alpha: 0.5 });
      packets([p, hub], t + i * 0.2, C.accent, 1, 0.35);
    });
  };

  SCENES.arch = (t, st) => {
    floor(6, 1, -3, 3);
    const sel = st.archNode || "camera";
    const hi = (id, c) => (sel === id ? c : C.metal);
    const up = (id) => (sel === id ? 0.25 + 0.08 * Math.sin(t * 4) : 0);
    camera(-4.2, 1.6 + up("camera"), 0, { label: "Kamera", labelColor: sel === "camera" ? C.accent : C.muted });
    box(-1.6, up("broker"), 0, 1.1, 0.8, 1, hi("broker", C.accent), { label: "Broker", labelColor: sel === "broker" ? C.accent : C.muted });
    box(1.0, up("agg"), 0, 1.2, 1.1, 1.1, hi("agg", C.accent), { label: "Agregator", labelColor: sel === "agg" ? C.accent : C.muted });
    box(-0.6, up("dash"), -2.6, 1.4, 0.15, 1, hi("dash", C.violet), { label: "Dashboard", labelColor: sel === "dash" ? C.violet : C.muted });
    const scr = sel === "screen" ? C.green : C.metal;
    box(3.7, up("screen"), 1.6, 0.7, 1.6, 0.3, scr, { label: "Standee", labelColor: sel === "screen" ? C.green : C.muted });
    box(3.7, 0.6 + up("screen"), -1.4, 1.8, 1.1, 0.3, scr, { label: "Layar lebar", labelColor: sel === "screen" ? C.green : C.muted });
    const a = [[-4.2, 1.8, 0], [-1.6, 0.5, 0]], b = [[-1.6, 0.5, 0], [1.0, 0.6, 0]];
    const c1 = [[1.0, 0.6, 0], [-1.6, 0.4, 0.1], [3.7, 0.9, 1.6]], c2 = [[1.0, 0.6, 0], [-1.6, 0.4, -0.1], [3.7, 1.1, -1.4]];
    const d = [[1.0, 0.6, 0], [-0.6, 0.2, -2.6]];
    wire(a, C.accent); wire(b, C.accent); wire(c1, C.accent, { alpha: 0.35 }); wire(c2, C.accent, { alpha: 0.35 }); wire(d, C.violet, { alpha: 0.5 });
    packets(a.concat([b[1]]), t, C.green, 2, 0.3);
    packets(c1, t + 0.2, C.accent, 1, 0.28);
    packets(c2, t + 0.7, C.accent, 1, 0.28);
    packets(d, t, C.violet, 1, 0.4);
  };

  SCENES.edge = (t) => {
    floor(4, 1, -2.5, 2.5);
    box(0, 0, 0, 2.6, 0.35, 2.2, C.metal, { label: null });
    const layers = [["YOLOv8n", C.accent], ["Pelacak IoU", C.violet], ["FairFace ViT", C.amber], ["SCRFD + InsightFace", C.rose], ["Pengelompokan", C.green]];
    layers.forEach((L, i) => {
      const y = 0.55 + i * 0.85 + 0.05 * Math.sin(t * 2 + i);
      box(0, y, 0, 2.2, 0.16, 1.8, L[1], { alpha: 0.85 });
      label([i % 2 ? -2.3 : 2.3, y + 0.15, 0], L[0], L[1]);
    });
    const u = (t * 0.35) % 1;
    dot([0, 0.4 + u * 4.4, 0], C.text, 5, { glow: true });
    label([0, 5.6, 0], "keluar: vektor angka saja", C.green);
    packets([[0, 4.9, 0], [3.8, 4.9, 0]], t, C.green, 2, 0.4, "276 B");
  };

  SCENES.decide = (t, st) => {
    floor(6, 1, -3, 4);
    const s = st.sim || { f: 0, m: 0, c: 0, together: true, cat: "MATI" };
    const kinds = [];
    for (let i = 0; i < s.f; i++) kinds.push(["a", C.rose]);
    for (let i = 0; i < s.m; i++) kinds.push(["a", C.accent]);
    for (let i = 0; i < s.c; i++) kinds.push(["c", C.amber]);
    const n = kinds.length;
    kinds.forEach((k, i) => {
      const spread = s.together ? 0.55 : 1.3;
      const cols = Math.min(n, s.together ? 5 : 7);
      const row = Math.floor(i / cols), col = i % cols;
      const x = (col - (cols - 1) / 2) * spread + Math.sin(t * 1.4 + i) * 0.05;
      const z = 0.6 + row * 0.9 + (s.together ? 0 : (i % 2) * 0.5);
      person(x, z, k[0], k[1]);
    });
    const col = s.cat === "MATI" ? C.dark : CAT()[s.cat] || C.accent;
    const lab = s.cat === "MATI" ? "Eco mode" : s.cat;
    screen(4.2, -0.6, "portrait", col, { label: lab, labelColor: s.cat === "MATI" ? C.muted : col, face: -1 });
    screen(-2.8, -2.4, "wide", col, { label: lab, labelColor: s.cat === "MATI" ? C.muted : col, face: -1 });
    camera(-5, 3, 1.8, { label: n ? `CCTV · ${n} orang` : "CCTV · kosong" });
  };

  SCENES.privacy = (t) => {
    floor(6, 1, -2, 4);
    const r = [[-5.4, 0.02, -1.2], [-1.6, 0.02, -1.2], [-1.6, 0.02, 3.2], [-5.4, 0.02, 3.2], [-5.4, 0.02, -1.2]];
    for (let i = 1; i < r.length; i++) line(r[i - 1], r[i], C.rose, { dash: [8, 6], width: 2.2, alpha: 0.95, bias: 40 });
    label([-3.5, 0.1, 3.5], "batas perangkat tepi", C.rose, "tiny");
    camera(-3.5, 1.4, 1, { label: "Node kamera" });
    for (let i = 0; i < 4; i++) {
      const y = 2.4 + i * 0.32 + 0.08 * Math.sin(t * 3 + i);
      box(-3.5 + Math.sin(t + i) * 0.35, y, 1, 1.2, 0.08, 0.7, C.rose, { alpha: 0.55 });
    }
    label([-3.5, 3.9, 1], "video: tetap di sini", C.rose);
    box(3.2, 0, 1, 1.3, 1.1, 1.2, C.accent, { label: "Agregator" });
    const p = [[-2.9, 1.6, 1], [3.2, 0.7, 1]];
    wire(p, C.green);
    packets(p, t, C.green, 3, 0.35, "276 B");
  };

  SCENES.energy = (t) => {
    floor(6, 1, -3, 4);
    const cyc = (t % 14);
    const present = cyc < 5;
    const on = cyc < 11;    // layar mati 6 detik setelah lorong kosong
    if (present) {
      const x = -4 + (cyc / 5) * 8;
      person(x, 1.2, "a", C.violet);
      person(x + 0.6, 1.3, "a", C.rose);
    }
    const col = on ? C.violet : C.dark;
    const lab = on ? (present ? "Tayang" : `Mati dalam ${Math.max(1, Math.ceil(11 - cyc))} dtk`) : "Eco mode";
    screen(3.6, 0.3, "portrait", col, { label: lab, labelColor: on ? C.violet : C.green, face: -1 });
    screen(-1, 2.8, "wide", col, { label: lab, labelColor: on ? C.violet : C.green, face: -1 });
    camera(-4.6, 3, -2.4, { label: present ? "CCTV · 2 orang" : "CCTV · kosong" });
    if (!on) {
      const u = (cyc - 11) / 3;
      dot([3.6, 2.6 + u * 1.5, 0.3], C.green, 6 * (1 - u) + 2, { glow: true });
      dot([-1, 3.4 + u * 1.5, 2.8], C.green, 6 * (1 - u) + 2, { glow: true });
    }
  };

  SCENES.results = (t) => {
    floor(5, 1, -1.5, 1.5);
    const r = [["Keluarga", 89, C.amber], ["Perempuan", 100, C.rose], ["Pasangan", 100, C.violet], ["Ramai", 100, C.accent], ["Dewasa", 100, C.accent], ["Kosong", 88, C.green]];
    r.forEach((v, i) => {
      const grow = Math.max(0, Math.min(1, t * 0.9 - i * 0.12));
      const x = -3.6 + i * 1.44;
      box(x, 0, 0, 0.8, (v[1] / 100) * 3.4 * grow + 0.03, 0.8, v[2], { label: grow >= 1 ? `${v[1]}%` : null, labelColor: v[2] });
      label([x, -0.05, -0.75], v[0], C.muted, "tiny");
    });
    label([0, 4.6, 0], "94% dari 90 keputusan", C.text);
  };

  SCENES.demo = (t) => SCENES.cover(t);

  SCENES.roadmap = (t) => {
    floor(5, 1, -2.5, 2.5);
    const steps = [["Uji CCTV asli", C.accent], ["Demand response", C.amber], ["DOOH programatik", C.green]];
    steps.forEach((s, i) => box(-2.6 + i * 2.6, 0, 0, 2.2, 0.8 + i * 1.1, 2, s[1], { label: s[0], labelColor: s[1] }));
    const u = (t * 0.2) % 1;
    const path = [[-2.6, 0.9, 0], [0, 2, 0], [2.6, 3.1, 0]];
    dot(along(path, u), C.text, 6, { glow: true });
    const ring = 3.8 + 0.1 * Math.sin(t * 2);
    for (let a = 0; a < 24; a++) {
      const ang = (a / 24) * Math.PI * 2 + t * 0.6;
      dot([2.6 + Math.cos(ang) * 1.3, ring + 0.2, Math.sin(ang) * 1.3], C.amber, 2.2);
    }
    label([2.6, 4.7, 0], "smartsign/grid/peak", C.amber, "tiny");
  };

  SCENES.closing = (t) => {
    floor(5, 1, -3, 3);
    box(0, 0.4 + 0.12 * Math.sin(t * 2), 0, 1.2, 1.2, 1.2, C.accent, { label: "SmartSign" });
    [["SDG 7", C.amber, 2.2, 0.7], ["SDG 9", C.accent, 2.9, -0.5], ["SDG 11", C.green, 3.6, 0.4]].forEach((g, k) => {
      for (let a = 0; a < 36; a++) {
        const ang = (a / 36) * Math.PI * 2 + t * g[3];
        dot([Math.cos(ang) * g[2], 1 + Math.sin(ang * 2) * 0.15 + k * 0.5, Math.sin(ang) * g[2]], g[1], 2.4);
      }
      const ang = t * g[3];
      label([Math.cos(ang) * g[2], 1.4 + k * 0.5, Math.sin(ang) * g[2]], g[0], g[1]);
    });
  };

  // ---- gambar ----
  function render(now) {
    raf = 0;
    const t = paused ? tFrozen : (now - t0) / 1000;
    if (!paused) tFrozen = t;
    if (!dragging && !paused) userYaw += (Math.sin(t * 0.25) * 0.14 - userYaw) * 0.01;
    const tc = CAMS[sceneName] || CAMS.cover, k = paused ? 1 : 0.07;
    yaw += (tc[0] - yaw) * k; pitch += (tc[1] - pitch) * k; cam[2] += (tc[2] - cam[2]) * k;
    if (!userZoom) dist = cam[2];
    const rect = canvas.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const bw = Math.max(1, Math.round(rect.width * dpr)), bh = Math.max(1, Math.round(rect.height * dpr));
    if (canvas.width !== bw || canvas.height !== bh) { canvas.width = bw; canvas.height = bh; }
    W = canvas.clientWidth; H = canvas.clientHeight; ratio = bw / W;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, W, H);
    items = []; labels = [];
    (SCENES[sceneName] || SCENES.cover)(t, state);
    items.sort((a, b) => b.depth - a.depth);
    for (const it of items) {
      if (it.k === "poly") {
        ctx.beginPath();
        it.pts.forEach((p, i) => (i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])));
        ctx.closePath();
        ctx.fillStyle = it.fill; ctx.fill();
        if (it.stroke || it.edge) { ctx.strokeStyle = it.stroke || it.edge; ctx.lineWidth = it.stroke ? 1.4 : it.edgeW || 0.9; ctx.lineJoin = "round"; ctx.stroke(); }
      } else if (it.k === "line") {
        ctx.save(); ctx.globalAlpha = it.alpha; ctx.strokeStyle = it.color; ctx.lineWidth = it.width;
        if (it.dash) ctx.setLineDash(it.dash);
        ctx.beginPath(); ctx.moveTo(it.a[0], it.a[1]); ctx.lineTo(it.b[0], it.b[1]); ctx.stroke(); ctx.restore();
      } else {
        ctx.save();
        ctx.fillStyle = it.color; ctx.beginPath(); ctx.arc(it.p[0], it.p[1], Math.max(1, it.r), 0, Math.PI * 2); ctx.fill();
        if (it.ring) { ctx.strokeStyle = C.light ? "#ffffff" : C.deck; ctx.lineWidth = 2; ctx.stroke(); }
        ctx.restore();
      }
    }
    labels.sort((a, b) => b.p[2] - a.p[2]);
    for (const L of labels) drawLabel(L);
    if (!paused) raf = requestAnimationFrame(render);
  }

  function drawLabel(L) {
    const tiny = L.style === "tiny";
    ctx.font = `${tiny ? 500 : 600} ${tiny ? 11 : 12.5}px "Plus Jakarta Sans", system-ui, sans-serif`;
    const w = ctx.measureText(L.text).width + (tiny ? 10 : 16), h = tiny ? 18 : 23;
    const x = Math.max(4, Math.min(W - w - 4, L.p[0] - w / 2)), y = Math.max(4, L.p[1] - h);
    ctx.fillStyle = C.light ? "rgba(255,255,255,0.96)" : "rgba(23,23,22,0.92)";
    ctx.strokeStyle = L.color; ctx.lineWidth = tiny ? 0.8 : 1.2;
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(x, y, w, h, 6); else ctx.rect(x, y, w, h);
    ctx.fill(); ctx.stroke();
    ctx.fillStyle = tiny ? C.muted : L.color;
    if (!tiny && C.light) ctx.fillStyle = C.text;
    ctx.textBaseline = "middle"; ctx.textAlign = "center";
    ctx.fillText(L.text, x + w / 2, y + h / 2 + 0.5);
  }

  function kick() { if (canvas && !raf) raf = requestAnimationFrame(render); }

  // ---- API ----
  window.Scene3D = {
    init(el) {
      canvas = el; ctx = el.getContext("2d");
      readColors();
      el.addEventListener("pointerdown", (e) => { dragging = true; lastX = e.clientX; lastY = e.clientY; el.setPointerCapture(e.pointerId); });
      el.addEventListener("pointermove", (e) => {
        if (!dragging) return;
        userYaw += (e.clientX - lastX) * 0.008; userPitch += (e.clientY - lastY) * 0.005;
        userPitch = Math.max(-0.38, Math.min(0.65, userPitch));
        lastX = e.clientX; lastY = e.clientY; kick();
      });
      const end = () => { dragging = false; };
      el.addEventListener("pointerup", end); el.addEventListener("pointercancel", end);
      el.addEventListener("wheel", (e) => { e.preventDefault(); userZoom = true; dist = Math.max(7, Math.min(20, dist + e.deltaY * 0.01)); kick(); }, { passive: false });
      window.addEventListener("resize", kick);
      kick();
    },
    setScene(name) { sceneName = name; userZoom = false; userPitch *= 0.3; t0 = performance.now(); tFrozen = paused ? 6 : 0; kick(); },
    setState(patch) { Object.assign(state, patch); kick(); },
    setPaused(p) { paused = p; if (p) tFrozen = Math.max(tFrozen, 6); else t0 = performance.now() - tFrozen * 1000; kick(); },
    refreshTheme() { readColors(); kick(); },
  };
})();

/* Navigasi deck, penskalaan 16:9, tema, stopwatch, dan widget interaktif per slide. */
(function () {
  "use strict";
  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));
  const slides = $$(".slide");
  const N = slides.length;
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let idx = 0;

  const two = (n) => String(n).padStart(2, "0");
  const nf = (v, d) => v.toLocaleString("id-ID", { maximumFractionDigits: d == null ? 0 : d, minimumFractionDigits: 0 });
  function announce(msg) { const el = $("#live"); el.textContent = ""; setTimeout(() => (el.textContent = msg), 30); }

  // ---- skala: bingkai 1600x900 utuh di laptop dan proyektor; layar sempit memakai tata letak cair ----
  const root = document.documentElement;
  function fit() {
    const w = window.innerWidth, h = window.innerHeight;
    const s = Math.min(w / 1640, h / 930);
    // bingkai diperkecil di bawah ~0,62 membuat teks di bawah 10 px, jadi beralih ke tata letak yang mengalir
    const fluid = w < 1100 || s < 0.62;
    if (root.classList.contains("fluid") !== fluid) root.classList.toggle("fluid", fluid);
    root.style.setProperty("--s", Math.max(0.2, s).toFixed(4));
  }
  window.addEventListener("resize", fit);
  fit();
  const isFluid = () => root.classList.contains("fluid");

  // tabel lebar bisa digeser sendiri di layar sempit, bukan melebarkan halaman
  $$("table").forEach((t) => { const w = document.createElement("div"); w.className = "table-scroll"; t.replaceWith(w); w.appendChild(t); });

  // ---- navigasi ----
  const dots = $("#dots");
  slides.forEach((s, i) => {
    const b = document.createElement("button");
    b.type = "button"; b.setAttribute("role", "tab");
    b.setAttribute("aria-label", `Slide ${i + 1}: ${s.getAttribute("aria-label").split(": ")[1]}`);
    b.addEventListener("click", () => go(i));
    dots.appendChild(b);
  });

  function apply(i) {
    slides.forEach((s, k) => s.classList.toggle("is-active", k === i));
    $$("button", dots).forEach((b, k) => b.setAttribute("aria-selected", String(k === i)));
    const s = slides[i];
    $("#counter").textContent = `SLIDE ${two(i + 1)} / ${two(N)}`;
    $("#speaker").textContent = s.dataset.speaker || "";
    $("#v-title").textContent = s.dataset.title || "";
    $("#v-cap").textContent = s.dataset.caption || "";
    $("#prev").disabled = i === 0;
    $("#next").disabled = i === N - 1;
    if (window.Scene3D) window.Scene3D.setScene(s.dataset.scene);
    if (isFluid()) window.scrollTo({ top: 0, behavior: "instant" });
    if (location.hash !== `#${i + 1}`) history.replaceState(null, "", `#${i + 1}`);
  }

  function go(i) {
    i = Math.max(0, Math.min(N - 1, i));
    if (i === idx && slides[i].classList.contains("is-active")) return;
    idx = i;
    if (document.startViewTransition && !reduce) document.startViewTransition(() => apply(i));
    else apply(i);
    announce(`Slide ${i + 1} dari ${N}: ${slides[i].getAttribute("aria-label").split(": ")[1]}`);
  }

  $("#prev").addEventListener("click", () => go(idx - 1));
  $("#next").addEventListener("click", () => go(idx + 1));
  document.addEventListener("keydown", (e) => {
    const tag = (e.target.tagName || "").toLowerCase();
    if (tag === "input" || tag === "textarea" || tag === "select" || e.target.isContentEditable || e.metaKey || e.ctrlKey || e.altKey) return;
    const k = e.key;
    // Spasi dan Tab maju, Shift+Spasi dan Shift+Tab mundur, juga saat fokus ada di tombol (mis. setelah mengeklik Selanjutnya).
    const back = (k === " " || k === "Tab") && e.shiftKey;
    if (back || k === "ArrowLeft" || k === "PageUp") { e.preventDefault(); go(idx - 1); }
    else if (k === "ArrowRight" || k === "PageDown" || k === " " || k === "Tab") { e.preventDefault(); go(idx + 1); }
    else if (k === "Home") go(0);
    else if (k === "End") go(N - 1);
    else if (/^[0-9]$/.test(k)) go(k === "0" ? 9 : Number(k) - 1);
    else if (k === "f" || k === "F") toggleFs();
    else if (k === "t" || k === "T") toggleTimer();
  });

  // geser ke kiri atau kanan di area slide untuk berpindah (layar sentuh)
  let sx = 0, sy = 0, st = 0;
  const slidesEl = $("#slides");
  slidesEl.addEventListener("touchstart", (e) => {
    const t = e.touches[0]; sx = t.clientX; sy = t.clientY; st = Date.now();
    if (e.touches.length > 1 || e.target.closest("input, textarea, select, .table-scroll, .payload, .tabs, .cmd")) st = 0;
  }, { passive: true });
  slidesEl.addEventListener("touchend", (e) => {
    if (!st) return;
    const t = e.changedTouches[0], dx = t.clientX - sx, dy = t.clientY - sy;
    if (Date.now() - st < 600 && Math.abs(dx) > 60 && Math.abs(dx) > Math.abs(dy) * 1.6) go(idx + (dx < 0 ? 1 : -1));
  }, { passive: true });

  // ---- utilitas ----
  function toggleFs() {
    if (!document.fullscreenElement) document.documentElement.requestFullscreen?.().catch(() => {});
    else document.exitFullscreen?.();
  }
  $("#fs").addEventListener("click", toggleFs);
  document.addEventListener("fullscreenchange", () => { $("#fs").textContent = document.fullscreenElement ? "Keluar layar penuh" : "Layar penuh"; fit(); });

  const themeBtn = $("#theme");
  function syncTheme() { themeBtn.textContent = document.documentElement.dataset.scheme === "dark" ? "Tema terang" : "Tema gelap"; }
  themeBtn.addEventListener("click", () => {
    const next = document.documentElement.dataset.scheme === "dark" ? "light" : "dark";
    document.documentElement.dataset.scheme = next;
    try { localStorage.setItem("ss-scheme-v2", next); } catch (e) {}
    syncTheme();
    window.Scene3D && window.Scene3D.refreshTheme();
  });
  syncTheme();

  const pauseBtn = $("#pause3d");
  function setPause(p) { pauseBtn.setAttribute("aria-pressed", String(p)); pauseBtn.textContent = p ? "Putar 3D" : "Jeda 3D"; window.Scene3D && window.Scene3D.setPaused(p); }
  pauseBtn.addEventListener("click", () => setPause(pauseBtn.getAttribute("aria-pressed") !== "true"));

  // stopwatch hitung mundur 12 menit (sesi presentasi dan demo)
  const timerBtn = $("#timer");
  let left = 720, ticking = null;
  function drawTimer() {
    const a = Math.abs(left);
    timerBtn.textContent = `${left < 0 ? "-" : ""}${two(Math.floor(a / 60))}:${two(a % 60)}`;
    timerBtn.classList.toggle("warn", left <= 120 && left > 0);
    timerBtn.classList.toggle("over", left <= 0);
  }
  function toggleTimer() {
    if (ticking) { clearInterval(ticking); ticking = null; timerBtn.setAttribute("aria-pressed", "false"); return; }
    timerBtn.setAttribute("aria-pressed", "true");
    ticking = setInterval(() => { left -= 1; drawTimer(); }, 1000);
  }
  timerBtn.addEventListener("click", toggleTimer);
  timerBtn.addEventListener("dblclick", () => { left = 720; drawTimer(); });
  drawTimer();

  // ---- slide 5: detail arsitektur ----
  const ARCH = {
    camera: ["Node kamera (edge)", "Satu proses per CCTV. Membaca RTSP, berkas, atau webcam pada 10 fps.", ["Deteksi, pelacakan, usia, gender, pengelompokan di perangkat", "Kirim satu vektor agregat tiap 2 detik, QoS 1", "Pratinjau berkotak hanya di port lokal untuk operator"]],
    broker: ["Broker MQTT", "Penyalur publish/subscribe. Demo memakai amqtt; produksi bisa Mosquitto atau EMQX tanpa mengubah kode perangkat.", ["Pesan retained: layar yang baru menyala langsung tahu perintah terakhir", "Last Will: kamera putus terdeteksi tanpa menunggu timeout", "Satu kontrak topik untuk semua perangkat"]],
    agg: ["Agregator", "Menggabungkan vektor semua kamera yang masih segar (kurang dari 9 detik), lalu memutuskan.", ["Penghalusan EMA dengan tetapan waktu 2 detik", "Iklan bertarget hanya bila bukti spesifik mencapai 0,3", "Fallback ke iklan umum; Eco mode setelah 6 detik kosong"]],
    screen: ["Node layar", "Standee potret dan layar lebar memutar video lokal sesuai perintah.", ["Merek berbeda untuk layar kedua dalam jenis yang sama", "Melaporkan iklan yang sedang tayang", "Bisa dibuka di HP/tablet/TV lewat mode --lan"]],
    dash: ["Dashboard pemantau", "Server-sent events dari agregator.", ["Vektor tiap kamera, keputusan, dan alasannya", "Latensi, tingkat pengiriman, byte per vektor, jumlah gambar", "Energi yang dihemat (Wh)"]],
  };
  function showArch(id) {
    const d = ARCH[id];
    $$(".arch-node").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.node === id)));
    const box = $("#arch-detail");
    box.replaceChildren();
    const h = document.createElement("h3"); h.textContent = d[0];
    const p = document.createElement("p"); p.textContent = d[1];
    const ul = document.createElement("ul");
    d[2].forEach((x) => { const li = document.createElement("li"); li.textContent = x; ul.appendChild(li); });
    box.append(h, p, ul);
    window.Scene3D && window.Scene3D.setState({ archNode: id });
  }
  $$(".arch-node").forEach((b) => b.addEventListener("click", () => showArch(b.dataset.node)));
  showArch("camera");

  // ---- slide 7: simulator keputusan (versi ringkas aturan aggregator.py) ----
  const sim = { f: 1, m: 1, c: 0, together: true, stable: true };
  function decide(s) {
    const adults = s.f + s.m, n = adults + s.c;
    const fshare = adults ? s.f / adults : 0;
    const crowdThr = n < 6 ? 0.75 : 0.85;
    const ev = [];
    if (n === 0) return { cat: "MATI", why: "Tidak ada audiens. Setelah 6 detik kosong kedua layar dimatikan dan detik matinya dicatat sebagai energi yang dihemat.", ev };
    if (!s.stable) return { cat: "Umum", why: "Deteksi tidak stabil (keyakinan di bawah 0,5). Layar menayangkan iklan umum, bukan iklan yang mungkin salah sasaran.", ev };
    const family = s.together && s.c > 0 && adults > 0 && n <= 5;
    const couple = s.together && s.c === 0 && s.f === 1 && s.m === 1;
    ev.push([`Keluarga (anak bersama dewasa, kelompok kecil)`, family]);
    ev.push([`Pasangan (satu laki-laki, satu perempuan)`, couple]);
    ev.push([`Ada anak di audiens`, s.c > 0]);
    ev.push([`Didominasi perempuan (${Math.round(fshare * 100)}%)`, adults >= 2 && fshare >= crowdThr]);
    ev.push([`Didominasi laki-laki (${Math.round((1 - fshare) * 100)}%)`, adults >= 2 && 1 - fshare >= crowdThr]);
    if (family) return { cat: "Anak", why: "Keluarga: anak berjalan bersama orang dewasa. Iklan dewasa diberi skor negatif.", ev };
    if (couple) return { cat: "Pasangan", why: "Dua orang dewasa berjalan bersama, satu laki-laki dan satu perempuan.", ev };
    if (s.c > 0 && adults === 0) return { cat: "Anak", why: "Anak-anak tanpa orang dewasa: bukti anak di audiens mencapai ambang.", ev };
    if (n >= 2 && adults >= 2 && fshare >= crowdThr) return { cat: "Perhiasan", why: `Rombongan perempuan${n >= 6 ? " (kerumunan butuh 85% atau lebih)" : ""}.`, ev };
    if (n >= 2 && adults >= 2 && 1 - fshare >= crowdThr) return { cat: "Olahraga", why: `Kelompok laki-laki${n >= 6 ? " (kerumunan butuh 85% atau lebih)" : ""}.`, ev };
    return { cat: "Umum", why: n >= 6 ? "Kerumunan campuran: tidak ada sinyal yang jelas, semua merek umum diputar bergantian." : "Tidak ada bukti spesifik. Kecocokan usia saja bukan bukti, jadi layar menayangkan iklan umum.", ev };
  }
  function renderSim() {
    ["f", "m", "c"].forEach((k) => ($(`#o-${k}`).textContent = sim[k]));
    const r = decide(sim);
    $("#sim-cat").textContent = r.cat === "MATI" ? "Layar mati (Eco)" : r.cat;
    $("#sim-why").textContent = r.why;
    const ul = $("#sim-evidence");
    ul.replaceChildren();
    r.ev.forEach(([t, on]) => { const li = document.createElement("li"); li.textContent = t; if (!on) li.className = "no"; ul.appendChild(li); });
    window.Scene3D && window.Scene3D.setState({ sim: Object.assign({}, sim, { cat: r.cat }) });
  }
  $$(".stepper button").forEach((b) => b.addEventListener("click", () => { const k = b.dataset.k; sim[k] = Math.max(0, Math.min(k === "c" ? 6 : 8, sim[k] + Number(b.dataset.d))); renderSim(); }));
  $("#sim-together").addEventListener("change", (e) => { sim.together = e.target.checked; renderSim(); });
  $("#sim-stable").addEventListener("change", (e) => { sim.stable = e.target.checked; renderSim(); });
  $$(".presets button").forEach((b) => b.addEventListener("click", () => {
    const [f, m, c] = b.dataset.preset.split(",").map(Number);
    Object.assign(sim, { f, m, c, together: true, stable: true });
    $("#sim-together").checked = true; $("#sim-stable").checked = true;
    renderSim();
  }));
  renderSim();

  // ---- slide 8: beban jaringan video vs vektor ----
  const VIDEO_BPS = 2e6, VEC_BPS = (276 * 8) / 2;
  function rate(bps) { return bps >= 1e6 ? `${nf(bps / 1e6, 1)} Mbps` : `${nf(bps / 1e3, 1)} kbps`; }
  function renderBw() {
    const n = Number($("#bw-cams").value);
    $("#bw-cams-o").textContent = n;
    $("#bw-video").textContent = rate(n * VIDEO_BPS);
    $("#bw-vec").textContent = rate(n * VEC_BPS);
    $("#bw-ratio").style.width = `${Math.max(0.4, (VEC_BPS / VIDEO_BPS) * 100)}%`;
    $("#bw-note").textContent = `Sekitar ${nf(Math.round(VIDEO_BPS / VEC_BPS / 100) * 100)} kali lebih ringan, dan tidak ada wajah yang bisa bocor dari jaringan.`;
  }
  $("#bw-cams").addEventListener("input", renderBw);
  renderBw();

  // ---- slide 9: kalkulator energi ----
  function num(id, lo, hi) { const v = Number($(id).value); return Number.isFinite(v) ? Math.max(lo, Math.min(hi, v)) : lo; }
  function renderEnergy() {
    const w = num("#e-watt", 0, 5000), h = num("#e-hours", 0, 24), p = num("#e-pairs", 0, 2000), tr = num("#e-tariff", 0, 10000);
    const day = (w * h) / 1000, year = day * 365 * p, rp = year * tr;
    $("#e-day").textContent = `${nf(day, 2)} kWh`;
    $("#e-year").textContent = `${nf(year)} kWh`;
    $("#e-rp").textContent = rp >= 1e9 ? `Rp${nf(rp / 1e9, 2)} miliar` : rp >= 1e6 ? `Rp${nf(rp / 1e6, 1)} juta` : `Rp${nf(rp)}`;
  }
  ["#e-watt", "#e-hours", "#e-pairs", "#e-tariff"].forEach((id) => $(id).addEventListener("input", renderEnergy));
  renderEnergy();

  // ---- slide 10: tab ----
  const tabs = $$(".tabs button");
  tabs.forEach((b) => b.addEventListener("click", () => {
    tabs.forEach((x) => { x.setAttribute("aria-selected", String(x === b)); $("#" + x.dataset.tab).hidden = x !== b; });
  }));

  // ---- slide 11: salin perintah ----
  $$(".copy").forEach((b) => b.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(b.dataset.copy); b.textContent = "Tersalin"; }
    catch (e) { b.textContent = "Gagal"; }
    setTimeout(() => (b.textContent = "Salin"), 1500);
  }));

  // ---- slide 11: deck di server (bukan localhost) memakai jalur reverse proxy nginx ----
  if (!/^(localhost|127\.0\.0\.1)$/.test(location.hostname)) $$("[data-proxy]").forEach((el) => (el.href = el.dataset.proxy));

  // ---- mulai ----
  window.Scene3D && window.Scene3D.init($("#scene"));
  if (reduce) setPause(true);
  const start = parseInt((location.hash || "").slice(1), 10);
  idx = Number.isFinite(start) ? Math.max(0, Math.min(N - 1, start - 1)) : 0;
  apply(idx);
})();

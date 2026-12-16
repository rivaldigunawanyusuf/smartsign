/* Visualisasi lalu lintas MQTT, dipakai bersama oleh halaman / dan /compact.
   - Panel di sisi kanan (dibuka dari menu titik tiga): daftar pesan yang benar-benar lewat broker, beserta topik, arah, QoS, retained, ukuran, isi.
   - Label topik di panah: berkedip tiap pesan lewat.
   Tidak punya logika keputusan: hanya menampilkan umpan /mqtt dari agregator. */
(function () {
  var KIND = { vector: ['Vektor audiens', '#3c5499'], command: ['Perintah layar', '#3d6a28'], status: ['Status / Last Will', '#6e665b'], playing: ['Iklan tayang', '#6a5a9c'], state: ['Keadaan agregator', '#9c4a10'], lain: ['Lain', '#6e665b'] };
  var css = '' +
    '#mq{position:fixed;top:0;right:0;bottom:0;width:410px;max-width:94vw;background:#fff;border-left:1px solid #dcd5c8;box-shadow:-10px 0 30px rgba(15,40,55,.12);z-index:60;display:flex;flex-direction:column;transform:translateX(105%);transition:transform .2s;font:12px/1.4 Inter,system-ui,sans-serif;color:#1b1814}' +
    '#mq.open{transform:none}' +
    '#mq .h{display:flex;align-items:center;gap:8px;padding:12px 14px 8px}#mq .h b{font:700 15px "Space Grotesk",Inter,sans-serif;flex:1}' +
    '#mq .x{border:0;background:transparent;cursor:pointer;font-size:20px;line-height:1;color:#59534a;width:28px;height:28px;border-radius:8px}#mq .x:hover{background:#f2eee6}' +
    '#mq .priv{margin:0 14px 8px;padding:8px 10px;border-radius:10px;background:#eef3e6;border:1px solid #c9d9b8;color:#2f4f1f;font-size:11.5px}' +
    '#mq .priv b{font-weight:700}' +
    '#mq .st{display:flex;gap:16px;padding:0 14px 8px}#mq .st .l{font-size:10px;font-weight:600;text-transform:uppercase;letter-spacing:.05em;color:#59534a}#mq .st .v{font:700 15px "Space Grotesk",Inter,sans-serif}' +
    '#mq .lg{display:flex;flex-wrap:wrap;gap:4px 10px;padding:0 14px 8px;font-size:10.5px;color:#59534a}#mq .lg i{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:4px}' +
    '#mq .ls{flex:1;overflow-y:auto;padding:0 12px 12px;border-top:1px solid #dcd5c8}' +
    '#mq .r{margin-top:7px;padding:7px 9px;border:1px solid #dcd5c8;border-left-width:4px;border-radius:9px;background:#fdfbf7}' +
    '#mq .r.new{animation:mqn .9s}@keyframes mqn{from{background:#f4ecd4}to{background:#fdfbf7}}' +
    '#mq .r .a{display:flex;align-items:center;gap:6px;flex-wrap:wrap}#mq .t{font:11px "JetBrains Mono",ui-monospace,monospace;color:#1b1814;word-break:break-all}' +
    '#mq .tm{font:10.5px "JetBrains Mono",ui-monospace,monospace;color:#59534a}' +
    '#mq .dir{font-weight:600}#mq .bd{font-size:10px;font-weight:700;padding:0 6px;border-radius:999px;background:#f2eee6;color:#3d3832}#mq .bd.rt{background:#fbefd6;color:#7d5a00}' +
    '#mq .p{font:10.5px "JetBrains Mono",ui-monospace,monospace;color:#3d3832;margin-top:3px;word-break:break-all;opacity:.9}' +
    '.mql{position:fixed;z-index:40;transform:translate(-50%,-50%);font:600 10px "JetBrains Mono",ui-monospace,monospace;color:#5c4300;background:#fff;border:1px solid #7d5a00;border-radius:999px;padding:1px 8px;white-space:nowrap;pointer-events:none;transition:background .15s,color .15s}' +
    '.mql.f{background:#7d5a00;color:#fff}.mql small{font-weight:500;opacity:.75;margin-left:4px}';
  var st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);

  var drawer = document.createElement('div'); drawer.id = 'mq';
  drawer.innerHTML = '<div class="h"><b>Lalu lintas MQTT</b><button class="x" aria-label="Tutup">×</button></div>' +
    '<div class="priv"><b>Yang dikirim hanya angka, bukan gambar.</b> Frame video diproses dan dibuang di perangkat kamera; ke jaringan hanya keluar vektor audiens. <span id="mqImg">Gambar dikirim: 0</span></div>' +
    '<div class="st"><div><div class="l">Pesan / detik</div><div class="v" id="mqRate">0</div></div><div><div class="l">Vektor kamera</div><div class="v" id="mqVec">-</div></div><div><div class="l">Terbesar</div><div class="v" id="mqMax">-</div></div></div>' +
    '<div class="lg">' + Object.keys(KIND).filter(function (k) { return k !== 'lain'; }).map(function (k) { return '<span><i style="background:' + KIND[k][1] + '"></i>' + KIND[k][0] + '</span>'; }).join('') + '</div>' +
    '<div class="ls" id="mqList"></div>';
  document.body.appendChild(drawer);
  drawer.querySelector('.x').addEventListener('click', function () { setOpen(false); });

  var optBox = null;
  function setOpen(v) { drawer.classList.toggle('open', v); if (optBox) optBox.checked = v; try { localStorage.setItem('mqOpen', v ? '1' : '0'); } catch (e) {} }
  function addMenuOption() {
    var menu = document.getElementById('menu'); if (!menu) return;
    var lab = document.createElement('label'); lab.className = 'opt'; lab.style.marginTop = '12px';
    lab.innerHTML = '<span class="tx">Lalu lintas MQTT<small>Pesan yang mengalir lewat broker</small></span><input type="checkbox" id="optMq"><span class="sw"></span>';
    menu.appendChild(lab); optBox = lab.querySelector('input');
    optBox.addEventListener('change', function () { setOpen(optBox.checked); });
    try { if (localStorage.getItem('mqOpen') === '1') setOpen(true); } catch (e) {}
  }
  addMenuOption();

  /* ---- data ---- */
  var times = [], vecN = 0, vecSum = 0, maxCam = 0, list = drawer.querySelector('#mqList');
  function hm(t) { var d = new Date(t), p = function (v) { return String(v).padStart(2, '0'); }; return p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds()); }
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  function row(ev, isNew) {
    var k = KIND[ev.kind] || KIND.lain, el = document.createElement('div'); el.className = 'r' + (isNew ? ' new' : ''); el.style.borderLeftColor = k[1];
    el.innerHTML = '<div class="a"><span class="tm">' + hm(ev.ts) + '</span><span class="dir">' + esc(ev.src) + ' → ' + esc(ev.dst) + '</span><span class="bd">QoS ' + ev.qos + '</span>' + (ev.retain ? '<span class="bd rt">retained</span>' : '') + '<span class="bd">' + ev.size + ' B</span></div>' +
      '<div class="t">' + esc(ev.topic) + '</div><div class="p">' + esc(ev.brief) + '</div>';
    return el;
  }
  var seen = {};
  function add(ev, isNew) {
    var key = ev.ts + ev.topic; if (seen[key]) return; seen[key] = 1;
    list.insertBefore(row(ev, isNew), list.firstChild); while (list.children.length > 70) list.removeChild(list.lastChild);
    if (!isNew) return;
    times.push(Date.now());
    if (ev.kind === 'vector') { vecN++; vecSum += ev.size; maxCam = Math.max(maxCam, ev.size); }
    pulse(ev);
  }
  setInterval(function () {
    var now = Date.now(); times = times.filter(function (t) { return now - t < 10000; });
    drawer.querySelector('#mqRate').textContent = (times.length / 10).toFixed(1);
    drawer.querySelector('#mqVec').textContent = vecN ? Math.round(vecSum / vecN) + ' B' : '-';
    drawer.querySelector('#mqMax').textContent = maxCam ? maxCam + ' B' : '-';
    drawer.querySelector('#mqImg').textContent = 'Gambar dikirim: 0 (pesan kamera terbesar hanya ' + (maxCam || '-') + ' byte).';
  }, 1000);

  /* ---- label topik di panah ---- */
  var labels = {};
  function mk(key, title) { var e = document.createElement('div'); e.className = 'mql'; e.dataset.k = key; e.title = title; document.body.appendChild(e); labels[key] = e; return e; }
  function rect(sel) { var e = document.querySelector(sel); return e ? e.getBoundingClientRect() : null; }
  function place() {
    var agg = rect('#agg'), cam = rect('.cam') || rect('#cam');
    if (agg && cam) {
      var L = labels.cam || mk('cam', 'Kamera → agregator'), side = cam.right < agg.left + 10;
      if (side) { var gap = agg.left - cam.right; L.style.left = (cam.right + gap / 2) + 'px'; L.style.top = (cam.top + cam.height / 2 - 18) + 'px'; L.innerHTML = 'vector'; }
      else { L.style.left = (cam.left + cam.width / 2 + 56) + 'px'; L.style.top = ((cam.bottom + agg.top) / 2) + 'px'; L.innerHTML = 'camera/cam-a/vector<small>QoS1</small>'; }
    }
    [['#scStandee', 'standee'], ['#scWide', 'wide']].forEach(function (x) {
      var r = rect(x[0]); if (!r) return;
      var L = labels[x[1]] || mk(x[1], 'Agregator → layar'); L.style.left = (r.left + r.width / 2 + 78) + 'px'; L.style.top = (r.top - 16) + 'px';
      L.innerHTML = 'screen/' + x[1] + '/command<small>retained</small>';
    });
  }
  function flash(k) { var e = labels[k]; if (!e) return; e.classList.add('f'); clearTimeout(e._t); e._t = setTimeout(function () { e.classList.remove('f'); }, 450); }
  function pulse(ev) {
    var p = ev.topic.split('/');
    if (ev.kind === 'vector') flash('cam');
    else if (ev.kind === 'command' && labels[p[2]]) flash(p[2]);
  }
  setInterval(place, 700); window.addEventListener('resize', place); window.addEventListener('scroll', place, { passive: true }); setTimeout(place, 400);

  fetch('mqtt/recent').then(function (r) { return r.json(); }).then(function (a) { a.forEach(function (ev) { add(ev, false); }); }).catch(function () {})
    .then(function () { var es = new EventSource('mqtt'); es.onmessage = function (e) { try { add(JSON.parse(e.data), true); } catch (x) {} }; });
})();

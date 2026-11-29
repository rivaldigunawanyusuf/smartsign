'use strict';
/*
  SmartSign Demo: server tunggal.
  Jalankan: node server.js, lalu buka http://127.0.0.1:8787/
  Semua logika ada di demo-server.js (agregator, keputusan, aliran data) dan demo-data.js (kampanye).
*/
const http = require('http');
const demo = require('./demo-server.js');

const PORT = Number(process.env.PORT) || 8787;
const HOST = '127.0.0.1';

http.createServer((req, res) => {
  if (!demo.handle(req, res, true)) { res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' }); res.end('tidak ada'); }
}).listen(PORT, HOST, () => {
  console.log('SmartSign Demo siap di http://' + HOST + ':' + PORT + '/');
  console.log('Tekan Ctrl+C untuk berhenti.');
});

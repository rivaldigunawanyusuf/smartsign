/*
  Data demo SmartSign (mandiri). 6 jenis iklan, tiap jenis 2 brand, tiap brand punya satu video lebar (layar besar)
  dan satu video tegak (standee), jadi jumlah video lebar dan tegak sama (12 dan 12).
  Semua video adalah video publik di YouTube dari kanal resmi brand, hanya ditautkan.
  ages = kelompok usia sasaran (c anak, t remaja, a dewasa, s lansia). group = cocok untuk rombongan 3 orang atau lebih.
  family = cocok untuk keluarga (ada anak bersama dewasa). gender = 'f' bila ditujukan terutama untuk audiens perempuan.
  media.yt = video lebar, media.p.yt = video tegak. ar = lebar / tinggi video asli.
*/
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.DEMO_DATA = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  var AGE = ['c', 't', 'a', 's'];
  var CATS = ['Perhiasan', 'Fashion', 'Kecantikan', 'Olahraga', 'Hiburan', 'Anak'];
  var L = 16 / 9, T = 9 / 16;
  function v(land, port, par) { return { yt: land, ar: L, p: { yt: port, ar: par || T } }; }
  var CAMPS = [
    { id: 'pandora', cat: 'Perhiasan', brand: 'Pandora', name: 'Pandora', color: '#6b2d5c', ages: ['t', 'a'], prio: 's', gender: 'f', media: v('ljD4Pq2Zo4w', 'VZkHdSe7T6g') },
    { id: 'swarovski', cat: 'Perhiasan', brand: 'Swarovski', name: 'Swarovski', color: '#1f2937', ages: ['t', 'a'], prio: 's', gender: 'f', media: v('DAOBTQQoGV4', 'M4mVC1fX_ak') },
    { id: 'uniqlo', cat: 'Fashion', brand: 'Uniqlo', name: 'Uniqlo', color: '#b3202a', ages: ['t', 'a'], prio: 'r', media: v('J-lbBDiTcA0', 'ELbXtyyBDqc', 576 / 1024) },
    { id: 'charleskeith', cat: 'Fashion', brand: 'Charles & Keith', name: 'Charles & Keith', color: '#111827', ages: ['t', 'a'], prio: 'r', gender: 'f', media: v('b5O5EmbAlr4', 'agqI1Q33IUw') },
    { id: 'wardah', cat: 'Kecantikan', brand: 'Wardah', name: 'Wardah', color: '#0f766e', ages: ['t', 'a'], prio: 'r', gender: 'f', media: v('6rxVLvzb4tw', '5h-PN2Iagpo') },
    { id: 'maybelline', cat: 'Kecantikan', brand: 'Maybelline', name: 'Maybelline', color: '#be185d', ages: ['t', 'a'], prio: 'r', gender: 'f', media: v('BlxpHFOzNgY', 'hXrd3MGwTx4') },
    { id: 'nike', cat: 'Olahraga', brand: 'Nike', name: 'Nike', color: '#111111', ages: ['t', 'a'], prio: 'r', media: v('vyjhrYmboO8', 'X04iAN_QhOY') },
    { id: 'salomon', cat: 'Olahraga', brand: 'Salomon', name: 'Salomon', color: '#3f6212', ages: ['t', 'a'], prio: 'r', media: v('lJbK91B0IpA', '171t5r_PS4A') },
    { id: 'cinema', cat: 'Hiburan', brand: 'Cinema XXI', name: 'Cinema XXI', color: '#1e3a8a', ages: ['t', 'a'], prio: 'r', group: true, media: v('v2D_dDeCVNg', 'bjHn0hdddzQ', 1080 / 1350) },
    { id: 'netflix', cat: 'Hiburan', brand: 'Netflix Indonesia', name: 'Netflix Indonesia', color: '#7f1d1d', ages: ['t', 'a'], prio: 'r', group: true, media: v('xHbvT2-nHhU', 'iPbvmBlA6bk', 1080 / 1350) },
    { id: 'kidzooona', cat: 'Anak', brand: 'Kidzooona', name: 'Kidzooona', color: '#c2410c', ages: ['c'], prio: 'r', group: true, family: true, media: v('DQJMl1K4pvE', 'cDVUXuT0tpg') },
    { id: 'lego', cat: 'Anak', brand: 'LEGO', name: 'LEGO', color: '#b45309', ages: ['c', 't'], prio: 'r', group: true, family: true, media: v('7oFofeiBVPo', 'qyAtDBzFBdg') }
  ];
  var SCREENS = [{ id: 'standee', portrait: true }, { id: 'wide', portrait: false }];
  return { AGE: AGE, CATS: CATS, CAMPS: CAMPS, SCREENS: SCREENS };
});

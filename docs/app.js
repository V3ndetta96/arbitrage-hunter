/* Arbitrage Hunter — página estática que lee los datos de la rama "datos" del repositorio. */
(() => {
  'use strict';

  const $ = (s) => document.querySelector(s);
  const HORAS_ANIO = 24 * 365;
  const MAX_FILAS = 300;
  const VIEJO_MIN = 40;
  const nf = (d) => new Intl.NumberFormat('es-AR', { minimumFractionDigits: d, maximumFractionDigits: d });
  const NF = [nf(0), nf(1), nf(2), nf(3), nf(4)];
  const precioChico = new Intl.NumberFormat('es-AR', { maximumSignificantDigits: 4 });

  const est = {
    datos: null, base: '', orden: { col: 'neto', asc: false },
    excluidos: new Set(leerLocal('ah_excluidos', [])),
    comisiones: leerLocal('ah_comisiones', {}),
    sel: null, hist: {},
    rangoDias: [7, 15, 30].includes(leerLocal('ah_rango', 30)) ? leerLocal('ah_rango', 30) : 30,
  };

  // ---------------- utilidades ----------------
  function leerLocal(clave, defecto) {
    try { const v = localStorage.getItem(clave); return v ? JSON.parse(v) : defecto; } catch { return defecto; }
  }
  function guardarLocal(clave, valor) {
    try { localStorage.setItem(clave, JSON.stringify(valor)); } catch { /* sin almacenamiento */ }
  }
  function pct(x, d = 1, signo = false) {
    if (x === null || x === undefined || !isFinite(x)) return '—';
    const s = NF[d].format(x * 100) + ' %';
    return signo && x > 0 ? '+' + s : s;
  }
  function usd(x) {
    if (x === null || x === undefined || !isFinite(x)) return '—';
    if (x >= 1e9) return NF[1].format(x / 1e9) + ' mil M';
    if (x >= 1e6) return NF[1].format(x / 1e6) + ' M';
    if (x >= 1e3) return NF[0].format(x / 1e3) + ' mil';
    return NF[0].format(x);
  }
  function hace(ms) {
    if (!ms) return '—';
    const min = Math.round((Date.now() - ms) / 60000);
    if (min < 1) return 'recién';
    if (min < 60) return `hace ${min} min`;
    const h = Math.round(min / 60);
    if (h < 48) return `hace ${h} h`;
    return `hace ${Math.round(h / 24)} días`;
  }
  function el(tag, attrs = {}, ...hijos) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      if (k === 'class') e.className = v;
      else if (k === 'text') e.textContent = v;
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? '' : v);
    }
    for (const h of hijos) if (h !== null && h !== undefined) e.append(h);
    return e;
  }
  const nombre = (clave) => est.datos.exchanges[clave]?.nombre || clave;
  const tipo = (clave) => est.datos.exchanges[clave]?.tipo || '';
  const comision = (clave) => {
    const c = est.comisiones[clave];
    return typeof c === 'number' ? c : (est.datos.exchanges[clave]?.comision ?? 0.0005);
  };

  // ---------------- datos ----------------
  function origenDatos() {
    const q = new URLSearchParams(location.search).get('datos');
    if (q) return q.replace(/\/$/, '');
    if (window.AH_DATOS) return window.AH_DATOS;
    const host = location.hostname;
    if (host.endsWith('.github.io')) {
      const dueno = host.split('.')[0];
      const repo = location.pathname.split('/').filter(Boolean)[0] || `${dueno}.github.io`;
      return `https://raw.githubusercontent.com/${dueno}/${repo}/datos`;
    }
    return '../datos';
  }
  function repoUrl() {
    if (window.AH_REPO) return window.AH_REPO;
    const host = location.hostname;
    if (!host.endsWith('.github.io')) return null;
    const dueno = host.split('.')[0];
    const repo = location.pathname.split('/').filter(Boolean)[0] || `${dueno}.github.io`;
    return `https://github.com/${dueno}/${repo}`;
  }
  async function leerGz(url) {
    const r = await fetch(`${url}?t=${Math.floor(Date.now() / 120000)}`, { cache: 'no-store' });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    if (typeof DecompressionStream === 'undefined') throw new Error('Tu navegador es muy viejo para leer los datos comprimidos.');
    const texto = await new Response(r.body.pipeThrough(new DecompressionStream('gzip'))).text();
    return JSON.parse(texto);
  }

  // ---------------- costos ----------------
  function deslizamiento(libro, lado, monto) {
    // devuelve fracción, null si el libro no alcanza, undefined si no hay libro
    if (!libro) return undefined;
    const montos = est.datos.montos, arr = libro[lado];
    if (!arr) return undefined;
    if (monto <= montos[0]) return arr[0];
    for (let i = 1; i < montos.length; i++) {
      if (monto <= montos[i]) {
        const a = arr[i - 1], b = arr[i];
        if (b === null) return null;
        if (a === null) return b;
        return a + (b - a) * (monto - montos[i - 1]) / (montos[i] - montos[i - 1]);
      }
    }
    return undefined;  // monto más grande que el máximo medido: sin dato del libro
  }
  function costo(f, monto) {
    const libros = est.datos.libros || {};
    const lc = libros[`${f.c}|${f.m}`], ll = libros[`${f.l}|${f.m}`];
    const comisiones = 2 * (comision(f.c) + comision(f.l));
    let desl = 0, sinLibro = false, insuficiente = false;
    for (const [lib, lado] of [[lc, 'v'], [lc, 'c'], [ll, 'c'], [ll, 'v']]) {
      const s = deslizamiento(lib, lado, monto);
      if (s === undefined) sinLibro = true;
      else if (s === null) insuficiente = true;
      else desl += s;
    }
    return { total: comisiones + desl, comisiones, desl, sinLibro, insuficiente, lc, ll };
  }
  function derivar(f, monto, plazo) {
    const k = costo(f, monto);
    const usa7 = f.a7 !== null && f.n7 >= 72;
    const base = usa7 ? f.a7 : f.apr;
    const neto = base - k.total * 365 / plazo;
    const horas = base > 0 ? k.total / (base / HORAS_ANIO) : Infinity;
    return { ...f, costo: k.total, k, base, usa7, neto, horas };
  }

  // ---------------- tabla ----------------
  function filtros() {
    return {
      monto: montoElegido(), plazo: +$('#f-plazo').value, vol: +$('#f-vol').value,
      estab: +$('#f-estab').value, buscar: $('#f-buscar').value.trim().toUpperCase(),
      soloDex: $('#f-solodex').checked,
    };
  }
  function montoElegido() {
    if ($('#f-monto').value !== 'otro') return +$('#f-monto').value;
    const v = parseFloat($('#f-monto-otro').value);
    return isFinite(v) && v > 0 ? v : 1000;
  }
  function filasVisibles() {
    const F = filtros();
    const filas = [];
    for (const f of est.datos.pares) {
      if (est.excluidos.has(f.c) || est.excluidos.has(f.l)) continue;
      if (F.soloDex && (tipo(f.c) !== 'DEX' || tipo(f.l) !== 'DEX')) continue;
      if (F.vol > 0 && !(f.v >= F.vol)) continue;
      if (F.estab > 0 && !(f.e7 >= F.estab)) continue;
      if (F.buscar && !f.m.includes(F.buscar)) continue;
      filas.push(derivar(f, F.monto, F.plazo));
    }
    const { col, asc } = est.orden;
    const val = (x) => {
      const v = col === 'm' ? x.m : x[col];
      return v === null || v === undefined || (typeof v === 'number' && !isFinite(v)) ? null : v;
    };
    filas.sort((a, b) => {
      const va = val(a), vb = val(b);
      if (va === null && vb === null) return 0;
      if (va === null) return 1;
      if (vb === null) return -1;
      const r = typeof va === 'string' ? va.localeCompare(vb) : va - vb;
      return asc ? r : -r;
    });
    return filas;
  }
  function celdaEx(clave) {
    return el('td', {}, nombre(clave), el('span', { class: 'etiqueta', text: tipo(clave) }));
  }
  function celdaNum(texto, clase = '') { return el('td', { class: 'n ' + clase, text: texto }); }
  function dibujarTabla() {
    const filas = filasVisibles();
    const cuerpo = $('#cuerpo');
    cuerpo.replaceChildren();
    for (const f of filas.slice(0, MAX_FILAS)) {
      const costoTxt = pct(f.costo, 2);
      const tdCosto = celdaNum(costoTxt);
      if (f.k.sinLibro) tdCosto.append(el('span', { class: 'sinlibro', title: 'Sin libro de órdenes medido para este monto: solo comisiones', text: '*' }));
      if (f.k.insuficiente) tdCosto.append(el('span', { class: 'sinlibro', title: 'El libro no alcanza para este monto', text: '!' }));
      const tr = el('tr', { onclick: () => abrirDetalle(f), class: est.sel && est.sel.m === f.m && est.sel.c === f.c && est.sel.l === f.l ? 'sel' : null },
        el('td', {}, el('b', { text: f.m })),
        celdaEx(f.c), celdaEx(f.l),
        celdaNum(pct(f.apr, 1), f.apr > 0 ? 'pos' : 'neg'),
        celdaNum(f.n7 ? pct(f.a7, 1) : '—', f.a7 > 0 ? 'pos' : (f.a7 < 0 ? 'neg' : 'tenue')),
        celdaNum(f.n7 ? pct(f.e7, 0) : '—', 'tenue'),
        celdaNum(f.n30 ? pct(f.a30, 1) : '—', f.a30 > 0 ? 'pos' : (f.a30 < 0 ? 'neg' : 'tenue')),
        tdCosto,
        celdaNum(pct(f.neto, 1), f.neto > 0 ? 'pos' : 'neg'),
        celdaNum(isFinite(f.horas) ? NF[0].format(f.horas) : '—', 'tenue'),
        celdaNum(pct(f.dp, 2, true), 'tenue'),
        celdaNum(usd(f.v), 'tenue'),
      );
      cuerpo.append(tr);
    }
    $('#vacio').hidden = filas.length > 0;
    const F = filtros();
    $('#nota-tabla').textContent = `${filas.length} pares${filas.length > MAX_FILAS ? ` (se muestran los primeros ${MAX_FILAS})` : ''} · costos para ${usd(F.monto)} USD por pata, neto repartido en ${F.plazo} día${F.plazo > 1 ? 's' : ''} · * sin libro medido para ese monto, solo comisiones · ! el libro no alcanza para el monto`;
    for (const th of document.querySelectorAll('#tabla th[data-orden]')) {
      th.classList.toggle('activo', th.dataset.orden === est.orden.col);
      th.classList.toggle('asc', th.dataset.orden === est.orden.col && est.orden.asc);
    }
  }

  // ---------------- detalle ----------------
  async function abrirDetalle(f) {
    est.sel = f;
    dibujarTabla();
    const det = $('#detalle');
    det.hidden = false;
    $('#det-titulo').textContent = `${f.m}: corto en ${nombre(f.c)}, largo en ${nombre(f.l)}`;
    dibujarCostos(f);
    dibujarTasas(f.m);
    det.scrollIntoView({ behavior: 'smooth', block: 'start' });
    const caja = $('#det-grafico');
    caja.replaceChildren(el('p', { class: 'nota', text: 'Cargando historial…' }));
    $('#det-nota-grafico').textContent = '';
    try {
      const [hc, hl] = await Promise.all([cargarHist(f.c), cargarHist(f.l)]);
      if (est.sel !== f) return;
      est.grafico = [caja, f, hc?.monedas?.[f.m], hl?.monedas?.[f.m]];
      dibujarGrafico(...est.grafico);
    } catch (e) {
      caja.replaceChildren(el('p', { class: 'nota', text: `No se pudo leer el historial (${e.message}).` }));
    }
  }
  async function cargarHist(clave) {
    if (!est.hist[clave]) est.hist[clave] = leerGz(`${est.base}/hist/${clave}.json.gz`).catch((e) => { delete est.hist[clave]; throw e; });
    return est.hist[clave];
  }
  function dibujarCostos(f) {
    const F = filtros();
    const k = f.k;
    const lado = (lib, l) => {
      const s = deslizamiento(lib, l, F.monto);
      return s === undefined ? 'sin medir' : (s === null ? 'no alcanza' : pct(s, 3));
    };
    const filas = [
      ['Comisiones (4 operaciones)', pct(k.comisiones, 3)],
      [`Vender en ${nombre(f.c)} (abrir corto)`, lado(k.lc, 'v')],
      [`Comprar en ${nombre(f.l)} (abrir largo)`, lado(k.ll, 'c')],
      [`Comprar en ${nombre(f.c)} (cerrar corto)`, lado(k.lc, 'c')],
      [`Vender en ${nombre(f.l)} (cerrar largo)`, lado(k.ll, 'v')],
    ];
    const t = $('#det-costos');
    t.replaceChildren(el('tr', {}, el('th', { text: 'Concepto' }), el('th', { class: 'n', text: '% del monto' })));
    for (const [a, b] of filas) t.append(el('tr', {}, el('td', { text: a }), el('td', { class: 'n', text: b })));
    t.append(el('tr', { class: 'total' }, el('td', { text: `Total ida y vuelta (${NF[2].format(F.monto * k.total)} USD)` }), el('td', { class: 'n', text: pct(k.total, 3) })));
    t.append(el('tr', {}, el('td', { text: f.usa7 ? 'Diferencia usada (promedio 7 d)' : 'Diferencia usada (actual: falta historial)' }), el('td', { class: 'n', text: pct(f.base, 1) + ' anual' })));
    t.append(el('tr', {}, el('td', { text: 'Funding que cobrarías por día con tu monto' }), el('td', { class: 'n', text: NF[2].format(F.monto * f.base / 365) + ' USD' })));
    t.append(el('tr', {}, el('td', { text: 'Horas para cubrir el costo' }), el('td', { class: 'n', text: isFinite(f.horas) ? NF[0].format(f.horas) : '—' })));
  }
  function dibujarTasas(moneda) {
    const t = $('#det-tasas');
    const tasas = est.datos.tasas?.[moneda] || {};
    t.replaceChildren(el('tr', {}, el('th', { text: 'Exchange' }), el('th', { class: 'n', text: 'Anual' }), el('th', { class: 'n', text: 'Paga cada' }), el('th', { class: 'n', text: 'Precio' }), el('th', { class: 'n', text: 'Vol. 24 h' })));
    const orden = Object.entries(tasas).sort((a, b) => b[1][0] - a[1][0]);
    for (const [clave, [th, periodo, precio, vol]] of orden) {
      t.append(el('tr', {},
        el('td', {}, nombre(clave), el('span', { class: 'etiqueta', text: tipo(clave) })),
        el('td', { class: 'n ' + (th > 0 ? 'pos' : 'neg'), text: pct(th * HORAS_ANIO, 1) }),
        el('td', { class: 'n tenue', text: `${NF[0].format(periodo)} h` }),
        el('td', { class: 'n tenue', text: precio ? (precio >= 1 ? NF[2].format(precio) : precioChico.format(precio)) : '—' }),
        el('td', { class: 'n tenue', text: usd(vol) }),
      ));
    }
  }

  // ---------------- gráfico ----------------
  function serie(d, desde, hasta) {
    const out = new Array(hasta - desde).fill(null);
    if (!d) return out;
    for (let i = 0; i < d.r.length; i++) {
      const h = d.h0 + i;
      if (h >= desde && h < hasta && d.r[i] !== null) out[h - desde] = d.r[i] / 1e9 * HORAS_ANIO;
    }
    return out;
  }
  function dibujarGrafico(caja, f, dc, dl) {
    const dias = est.rangoDias;
    const hasta = est.datos.hora + 1, desde = hasta - dias * 24;
    $('#det-titulo-grafico').textContent = `Diferencia de funding, últimos ${dias} días`;
    marcarRango();
    const sc = serie(dc, desde, hasta), sl = serie(dl, desde, hasta);
    const dif = sc.map((v, i) => (v === null || sl[i] === null ? null : v - sl[i]));
    const hay = dif.filter((v) => v !== null).length;
    if (!hay) {
      caja.replaceChildren(el('p', { class: 'nota', text: 'Todavía no hay historial para este par. Se completa con cada actualización y con el relleno automático.' }));
      return;
    }
    $('#det-nota-grafico').textContent = `${hay} horas con datos de ambos exchanges en los últimos ${dias} días. Valores anualizados.`;
    const ancho = Math.max(300, caja.clientWidth || 600), alto = 240;
    const m = { t: 10, r: 12, b: 26, l: 56 };
    const iw = ancho - m.l - m.r, ih = alto - m.t - m.b;
    const todos = [...sc, ...sl, ...dif, 0].filter((v) => v !== null);
    let ymin = Math.min(...todos), ymax = Math.max(...todos);
    if (ymin === ymax) { ymin -= 0.01; ymax += 0.01; }
    const pad = (ymax - ymin) * 0.06; ymin -= pad; ymax += pad;
    const x = (i) => m.l + (i / (dif.length - 1)) * iw;
    const y = (v) => m.t + (1 - (v - ymin) / (ymax - ymin)) * ih;
    const NS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('viewBox', `0 0 ${ancho} ${alto}`);
    svg.setAttribute('height', alto);
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', `Diferencia de funding anualizada entre ${nombre(f.c)} y ${nombre(f.l)} para ${f.m}, últimos 30 días`);
    const add = (tag, attrs, padre = svg) => { const e = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); padre.append(e); return e; };
    // rejilla y eje Y
    const paso = niceStep((ymax - ymin) / 5);
    const gY = add('g', { class: 'eje rejilla' });
    for (let v = Math.ceil(ymin / paso) * paso; v <= ymax; v += paso) {
      add('line', { x1: m.l, x2: ancho - m.r, y1: y(v), y2: y(v) }, gY);
      const t = add('text', { x: m.l - 6, y: y(v) + 4, 'text-anchor': 'end' }, gY);
      t.textContent = pct(Math.abs(v) < paso / 1000 ? 0 : v, Math.abs(paso) < 0.01 ? 1 : 0);
    }
    add('line', { x1: m.l, x2: ancho - m.r, y1: y(0), y2: y(0), stroke: 'currentColor', 'stroke-opacity': '0.35' });
    // eje X: un rótulo cada 5, 3 o 1 días según el período
    const gX = add('g', { class: 'eje' });
    const cadaDias = dias >= 30 ? 5 : (dias >= 15 ? 3 : 1);
    for (let i = 0; i < dif.length; i += 24 * cadaDias) {
      const fecha = new Date((desde + i) * 3600000);
      const t = add('text', { x: x(i), y: alto - 6, 'text-anchor': 'middle' }, gX);
      t.textContent = `${fecha.getUTCDate()}/${fecha.getUTCMonth() + 1}`;
    }
    const camino = (s) => {
      let d = '', abierto = false;
      s.forEach((v, i) => { if (v === null) { abierto = false; return; } d += `${abierto ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`; abierto = true; });
      return d;
    };
    const colores = { c: '#d08a2b', l: '#6b7fd6', d: 'var(--acento)' };
    add('path', { d: camino(sc), fill: 'none', stroke: colores.c, 'stroke-width': 1.2, 'stroke-opacity': 0.8 });
    add('path', { d: camino(sl), fill: 'none', stroke: colores.l, 'stroke-width': 1.2, 'stroke-opacity': 0.8 });
    add('path', { d: camino(dif), fill: 'none', stroke: colores.d, 'stroke-width': 2.2 });
    const guia = add('line', { y1: m.t, y2: m.t + ih, stroke: 'currentColor', 'stroke-opacity': 0, 'stroke-dasharray': '3 3' });
    const leyenda = el('div', { class: 'leyenda' },
      el('span', { style: `--c:${colores.d}`, text: 'Diferencia (lo que cobrás)' }),
      el('span', { style: `--c:${colores.c}`, text: `Funding en ${nombre(f.c)} (corto)` }),
      el('span', { style: `--c:${colores.l}`, text: `Funding en ${nombre(f.l)} (largo)` }));
    const tip = el('div', { class: 'tip', hidden: true });
    caja.replaceChildren(leyenda, svg, tip);
    svg.addEventListener('pointermove', (ev) => {
      const r = svg.getBoundingClientRect();
      const px = (ev.clientX - r.left) * (ancho / r.width);
      const i = Math.max(0, Math.min(dif.length - 1, Math.round((px - m.l) / iw * (dif.length - 1))));
      guia.setAttribute('x1', x(i)); guia.setAttribute('x2', x(i)); guia.setAttribute('stroke-opacity', 0.4);
      const fecha = new Date((desde + i) * 3600000);
      tip.replaceChildren(
        el('div', { text: `${fecha.toLocaleString('es-AR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })}` }),
        el('div', { text: `Diferencia: ${pct(dif[i], 1)}` }),
        el('div', { class: 'tenue', text: `${nombre(f.c)}: ${pct(sc[i], 1)} · ${nombre(f.l)}: ${pct(sl[i], 1)}` }));
      tip.hidden = false;
      const cajaR = caja.getBoundingClientRect();
      const left = ev.clientX - cajaR.left + 12;
      tip.style.left = Math.min(left, cajaR.width - tip.offsetWidth - 4) + 'px';
      tip.style.top = (ev.clientY - cajaR.top - 10) + 'px';
    });
    svg.addEventListener('pointerleave', () => { tip.hidden = true; guia.setAttribute('stroke-opacity', 0); });
  }
  function marcarRango() {
    for (const b of document.querySelectorAll('.rango button')) b.setAttribute('aria-pressed', String(+b.dataset.dias === est.rangoDias));
  }
  function niceStep(raw) {
    const exp = Math.pow(10, Math.floor(Math.log10(Math.abs(raw) || 1)));
    const f = raw / exp;
    return (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * exp;
  }

  // ---------------- exchanges ----------------
  function dibujarChips() {
    const caja = $('#chips-exchanges');
    caja.replaceChildren(el('span', { class: 'nota', text: 'Exchanges:' }));
    for (const [clave, e] of Object.entries(est.datos.exchanges)) {
      const b = el('button', {
        type: 'button', class: 'chip' + (e.ok ? '' : ' caido'),
        'aria-pressed': String(!est.excluidos.has(clave)),
        title: e.ok ? `${e.mercados} mercados` : `Sin datos: ${e.error || 'error'}`,
        text: e.nombre,
        onclick: () => {
          if (est.excluidos.has(clave)) est.excluidos.delete(clave); else est.excluidos.add(clave);
          guardarLocal('ah_excluidos', [...est.excluidos]);
          dibujarChips(); dibujarTabla();
        },
      });
      caja.append(b);
    }
  }
  function dibujarPanelEx() {
    const t = $('#tabla-ex');
    t.replaceChildren(el('tr', {}, el('th', { text: 'Exchange' }), el('th', { text: 'Estado' }), el('th', { class: 'n', text: 'Mercados' }), el('th', { text: 'Último dato bueno' }), el('th', { text: 'Comisión taker (%)' })));
    for (const [clave, e] of Object.entries(est.datos.exchanges)) {
      const input = el('input', { type: 'number', step: '0.001', min: '0', max: '1', value: (comision(clave) * 100).toFixed(4).replace(/0+$/, '').replace(/\.$/, '') });
      input.addEventListener('change', () => {
        const v = parseFloat(input.value);
        if (isFinite(v) && v >= 0) { est.comisiones[clave] = v / 100; } else { delete est.comisiones[clave]; }
        guardarLocal('ah_comisiones', est.comisiones);
        dibujarTabla();
        if (est.sel) dibujarCostos(derivar(est.sel, filtros().monto, filtros().plazo));
      });
      t.append(el('tr', {},
        el('td', {}, e.nombre, el('span', { class: 'etiqueta', text: e.tipo })),
        el('td', { class: e.ok ? 'ok' : 'error', text: e.ok ? 'Funcionando' : `Sin datos: ${e.error || 'error desconocido'}` }),
        el('td', { class: 'n', text: e.mercados ? String(e.mercados) : '—' }),
        el('td', { text: hace(e.ultimo_ok) }),
        el('td', {}, input)));
    }
    for (const [clave, motivo] of Object.entries(est.datos.pendientes || {})) {
      t.append(el('tr', {}, el('td', { text: clave }), el('td', { class: 'tenue', text: `No incluido: ${motivo}` }), el('td'), el('td'), el('td')));
    }
  }
  function dibujarEstadoGlobal() {
    const d = est.datos;
    const ok = Object.values(d.exchanges).filter((e) => e.ok).length;
    const total = Object.keys(d.exchanges).length;
    const min = (Date.now() - d.generado) / 60000;
    const caja = $('#estado-global');
    caja.classList.toggle('viejo', min > VIEJO_MIN);
    caja.textContent = min > VIEJO_MIN
      ? `Datos de ${hace(d.generado)}: la actualización automática puede estar detenida.`
      : `Actualizado ${hace(d.generado)} · ${ok} de ${total} exchanges con datos`;
  }

  // ---------------- arranque ----------------
  function eventos() {
    for (const id of ['#f-monto', '#f-plazo', '#f-vol', '#f-estab', '#f-solodex']) {
      $(id).addEventListener('change', () => { guardarLocal('ah_filtros', leerFiltrosGuardables()); dibujarTabla(); if (est.sel) refrescarDetalle(); });
    }
    $('#f-buscar').addEventListener('input', dibujarTabla);
    $('#f-monto').addEventListener('change', () => {
      const otro = $('#f-monto').value === 'otro';
      $('#f-monto-otro').hidden = !otro;
      if (otro) $('#f-monto-otro').focus();
    });
    $('#f-monto-otro').addEventListener('input', () => { guardarLocal('ah_filtros', leerFiltrosGuardables()); dibujarTabla(); if (est.sel) refrescarDetalle(); });
    for (const b of document.querySelectorAll('.rango button')) {
      b.addEventListener('click', () => {
        est.rangoDias = +b.dataset.dias;
        guardarLocal('ah_rango', est.rangoDias);
        marcarRango();
        if (est.grafico && !$('#detalle').hidden) dibujarGrafico(...est.grafico);
      });
    }
    for (const th of document.querySelectorAll('#tabla th[data-orden]')) {
      th.addEventListener('click', () => {
        const col = th.dataset.orden;
        est.orden = { col, asc: est.orden.col === col ? !est.orden.asc : col === 'm' || col === 'costo' || col === 'horas' };
        dibujarTabla();
      });
    }
    $('#det-cerrar').addEventListener('click', () => { $('#detalle').hidden = true; est.sel = null; dibujarTabla(); });
  }
  function refrescarDetalle() {
    const F = filtros();
    const f = derivar(est.sel, F.monto, F.plazo);
    est.sel = f;
    dibujarCostos(f);
  }
  function leerFiltrosGuardables() {
    return { monto: $('#f-monto').value, montoOtro: $('#f-monto-otro').value, plazo: $('#f-plazo').value, vol: $('#f-vol').value, estab: $('#f-estab').value, soloDex: $('#f-solodex').checked };
  }
  function aplicarFiltrosGuardados() {
    const g = leerLocal('ah_filtros', null);
    if (!g) return;
    for (const [id, k] of [['#f-monto', 'monto'], ['#f-plazo', 'plazo'], ['#f-vol', 'vol'], ['#f-estab', 'estab']]) {
      if (g[k] !== undefined && [...$(id).options].some((o) => o.value === String(g[k]))) $(id).value = g[k];
    }
    $('#f-solodex').checked = !!g.soloDex;
    if (g.montoOtro) $('#f-monto-otro').value = g.montoOtro;
    $('#f-monto-otro').hidden = $('#f-monto').value !== 'otro';
  }

  function iniciarTema() {
    const botones = document.querySelectorAll('.tema button');
    const actual = () => document.documentElement.dataset.tema || 'auto';
    const marcar = () => botones.forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.tema === actual())));
    botones.forEach((b) => b.addEventListener('click', () => {
      const t = b.dataset.tema;
      if (t === 'auto') delete document.documentElement.dataset.tema; else document.documentElement.dataset.tema = t;
      try { if (t === 'auto') localStorage.removeItem('ah_tema'); else localStorage.setItem('ah_tema', t); } catch { /* sin almacenamiento */ }
      marcar();
    }));
    marcar();
  }

  function iniciarDonaciones() {
    const lista = (window.AH_DONACIONES || []).filter((d) => d && typeof d.direccion === 'string' && d.direccion.trim());
    if (!lista.length) return;
    const caja = $('#donar-lista');
    for (const d of lista) {
      const dir = d.direccion.trim();
      const boton = el('button', { type: 'button', class: 'copiar', text: 'Copiar' });
      boton.addEventListener('click', async () => {
        try { await navigator.clipboard.writeText(dir); boton.textContent = 'Copiada'; boton.classList.add('hecho'); }
        catch { boton.textContent = 'Seleccioná y copiá a mano'; }
        setTimeout(() => { boton.textContent = 'Copiar'; boton.classList.remove('hecho'); }, 2500);
      });
      caja.append(el('div', { class: 'donacion' },
        el('span', { class: 'red', text: d.red || '' }),
        el('code', { text: dir }),
        boton,
        d.detalle ? el('span', { class: 'don-detalle', text: d.detalle }) : null));
    }
    $('#donar').hidden = false;
    $('#pie-donar').hidden = false;
  }

  async function iniciar() {
    iniciarTema();
    iniciarDonaciones();
    est.base = origenDatos();
    const repo = repoUrl();
    if (repo) $('#pie-repo').href = repo; else $('#pie-repo').removeAttribute('href');
    try {
      est.datos = await leerGz(`${est.base}/latest.json.gz`);
    } catch (e) {
      $('#estado-global').textContent = `No se pudieron leer los datos (${e.message}).`;
      $('#estado-global').classList.add('viejo');
      return;
    }
    const sel = $('#f-monto');
    for (const mto of est.datos.montos) sel.append(el('option', { value: mto, text: `${usd(mto)} USD` }));
    sel.append(el('option', { value: 'otro', text: 'Otro monto…' }));
    sel.value = String(est.datos.montos[0]);
    aplicarFiltrosGuardados();
    $('#pie-fuente').textContent = `Datos de las API públicas de cada exchange · ${new Date(est.datos.generado).toLocaleString('es-AR')}`;
    dibujarEstadoGlobal();
    dibujarChips();
    dibujarPanelEx();
    dibujarTabla();
    eventos();
    setInterval(dibujarEstadoGlobal, 60_000);
    let anchoPrevio = 0;
    new ResizeObserver(() => {
      const w = $('#det-grafico').clientWidth;
      if (est.grafico && !$('#detalle').hidden && Math.abs(w - anchoPrevio) > 20) { anchoPrevio = w; dibujarGrafico(...est.grafico); }
    }).observe($('#det-grafico'));
  }
  iniciar();
})();

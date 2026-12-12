'use strict';
/* Interfaz del diagnóstico: habla con el servidor local por /api/*. */

/* La clave de acceso viene en la dirección (#t=...) y cambia cada vez que se abre el programa. */
const claveDeLaDireccion = () => new URLSearchParams(location.hash.slice(1)).get('t') || '';
const TOKEN = claveDeLaDireccion() || sessionStorage.getItem('diag-token') || '';
if (TOKEN) sessionStorage.setItem('diag-token', TOKEN);
// Si en esta pestaña se pega la dirección nueva, el navegador no recarga la página (solo cambia lo que va
// después de #) y seguiría usando la clave vieja: se recarga para tomar la nueva.
window.addEventListener('hashchange', () => {
  const t = claveDeLaDireccion();
  if (t && t !== TOKEN) {
    sessionStorage.setItem('diag-token', t);
    location.reload();
  }
});
let sesionVieja = false;
const PESTANA = Math.random().toString(36).slice(2) + Date.now().toString(36);

const $ = (s) => document.querySelector(s);

function el(tag, attrs, ...hijos) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k === 'text') e.textContent = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? '' : v);
  }
  for (const h of hijos.flat()) {
    if (h === null || h === undefined || h === false) continue;
    e.append(h instanceof Node ? h : document.createTextNode(String(h)));
  }
  return e;
}

async function api(ruta, cuerpo) {
  const r = await fetch(ruta, {
    method: cuerpo ? 'POST' : 'GET',
    headers: { 'X-Token': TOKEN, 'Content-Type': 'application/json' },
    body: cuerpo ? JSON.stringify(cuerpo) : undefined,
    cache: 'no-store',
  });
  let j = {};
  try { j = await r.json(); } catch (e) { /* vacío */ }
  if (!r.ok) {
    if (r.status === 403 && j.clave_vieja) avisarSesionVieja();
    throw new Error(j.mensaje || j.error || ('El programa respondió con un error (código ' + r.status + '). Recarga la página con F5.'));
  }
  return j;
}

/* Pestaña que quedó de una vez anterior en que se abrió el programa: su clave ya no sirve. */
function avisarSesionVieja() {
  if (sesionVieja) return;
  sesionVieja = true;
  pintarAvisos(el('div', { class: 'aviso mal' },
    el('strong', { text: 'Esta pestaña es de una vez anterior en que abriste el programa' }),
    'Cada vez que se abre, el programa usa una clave nueva, y esta pestaña tiene la vieja. ' +
    'Ciérrala y usa la pestaña que se abrió al iniciar el programa. Si no la encuentras, pulsa Enter ' +
    'en la ventana negra del programa y se abrirá una nueva.'));
}

const clase = (s) => String(s || '').replace(/\s+/g, '-');

/* ------------------------------------------------------------------ estado global */
let info = null;
let preset = 'completo';
let logN = 0;
let ultT = 0;
let muestras = [];
let corriendo = false;
let inicioCorrida = null;
let resultadoMostrado = null;
let ultimoResultadoAuto = null;
let gpuPedido = null;
let fallosConexion = 0;
let soporteGPU = null;

const PRESETS = {
  rapido: { nombre: 'Rápido', sistema: true, superficie: 'rapida', bateria: true, cpu: 3, ram: 5, gpu: 3 },
  completo: { nombre: 'Completo', sistema: true, superficie: 'media', bateria: true, cpu: 10, ram: 15, gpu: 10 },
  sistema: { nombre: 'Solo sistema', sistema: true, superficie: 'no', bateria: true, cpu: 0, ram: 0, gpu: 0 },
};
const MIN_DEFECTO = { cpu: 10, ram: 15, gpu: 10 };

/* ------------------------------------------------------------------ avisos */
function pintarAvisos(extra) {
  const c = $('#avisos');
  c.replaceChildren();
  if (!TOKEN) {
    c.append(el('div', { class: 'aviso mal' }, el('strong', { text: 'Falta la clave de acceso.' }),
      'Abre el diagnóstico con INICIAR (Windows) o iniciar.sh / iniciar.command (Linux / Mac).'));
    return;
  }
  if (extra) c.append(extra);
  if (!info) return;
  if (info.aviso_interrupcion) {
    const a = info.aviso_interrupcion;
    c.append(el('div', { class: 'aviso ' + (a.reinicio ? 'mal' : '') },
      el('strong', { text: a.reinicio ? 'El diagnóstico anterior se cortó y el equipo se reinició' : 'El diagnóstico anterior no terminó' }),
      a.texto + ' ',
      el('a', { href: '#', onclick: (ev) => { ev.preventDefault(); verReporte(a.id); }, text: 'Ver ese resultado' })));
  }
  if (!info.admin) {
    c.append(el('div', { class: 'aviso' },
      el('strong', { text: 'Sin permisos de administrador' }),
      'La lectura de superficie de los discos, el SMART completo y parte de los registros del sistema no estarán disponibles. ' +
      'Cierra el programa y ábrelo de nuevo aceptando el permiso de administrador.'));
  }
}

/* ------------------------------------------------------------------ equipo */
function pintarEquipo() {
  $('#version').textContent = 'versión ' + info.version + ' · ' + ({ Windows: 'Windows', Darwin: 'macOS', Linux: 'Linux' }[info.so] || info.so);
  $('#equipo-nombre').textContent = info.equipo;
  $('#equipo-lineas').replaceChildren(...info.resumen.map((l) => el('li', { text: l })));
  $('#btn-contar').textContent = info.contar_desde_hoy ? 'Volver a contar 30 días' : 'Contar errores desde hoy';
  $('#contar-txt').textContent = 'Los errores del sistema se cuentan desde el ' + info.contar_desde +
    (info.contar_desde_hoy ? ' (lo pediste tú)' : ' (últimos 30 días)');
}

/* ------------------------------------------------------------------ pruebas */
function fila(id, texto, detalle, extra) {
  return el('div', { class: 'prueba' },
    el('label', { for: id },
      el('input', { type: 'checkbox', id }),
      el('span', {}, texto, detalle ? el('span', { class: 'det', text: ' — ' + detalle }) : null)),
    extra || null);
}

function campoMinutos(id, valor) {
  return el('span', { class: 'minutos' },
    el('input', { type: 'number', id: id + '-min', min: '1', max: '240', step: '1', value: String(valor), 'aria-label': 'Minutos' }), 'min');
}

function pintarPruebas() {
  const c = $('#lista-pruebas');
  c.replaceChildren();
  c.append(fila('p-sistema', 'Sistema operativo', 'pantallazos, apagados, errores de hardware y de disco'));
  for (const d of info.discos) {
    let det = d.descripcion;
    if (d.sistema) det += ' · tiene el sistema';
    if (d.es_programa) det += ' · es el pendrive con este programa';
    else if (d.usb) det += ' · USB (¿es un pendrive?)';
    c.append(fila('p-disco-' + d.id, 'Disco ' + d.numero + ': ' + det, 'salud SMART y lectura de superficie'));
  }
  if (info.discos.length) {
    const sel = el('select', { id: 'p-superficie', 'aria-label': 'Lectura de superficie' },
      ...info.superficies.map((s) => el('option', { value: s.id, text: s.nombre })));
    c.append(el('div', { class: 'sub-opcion' }, el('label', { for: 'p-superficie', text: 'Lectura de superficie:' }), sel));
    if (!info.admin) c.append(el('div', { class: 'advert', text: 'Sin permisos de administrador no se puede leer la superficie: solo se revisará la salud que informe el sistema.' }));
    if (!info.smartctl) c.append(el('div', { class: 'sub-opcion nota', text: 'Para el SMART completo instala smartmontools (ver el README). Sin él se usa lo que informa el sistema.' }));
  }
  if (info.bateria) c.append(fila('p-bateria', 'Batería', 'capacidad actual frente a la original y ciclos'));
  c.append(fila('p-cpu', 'Procesador al 100 % con cálculos verificados', info.cpu_hilos ? info.cpu_hilos + ' hilos' : '', campoMinutos('p-cpu', 10)));
  c.append(fila('p-ram', 'Memoria RAM con patrones', 'toda la memoria libre', campoMinutos('p-ram', 15)));
  c.append(fila('p-gpu', 'Placa de video: memoria y cálculos verificados', 'se hace en esta ventana', campoMinutos('p-gpu', 10)));
  c.append(el('div', { class: 'sub-opcion nota', id: 'gpu-soporte' }, 'Comprobando qué permite este navegador…'));
  c.addEventListener('change', estimar);
  c.addEventListener('input', estimar);
  aplicarPreset(preset);
  revisarSoporteGPU();
}

async function revisarSoporteGPU() {
  try {
    soporteGPU = await window.PruebaGPU.soporte();
  } catch (e) {
    soporteGPU = { webgpu: [], webgl2: null };
  }
  const n = $('#gpu-soporte');
  if (!n) return;
  const partes = [];
  for (const a of soporteGPU.webgpu) partes.push('WebGPU: ' + a.nombre + (a.software ? ' (por software)' : ''));
  if (soporteGPU.webgl2) partes.push('WebGL2: ' + soporteGPU.webgl2.nombre + (soporteGPU.webgl2.software ? ' (por software)' : ''));
  if (!partes.length) {
    n.className = 'advert';
    n.textContent = 'Este navegador no permite usar la placa de video (sin WebGPU ni WebGL2): la prueba de video quedará como NO EVALUADO. Prueba con Chrome, Edge o Firefox actualizados.';
  } else {
    n.className = 'sub-opcion nota';
    n.textContent = 'Se probará con ' + partes.join(' · ');
  }
}

function marcar(id, v) { const e = document.getElementById(id); if (e) e.checked = !!v; }

function aplicarPreset(nombre) {
  preset = nombre;
  const p = PRESETS[nombre];
  document.querySelectorAll('.preset').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.preset === nombre)));
  marcar('p-sistema', p.sistema);
  for (const d of info.discos) marcar('p-disco-' + d.id, !d.usb);
  const sel = $('#p-superficie');
  if (sel) sel.value = p.superficie;
  marcar('p-bateria', p.bateria);
  for (const k of ['cpu', 'ram', 'gpu']) {
    marcar('p-' + k, p[k] > 0);
    $('#p-' + k + '-min').value = String(p[k] || MIN_DEFECTO[k]);
  }
  estimar();
}

function leerMin(k) {
  const cb = document.getElementById('p-' + k);
  if (!cb || !cb.checked) return 0;
  const v = parseFloat($('#p-' + k + '-min').value);
  return isFinite(v) && v > 0 ? Math.min(240, v) : 0;
}

function opciones() {
  const discos = info.discos.filter((d) => document.getElementById('p-disco-' + d.id)?.checked).map((d) => d.id);
  return {
    nombre_preset: PRESETS[preset] ? PRESETS[preset].nombre : 'Personalizada',
    sistema: $('#p-sistema').checked,
    discos,
    superficie: $('#p-superficie') ? $('#p-superficie').value : 'no',
    bateria: !!document.getElementById('p-bateria')?.checked,
    cpu: leerMin('cpu'),
    ram: leerMin('ram'),
    gpu: leerMin('gpu'),
  };
}

function estimar() {
  if (!info) return;
  const o = opciones();
  let m = o.cpu + o.ram + o.gpu;
  if (o.sistema) m += 0.5;
  const sup = { rapida: 1, media: 3, completa: 0, no: 0.1 }[o.superficie] ?? 1;
  m += o.discos.length * sup;
  let txt = 'Duración estimada: ~' + Math.max(1, Math.round(m)) + ' min';
  if (o.superficie === 'completa' && o.discos.length) txt += ' + la lectura completa de los discos (puede tardar horas en discos grandes)';
  $('#estimado').textContent = txt;
  // si el usuario cambia algo a mano, el preset deja de estar marcado
  const p = PRESETS[preset];
  if (p && (o.cpu !== p.cpu || o.ram !== p.ram || o.gpu !== p.gpu || o.superficie !== p.superficie)) {
    document.querySelectorAll('.preset').forEach((b) => b.setAttribute('aria-pressed', 'false'));
    preset = 'personalizada';
  }
}

async function empezar() {
  const o = opciones();
  $('#btn-empezar').disabled = true;
  try {
    await api('/api/iniciar', { opciones: o });
    muestras = [];
    ultT = 0;
    inicioCorrida = Date.now() / 1000 - 1;
    resultadoMostrado = null;
    $('#tarjeta-resultado').classList.add('oculto');
    $('#registro').textContent = '';
    corriendo = true;
    $('#tarjeta-curso').classList.remove('oculto');
    $('#tarjeta-pruebas').classList.add('oculto');
    $('#tarjeta-curso').scrollIntoView({ behavior: 'smooth', block: 'start' });
  } catch (e) {
    alert('No se pudo empezar: ' + e.message);
  } finally {
    $('#btn-empezar').disabled = false;
  }
}

/* ------------------------------------------------------------------ en curso */
const ICONO = { PASA: ['hecho', '✓'], FALLA: ['mal', '✕'], ADVERTENCIA: ['aviso', '!'], 'NO EVALUADO': ['gris', '–'] };

function pintarPasos(e) {
  const ol = $('#pasos');
  ol.replaceChildren(...e.pasos.map((p) => {
    let cls = 'icono', sim = '', etiqueta = '';
    if (p.estado === 'hecho') {
      const [c, s] = ICONO[p.resultado] || ['gris', '–'];
      cls += ' ' + c; sim = s; etiqueta = p.resultado;
    } else if (p.estado === 'en_curso') { cls += ' en_curso'; etiqueta = 'en curso'; }
    else etiqueta = 'pendiente';
    return el('li', {}, el('span', { class: cls, 'aria-hidden': 'true', text: sim }), el('span', { text: p.nombre }),
      el('span', { class: 'nota', text: p.estado === 'pendiente' ? '' : '· ' + etiqueta.toLowerCase() }));
  }));
  const pct = Math.round(100 * (e.progreso_total || 0));
  $('#progreso').style.width = pct + '%';
  $('.barra-progreso').setAttribute('aria-valuenow', String(pct));
  $('#estado-txt').textContent = e.texto || '';
}

/* ------------------------------------------------------------------ resultado */
function mostrarResultado(r) {
  resultadoMostrado = r.id;
  const t = $('#tarjeta-resultado');
  t.classList.remove('oculto');
  const frases = {
    'SIN FALLAS': 'No se encontraron fallas en lo que se probó.',
    'CON FALLAS': 'Se encontraron fallas: revisa el detalle de abajo.',
    'CON ADVERTENCIAS': 'No hay fallas graves, pero hay puntos a vigilar.',
    'INTERRUMPIDO': 'El diagnóstico se cortó antes de terminar.',
    'SIN DATOS': 'No se pudo evaluar ninguna prueba.',
  };
  $('#banda').className = 'banda ' + clase(r.veredicto);
  $('#banda').replaceChildren(
    el('div', { class: 'titulo', text: r.veredicto || '?' }),
    el('div', { text: (frases[r.veredicto] || '') + (r.estado_ejecucion === 'cancelado' ? ' (cancelado antes de terminar)' : '') }),
    el('div', { style: 'font-size:13px;opacity:.9', text: r.fecha + ' · duración ' + r.duracion + (r.equipo ? ' · ' + r.equipo : '') }),
    ...(r.nota ? [el('div', { style: 'margin-top:6px;font-weight:600', text: r.nota })] : []));
  $('#btn-pdf').href = '/reporte.pdf?id=' + encodeURIComponent(r.id) + '&t=' + encodeURIComponent(TOKEN);
  $('#btn-carpeta').onclick = () => abrirCarpeta(r.id);
  $('#resultados').replaceChildren(...r.pasos.map((p) => el('div', { class: 'resultado ' + clase(p.estado) },
    el('div', { class: 'cab' }, el('span', { class: 'etiqueta ' + clase(p.estado), text: p.estado }), p.nombre,
      el('span', { style: 'font-weight:400', text: ' — ' + p.resumen })),
    el('ul', {},
      ...(p.problemas || []).map((x) => el('li', { class: 'problema', text: '⚠ ' + x })),
      ...(p.detalles || []).map((x) => el('li', { text: x.trim() }))))));
}

async function verReporte(id) {
  try {
    const r = await api('/api/reporte?id=' + encodeURIComponent(id));
    mostrarResultado(r);
    $('#tarjeta-resultado').scrollIntoView({ behavior: 'smooth', block: 'start' });
  } catch (e) { alert(e.message); }
}

async function abrirCarpeta(id) {
  try {
    const r = await api('/api/abrir_carpeta', id ? { id } : {});
    if (!r.ok && r.ruta) alert('Los reportes están en:\n' + r.ruta);
  } catch (e) { alert(e.message); }
}

async function cargarHistorial() {
  try {
    const { reportes } = await api('/api/reportes');
    const c = $('#lista-historial');
    if (!reportes.length) { c.textContent = 'Todavía no hay diagnósticos guardados.'; return; }
    c.className = '';
    c.replaceChildren(el('table', { class: 'historial' },
      el('thead', {}, el('tr', {}, el('th', { text: 'Fecha' }), el('th', { text: 'Tipo' }), el('th', { text: 'Duración' }),
        el('th', { text: 'Resultado' }), el('th', { text: '' }))),
      el('tbody', {}, ...reportes.map((r) => el('tr', {},
        el('td', { text: r.fecha }), el('td', { text: r.tipo }), el('td', { text: r.duracion }),
        el('td', {}, el('span', { class: 'etiqueta ' + clase(r.veredicto), text: r.veredicto })),
        el('td', {},
          el('a', { href: '#', onclick: (ev) => { ev.preventDefault(); verReporte(r.id); }, text: 'Ver' }),
          r.pdf ? ' · ' : '',
          r.pdf ? el('a', { href: '/reporte.pdf?id=' + encodeURIComponent(r.id) + '&t=' + encodeURIComponent(TOKEN), target: '_blank', rel: 'noopener', text: 'PDF' }) : null))))));
  } catch (e) { /* se reintenta en el próximo ciclo */ }
}

/* ------------------------------------------------------------------ reparar */
function pintarReparar() {
  const t = $('#tarjeta-reparar');
  if (!info.reparar.length) { t.classList.add('oculto'); return; }
  t.classList.remove('oculto');
  $('#lista-reparar').replaceChildren(...info.reparar.map((a) => el('div', { class: 'accion-reparar' },
    el('div', {}, el('div', { text: a.nombre }), el('div', { class: 'nota', text: a.detalle })),
    el('button', { type: 'button', class: 'btn-reparar', onclick: () => reparar(a), text: 'Ejecutar' }))));
}

async function reparar(a) {
  if (!confirm('¿Ejecutar «' + a.nombre + '»?\nPuede tardar varios minutos. El avance se verá en el registro.')) return;
  try {
    await api('/api/reparar', { accion: a.id });
    $('#tarjeta-registro').scrollIntoView({ behavior: 'smooth' });
  } catch (e) { alert(e.message); }
}

/* ------------------------------------------------------------------ gráficos */
const SERIES = {
  temp: { titulo: 'Temperatura (°C)', unidad: '°C', claves: [['cpu_temp', 'Procesador', '--serie-1'], ['gpu_temp', 'Placa de video', '--serie-2']] },
  uso: { titulo: 'Uso (%)', unidad: '%', claves: [['cpu_uso', 'Procesador', '--serie-1'], ['gpu_uso', 'Placa de video', '--serie-2']] },
};
const NS = 'http://www.w3.org/2000/svg';
function svg(tag, attrs) { const e = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v); return e; }
function hora(t) { return new Date(t * 1000).toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit', second: '2-digit' }); }

function pintarGraficos() {
  const cont = $('#graficos');
  const ahora = muestras.length ? muestras[muestras.length - 1].t : Date.now() / 1000;
  const t0 = (inicioCorrida && (corriendo || resultadoMostrado)) ? inicioCorrida : ahora - 600;
  const datos = muestras.filter((m) => m.t >= t0);
  const nodos = [];
  for (const [id, cfg] of Object.entries(SERIES)) {
    const activas = cfg.claves.filter(([k]) => datos.some((m) => m[k] !== null && m[k] !== undefined));
    if (!activas.length) {
      if (id === 'temp') nodos.push(el('div', { class: 'nota', style: 'margin-bottom:8px', text: 'Temperaturas: este equipo no las informa al sistema' + (info && info.so === 'Windows' ? ' (en Windows puedes abrir LibreHardwareMonitor mientras corre el diagnóstico para verlas aquí).' : '.') }));
      continue;
    }
    nodos.push(grafico(id, cfg, activas, datos, t0, Math.max(ahora, t0 + 60)));
  }
  cont.replaceChildren(...nodos);
  const a = muestras[muestras.length - 1] || {};
  const partes = [];
  if (a.cpu_uso != null) partes.push('uso ' + Math.round(a.cpu_uso) + ' %');
  if (a.cpu_mhz) partes.push(a.cpu_mhz + ' MHz');
  if (a.cpu_temp != null) partes.push('CPU ' + Math.round(a.cpu_temp) + ' °C');
  if (a.gpu_temp != null) partes.push('GPU ' + Math.round(a.gpu_temp) + ' °C');
  if (a.gpu_uso != null) partes.push('uso GPU ' + Math.round(a.gpu_uso) + ' %');
  $('#ahora').textContent = partes.length ? 'Ahora: ' + partes.join(' · ') : '';
}

function grafico(id, cfg, activas, datos, t0, t1) {
  const W = 1000, H = 150, IZQ = 34, DER = 8, ARR = 6, ABA = 20;
  let yMax = 100;
  for (const [k] of activas) for (const m of datos) if (m[k] > yMax) yMax = Math.ceil(m[k] / 20) * 20;
  const x = (t) => IZQ + (W - IZQ - DER) * (t - t0) / Math.max(1, t1 - t0);
  const y = (v) => ARR + (H - ARR - ABA) * (1 - Math.min(v, yMax) / yMax);
  const s = svg('svg', { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: 'none', role: 'img', 'aria-label': cfg.titulo });
  for (let i = 0; i <= 4; i++) {
    const v = yMax * i / 4, yy = y(v);
    s.append(svg('line', { x1: IZQ, x2: W - DER, y1: yy, y2: yy, class: i ? 'rejilla' : 'eje', 'vector-effect': 'non-scaling-stroke' }));
  }
  const estilo = getComputedStyle(document.documentElement);
  for (const [k, , varColor] of activas) {
    let d = '', abierto = false;
    for (const m of datos) {
      const v = m[k];
      if (v === null || v === undefined) { abierto = false; continue; }
      d += (abierto ? 'L' : 'M') + x(m.t).toFixed(1) + ' ' + y(v).toFixed(1);
      abierto = true;
    }
    s.append(svg('path', { d, class: 'linea', stroke: estilo.getPropertyValue(varColor).trim(), 'vector-effect': 'non-scaling-stroke' }));
  }
  const cruz = svg('line', { y1: ARR, y2: H - ABA, class: 'cruz', visibility: 'hidden', 'vector-effect': 'non-scaling-stroke' });
  s.append(cruz);
  const cont = el('div', { class: 'grafico' });
  const etiquetasY = el('div', { style: 'position:absolute;left:0;top:28px;height:124px;display:flex;flex-direction:column;justify-content:space-between;font-size:11px;color:var(--texto-2);pointer-events:none' },
    ...[4, 2, 0].map((i) => el('span', { text: String(Math.round(yMax * i / 4)) })));
  const cab = el('div', { class: 'cab' }, el('b', { text: cfg.titulo }),
    ...activas.map(([, nombre, varColor]) => el('span', { class: 'leyenda' }, el('i', { style: 'border-color:' + estilo.getPropertyValue(varColor).trim() }), nombre)),
    el('span', { class: 'nota', style: 'margin-left:auto', text: hora(t0) + ' → ' + hora(t1) }));
  const tip = el('div', { class: 'tooltip oculto' });
  cont.append(cab, etiquetasY, s, tip);
  s.addEventListener('mousemove', (ev) => {
    const r = s.getBoundingClientRect();
    const fx = (ev.clientX - r.left) / r.width * W;
    const t = t0 + (fx - IZQ) / (W - IZQ - DER) * (t1 - t0);
    let mejor = null, dist = Infinity;
    for (const m of datos) { const dd = Math.abs(m.t - t); if (dd < dist) { dist = dd; mejor = m; } }
    if (!mejor) return;
    cruz.setAttribute('x1', x(mejor.t)); cruz.setAttribute('x2', x(mejor.t)); cruz.setAttribute('visibility', 'visible');
    tip.replaceChildren(el('div', { class: 'nota', text: hora(mejor.t) }),
      ...activas.map(([k, nombre, varColor]) => el('div', {}, el('i', { style: 'border-color:' + estilo.getPropertyValue(varColor).trim() }),
        nombre + ': ' + (mejor[k] == null ? '—' : Math.round(mejor[k]) + ' ' + cfg.unidad))));
    tip.classList.remove('oculto');
    const px = (x(mejor.t) / W) * r.width;
    tip.style.left = Math.min(r.width - 170, Math.max(0, px + 12)) + 'px';
    tip.style.top = '30px';
  });
  s.addEventListener('mouseleave', () => { cruz.setAttribute('visibility', 'hidden'); tip.classList.add('oculto'); });
  return cont;
}

/* ------------------------------------------------------------------ placa de video */
async function correrGPU(pedido) {
  gpuPedido = pedido.id;
  let rec;
  try { rec = await api('/api/gpu/reclamar', { id: pedido.id, pestana: PESTANA }); } catch (e) { return; }
  if (!rec.ok) return;   // otra pestaña ya la está haciendo
  const tarjeta = $('#tarjeta-gpu');
  tarjeta.classList.remove('oculto');
  tarjeta.scrollIntoView({ behavior: 'smooth', block: 'start' });
  let ultEnvio = 0;
  const avance = (texto, frac, log) => {
    $('#gpu-txt').textContent = texto;
    const ahora = Date.now();
    if (log || ahora - ultEnvio > 1500) {
      ultEnvio = ahora;
      api('/api/gpu/avance', { id: pedido.id, pestana: PESTANA, texto, frac, log: log || null }).catch(() => {});
    }
  };
  let resultados;
  try {
    resultados = await window.PruebaGPU.correr(rec.pedido.segundos, $('#lienzo-gpu'), avance);
  } catch (e) {
    resultados = [{ titulo: 'GPU', estado: 'NO EVALUADO', resumen: 'Error al preparar la prueba: ' + e.message, detalles: [], problemas: [] }];
  }
  try { await api('/api/gpu/resultado', { id: pedido.id, pestana: PESTANA, resultados }); } catch (e) { /* el servidor lo marcará */ }
  tarjeta.classList.add('oculto');
  $('#lienzo-gpu').replaceChildren();
}

/* ------------------------------------------------------------------ ciclo de actualización */
function agregarRegistro(lineas) {
  if (!lineas.length) return;
  const pre = $('#registro');
  const abajo = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 20;
  pre.textContent += lineas.join('\n') + '\n';
  if (pre.textContent.length > 300000) pre.textContent = pre.textContent.slice(-200000);
  if (abajo) pre.scrollTop = pre.scrollHeight;
}

function procesarEstado(e) {
  if (e.registro_n < logN) { logN = 0; $('#registro').textContent = ''; }
  agregarRegistro(e.registro || []);
  logN = e.registro_n;
  if (e.sensores && e.sensores.length) {
    muestras.push(...e.sensores.filter((m) => m.t > ultT));
    ultT = muestras[muestras.length - 1].t;
    if (muestras.length > 6000) muestras = muestras.slice(-5000);
  }
  const antes = corriendo;
  corriendo = e.corriendo;
  if (corriendo) {
    if (!inicioCorrida) inicioCorrida = ultT - 4;
    $('#tarjeta-curso').classList.remove('oculto');
    $('#tarjeta-pruebas').classList.add('oculto');
    pintarPasos(e);
  } else {
    $('#tarjeta-curso').classList.add('oculto');
    $('#tarjeta-pruebas').classList.remove('oculto');
  }
  if (e.gpu && e.gpu.id !== gpuPedido) correrGPU(e.gpu);
  if (e.resultado && e.resultado.id !== ultimoResultadoAuto && !corriendo) {
    ultimoResultadoAuto = e.resultado.id;
    mostrarResultado(e.resultado);
    if (antes) $('#tarjeta-resultado').scrollIntoView({ behavior: 'smooth', block: 'start' });
    cargarHistorial();
  }
  document.querySelectorAll('.btn-reparar').forEach((b) => { b.disabled = !!(e.reparando || corriendo); });
  pintarGraficos();
}

async function ciclo() {
  if (sesionVieja) return;
  try {
    const e = await api('/api/estado?log=' + logN + '&t=' + ultT);
    if (fallosConexion >= 3) pintarAvisos();
    fallosConexion = 0;
    procesarEstado(e);
  } catch (err) {
    fallosConexion++;
    if (fallosConexion === 3 && !sesionVieja) {
      pintarAvisos(el('div', { class: 'aviso mal' }, el('strong', { text: 'Se perdió la conexión con el programa' }),
        '¿Se cerró la ventana del programa (consola / terminal)? Vuelve a abrir el diagnóstico.'));
    }
  }
  if (!sesionVieja) setTimeout(ciclo, corriendo ? 1000 : 2500);
}

/* ------------------------------------------------------------------ arranque */
async function arrancar() {
  pintarAvisos();
  if (!TOKEN) return;
  document.querySelectorAll('.preset').forEach((b) => b.addEventListener('click', () => aplicarPreset(b.dataset.preset)));
  $('#btn-empezar').addEventListener('click', empezar);
  $('#btn-cancelar').addEventListener('click', async () => {
    if (confirm('¿Cancelar el diagnóstico? Se guardará lo que se alcanzó a probar.')) await api('/api/cancelar', {}).catch(() => {});
  });
  $('#btn-nuevo').addEventListener('click', () => {
    $('#tarjeta-resultado').classList.add('oculto');
    inicioCorrida = null; resultadoMostrado = null;
    $('#tarjeta-pruebas').scrollIntoView({ behavior: 'smooth', block: 'start' });
  });
  $('#btn-carpeta-todos').addEventListener('click', () => abrirCarpeta(null));
  $('#btn-releer').addEventListener('click', async () => {
    $('#btn-releer').disabled = true;
    try { info = await api('/api/releer', {}); pintarEquipo(); pintarPruebas(); } catch (e) { alert(e.message); }
    $('#btn-releer').disabled = false;
  });
  $('#btn-contar').addEventListener('click', async () => {
    try { info = await api('/api/contar_desde', { accion: info.contar_desde_hoy ? '30dias' : 'hoy' }); pintarEquipo(); } catch (e) { alert(e.message); }
  });
  $('#btn-salir').addEventListener('click', async () => {
    const msg = corriendo ? 'Hay un diagnóstico en curso: se cancelará. ¿Salir?' : '¿Cerrar el programa de diagnóstico?';
    if (!confirm(msg)) return;
    await api('/api/salir', {}).catch(() => {});
    document.body.replaceChildren(el('main', {}, el('section', { class: 'tarjeta' }, el('h2', { text: 'Programa cerrado' }),
      el('p', { text: 'Ya puedes cerrar esta pestaña. Los reportes quedaron guardados en la carpeta «reportes».' }))));
  });
  try {
    info = await api('/api/info');
  } catch (e) {
    if (!sesionVieja) {
      pintarAvisos(el('div', { class: 'aviso mal' }, el('strong', { text: 'No se pudo conectar con el programa' }),
        e.message === 'Failed to fetch' ? '¿Está abierta la ventana negra del programa? Si la cerraste, ábrelo de nuevo.' : e.message));
    }
    return;
  }
  pintarEquipo();
  pintarPruebas();
  pintarAvisos();
  pintarReparar();
  cargarHistorial();
  // Si al abrir ya hay un resultado del último diagnóstico de esta sesión, se muestra
  ciclo();
}

arrancar();

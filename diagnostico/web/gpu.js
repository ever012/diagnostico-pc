'use strict';
/*
 * Prueba de la placa de video, hecha en el navegador:
 *  - WebGPU (Vulkan / Direct3D 12 / Metal según el sistema) y WebGL2 (OpenGL / Direct3D 11).
 *  - Memoria de video: se llenan ~512 MB con patrones distintos en cada pasada y se verifican en la GPU.
 *  - Cálculo: miles de hilos hacen cálculos enteros exactos; cada lote se hace dos veces y se compara,
 *    y una muestra se recalcula en el procesador para confirmar que la GPU calcula bien.
 *  - Carga visible: una animación en pantalla mientras se verifica (sirve para ver artefactos).
 */
(function () {
  const MB = 1024 * 1024;
  const SOFTWARE = /swiftshader|llvmpipe|softpipe|software|basic render|microsoft basic/i;

  const espera = (ms) => new Promise((r) => setTimeout(r, ms));
  const dbg = (...a) => { if (window.PruebaGPU && window.PruebaGPU.depurar) console.log('[gpu]', ...a); };
  const miles = (n) => Math.round(n).toLocaleString('es');
  const pl = (n, uno, varios) => miles(n) + ' ' + (Math.round(n) === 1 ? uno : varios);
  const semillaNueva = () => (Math.random() * 4294967296) >>> 0;

  function conTiempo(promesa, ms, msg) {
    let t;
    return Promise.race([promesa, new Promise((_, rej) => { t = setTimeout(() => rej(new Error(msg || 'tiempo agotado')), ms); })])
      .finally(() => clearTimeout(t));
  }

  /* El mismo cálculo que hacen los shaders, en el procesador (enteros de 32 bits exactos). */
  function calcCPU(i, semilla, iter) {
    let x = (Math.imul(i, 0x9E3779B9) ^ semilla) >>> 0;
    let y = (x ^ 0x12345678) >>> 0;
    for (let k = 0; k < iter; k++) {
      x = (Math.imul(x, 1664525) + 1013904223) >>> 0;
      y = (y ^ (y << 13)) >>> 0;
      y = (y ^ (y >>> 17)) >>> 0;
      y = (y ^ (y << 5)) >>> 0;
      x = (x ^ ((y >>> 7) | (y << 25))) >>> 0;
      y = (y + Math.imul(x, 747796405)) >>> 0;
    }
    return (x ^ y) >>> 0;
  }

  function limpiarNombre(n) {
    return String(n || '').replace(/\(0x[0-9a-f]+\)/ig, '').replace(/Direct3D1\d.*$/i, '').replace(/\s+/g, ' ').trim();
  }

  async function infoAdaptador(adapter) {
    let i = adapter.info;
    if (!i && adapter.requestAdapterInfo) { try { i = await adapter.requestAdapterInfo(); } catch (e) { /* */ } }
    i = i || {};
    const nombre = limpiarNombre(i.description || [i.vendor, i.architecture].filter(Boolean).join(' ')) || 'GPU predeterminada';
    return {
      nombre,
      clave: [i.vendor, i.architecture, i.device, i.description].join('|'),
      software: !!(adapter.isFallbackAdapter || i.isFallbackAdapter) || SOFTWARE.test(nombre),
    };
  }

  function nombreWebGL(gl) {
    const ext = gl.getExtension('WEBGL_debug_renderer_info');
    let r = ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER);
    const m = /^ANGLE \((.*)\)$/.exec(r || '');
    if (m) { const p = m[1].split(', '); if (p.length >= 2) r = p[1]; }
    return limpiarNombre(r) || 'GPU predeterminada';
  }

  async function soporte() {
    const res = { webgpu: [], webgl2: null };
    if (navigator.gpu) {
      try {
        const hp = await navigator.gpu.requestAdapter({ powerPreference: 'high-performance' });
        if (hp) res.webgpu.push(Object.assign(await infoAdaptador(hp), { pref: 'high-performance' }));
        const lp = await navigator.gpu.requestAdapter({ powerPreference: 'low-power' });
        if (lp) {
          const i = await infoAdaptador(lp);
          if (!res.webgpu.some((x) => x.clave === i.clave)) res.webgpu.push(Object.assign(i, { pref: 'low-power' }));
        }
      } catch (e) { /* sin WebGPU */ }
    }
    try {
      const c = document.createElement('canvas');
      const gl = c.getContext('webgl2');
      if (gl) {
        const n = nombreWebGL(gl);
        res.webgl2 = { nombre: n, software: SOFTWARE.test(n) };
        const lc = gl.getExtension('WEBGL_lose_context');
        if (lc) lc.loseContext();
      }
    } catch (e) { /* sin WebGL2 */ }
    return res;
  }

  function resultado(titulo, errMem, errRep, errCpu, perdido, extra) {
    if (extra.interno && !errMem && !errRep && !errCpu) {
      return { titulo, estado: 'NO EVALUADO', resumen: 'No se pudo completar la prueba (' + extra.interno + ')', detalles: extra.detalles, problemas: [] };
    }
    const problemas = [];
    if (perdido) problemas.push(perdido);
    if (errMem) problemas.push(miles(errMem) + ' errores en la memoria de video');
    if (errRep) problemas.push(miles(errRep) + ' resultados distintos al repetir el mismo cálculo');
    if (errCpu) problemas.push(miles(errCpu) + ' resultados distintos a los del procesador');
    let estado = 'PASA';
    let resumen = 'Sin errores en la memoria de video ni en los cálculos (' + pl(extra.pasadas, 'pasada', 'pasadas') + ')';
    if (problemas.length) { estado = 'FALLA'; resumen = problemas.slice(0, 2).join('; '); }
    else if (!extra.pasadas && !extra.lotes) { estado = 'NO EVALUADO'; resumen = 'No se llegó a completar ninguna pasada'; }
    return { titulo, estado, resumen, detalles: extra.detalles, problemas };
  }

  /* =================================================================== WebGPU */
  const WGSL_MEM = `
struct P { semilla: u32, n: u32, modo: u32, base: u32 };
@group(0) @binding(0) var<storage, read_write> datos: array<u32>;
@group(0) @binding(1) var<storage, read_write> errs: array<atomic<u32>, 4>;
@group(0) @binding(2) var<uniform> p: P;
fn mezcla(v: u32) -> u32 {
  var x = v;
  x = x ^ (x >> 16u); x = x * 0x7feb352du; x = x ^ (x >> 15u); x = x * 0x846ca68bu; x = x ^ (x >> 16u);
  return x;
}
fn patron(i: u32) -> u32 {
  let g = i + p.base;
  if (p.modo == 0u) { return mezcla(g ^ p.semilla); }
  if (p.modo == 1u) { return ~mezcla(g ^ p.semilla); }
  if (p.modo == 2u) { return select(0x55555555u, 0xAAAAAAAAu, ((g ^ p.semilla) & 1u) == 1u); }
  return g * 4u;
}
@compute @workgroup_size(256)
fn escribir(@builtin(global_invocation_id) g: vec3<u32>, @builtin(num_workgroups) nw: vec3<u32>) {
  let i = g.x + g.y * nw.x * 256u;
  if (i >= p.n) { return; }
  datos[i] = patron(i);
}
@compute @workgroup_size(256)
fn verificar(@builtin(global_invocation_id) g: vec3<u32>, @builtin(num_workgroups) nw: vec3<u32>) {
  let i = g.x + g.y * nw.x * 256u;
  if (i >= p.n) { return; }
  let v = datos[i];
  let e = patron(i);
  if (v != e) {
    atomicAdd(&errs[0], 1u);
    atomicMin(&errs[1], i + p.base);
    atomicOr(&errs[2], v ^ e);
  }
}`;

  const WGSL_CALC = `
struct Q { semilla: u32, n: u32, iter: u32, r: u32 };
@group(0) @binding(0) var<storage, read_write> salida: array<u32>;
@group(0) @binding(1) var<uniform> q: Q;
@compute @workgroup_size(256)
fn calcular(@builtin(global_invocation_id) g: vec3<u32>, @builtin(num_workgroups) nw: vec3<u32>) {
  let i = g.x + g.y * nw.x * 256u;
  if (i >= q.n) { return; }
  var x = (i * 0x9E3779B9u) ^ q.semilla;
  var y = x ^ 0x12345678u;
  for (var k = 0u; k < q.iter; k = k + 1u) {
    x = x * 1664525u + 1013904223u;
    y = y ^ (y << 13u);
    y = y ^ (y >> 17u);
    y = y ^ (y << 5u);
    x = x ^ ((y >> 7u) | (y << 25u));
    y = y + x * 747796405u;
  }
  salida[i] = x ^ y;
}`;

  const WGSL_VISTA = `
struct U { t: f32, w: f32, h: f32, r: f32 };
@group(0) @binding(0) var<uniform> u: U;
@vertex fn vs(@builtin(vertex_index) i: u32) -> @builtin(position) vec4<f32> {
  var p = array<vec2<f32>, 3>(vec2<f32>(-1.0, -3.0), vec2<f32>(-1.0, 1.0), vec2<f32>(3.0, 1.0));
  return vec4<f32>(p[i], 0.0, 1.0);
}
@fragment fn fs(@builtin(position) pos: vec4<f32>) -> @location(0) vec4<f32> {
  let uv = (pos.xy - 0.5 * vec2<f32>(u.w, u.h)) / u.h;
  let cc = vec2<f32>(-0.745 + 0.08 * cos(u.t * 0.21), 0.186 + 0.08 * sin(u.t * 0.17));
  var z = uv * 1.6;
  var n = 0.0;
  for (var k = 0; k < 200; k = k + 1) {
    z = vec2<f32>(z.x * z.x - z.y * z.y, 2.0 * z.x * z.y) + cc;
    if (dot(z, z) > 16.0) { break; }
    n = n + 1.0;
  }
  let f = n / 200.0;
  let col = 0.5 + 0.5 * cos(6.2831 * (vec3<f32>(0.0, 0.33, 0.67) + f * 3.0 + u.t * 0.05));
  return vec4<f32>(col * sqrt(f), 1.0);
}`;

  function grupos(n) {
    const total = Math.ceil(n / 256);
    const x = Math.min(total, 65535);
    return [x, Math.ceil(total / x)];
  }

  async function probarWebGPU(o, dur, cont, avance, conVista = true) {
    const titulo = 'WebGPU, ' + o.nombre;
    const detalles = ['Adaptador: ' + o.nombre + (o.pref === 'low-power' ? ' (bajo consumo)' : ' (alto rendimiento)') +
      ' · API del sistema: ' + (navigator.userAgent.includes('Windows') ? 'Direct3D 12' : navigator.userAgent.includes('Mac') ? 'Metal' : 'Vulkan')];
    let adapter = null;
    for (let intento = 0; intento < 4 && !adapter; intento++) {
      if (intento) await espera(2000);   // tras un reinicio del proceso de la GPU tarda en volver
      adapter = await navigator.gpu.requestAdapter({ powerPreference: o.pref });
    }
    if (!adapter) throw new Error('no se pudo abrir el adaptador');
    const lim = adapter.limits;
    const trozo = Math.floor(Math.min(lim.maxStorageBufferBindingSize, lim.maxBufferSize, 128 * MB) / 1024) * 1024;
    const device = await adapter.requestDevice({ requiredLimits: { maxStorageBufferBindingSize: trozo, maxBufferSize: trozo } });
    let perdido = null;
    let destruido = false;
    device.lost.then((i) => { dbg('lost', i.reason, i.message); if (!destruido) perdido = 'Se perdió la placa de video (el driver se reinició): ' + (i.message || i.reason || ''); });
    let errValidacion = '';
    device.addEventListener('uncapturederror', (ev) => { errValidacion = ev.error && ev.error.message; dbg('error', errValidacion); });

    // ---- memoria
    const bufs = [];
    let total = 0;
    const objetivo = (window.PruebaGPU.memoriaMB || 512) * MB;
    while (total < objetivo && bufs.length < 16) {
      const tam = Math.min(trozo, objetivo - total);
      device.pushErrorScope('out-of-memory');
      const b = device.createBuffer({ size: tam, usage: GPUBufferUsage.STORAGE });
      const err = await device.popErrorScope();
      if (err) { b.destroy(); break; }
      bufs.push(b);
      total += tam;
    }
    const bgl = device.createBindGroupLayout({
      entries: [
        { binding: 0, visibility: GPUShaderStage.COMPUTE, buffer: { type: 'storage' } },
        { binding: 1, visibility: GPUShaderStage.COMPUTE, buffer: { type: 'storage' } },
        { binding: 2, visibility: GPUShaderStage.COMPUTE, buffer: { type: 'uniform' } },
      ],
    });
    const modMem = device.createShaderModule({ code: WGSL_MEM });
    const layout = device.createPipelineLayout({ bindGroupLayouts: [bgl] });
    const pEsc = device.createComputePipeline({ layout, compute: { module: modMem, entryPoint: 'escribir' } });
    const pVer = device.createComputePipeline({ layout, compute: { module: modMem, entryPoint: 'verificar' } });
    const errBuf = device.createBuffer({ size: 16, usage: GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_DST | GPUBufferUsage.COPY_SRC });
    const errLect = device.createBuffer({ size: 16, usage: GPUBufferUsage.MAP_READ | GPUBufferUsage.COPY_DST });
    const unis = bufs.map(() => device.createBuffer({ size: 16, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST }));
    const bgs = bufs.map((b, k) => device.createBindGroup({
      layout: bgl, entries: [{ binding: 0, resource: { buffer: b } }, { binding: 1, resource: { buffer: errBuf } }, { binding: 2, resource: { buffer: unis[k] } }],
    }));

    // ---- cálculo
    const N = 1 << 20, ITER = 1024;
    const modCalc = device.createShaderModule({ code: WGSL_CALC });
    const pCalc = device.createComputePipeline({ layout: 'auto', compute: { module: modCalc, entryPoint: 'calcular' } });
    const salA = device.createBuffer({ size: N * 4, usage: GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_SRC });
    const salB = device.createBuffer({ size: N * 4, usage: GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_SRC });
    const lecA = device.createBuffer({ size: N * 4, usage: GPUBufferUsage.MAP_READ | GPUBufferUsage.COPY_DST });
    const lecB = device.createBuffer({ size: N * 4, usage: GPUBufferUsage.MAP_READ | GPUBufferUsage.COPY_DST });
    const uniC = device.createBuffer({ size: 16, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST });
    const bgA = device.createBindGroup({ layout: pCalc.getBindGroupLayout(0), entries: [{ binding: 0, resource: { buffer: salA } }, { binding: 1, resource: { buffer: uniC } }] });
    const bgB = device.createBindGroup({ layout: pCalc.getBindGroupLayout(0), entries: [{ binding: 0, resource: { buffer: salB } }, { binding: 1, resource: { buffer: uniC } }] });

    // ---- vista (carga visible). Si el navegador no puede mostrarla, se dibuja fuera de pantalla.
    let ctx = null, destino = null;
    const formato = conVista ? navigator.gpu.getPreferredCanvasFormat() : 'rgba8unorm';
    if (conVista) {
      const canvas = document.createElement('canvas');
      canvas.width = 1024; canvas.height = 640;
      cont.replaceChildren(canvas);
      ctx = canvas.getContext('webgpu');
      ctx.configure({ device, format: formato, alphaMode: 'opaque' });
    } else {
      cont.replaceChildren();
      destino = device.createTexture({ size: [1024, 640], format: formato, usage: GPUTextureUsage.RENDER_ATTACHMENT });
    }
    const modVista = device.createShaderModule({ code: WGSL_VISTA });
    const pVista = device.createRenderPipeline({
      layout: 'auto', vertex: { module: modVista, entryPoint: 'vs' },
      fragment: { module: modVista, entryPoint: 'fs', targets: [{ format: formato }] }, primitive: { topology: 'triangle-list' },
    });
    const uniV = device.createBuffer({ size: 16, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST });
    const bgV = device.createBindGroup({ layout: pVista.getBindGroupLayout(0), entries: [{ binding: 0, resource: { buffer: uniV } }] });
    let cuadros = 0, activo = true;
    const tVista = performance.now();
    const siguiente = () => (ctx ? requestAnimationFrame(dibujar) : setTimeout(dibujar, 16));
    const dibujar = () => {
      if (!activo || perdido) return;
      try {
        device.queue.writeBuffer(uniV, 0, new Float32Array([(performance.now() - tVista) / 1000, 1024, 640, 0]));
        const enc = device.createCommandEncoder();
        const vista = ctx ? ctx.getCurrentTexture().createView() : destino.createView();
        const pase = enc.beginRenderPass({ colorAttachments: [{ view: vista, loadOp: 'clear', storeOp: 'store', clearValue: { r: 0, g: 0, b: 0, a: 1 } }] });
        pase.setPipeline(pVista); pase.setBindGroup(0, bgV); pase.draw(3); pase.end();
        device.queue.submit([enc.finish()]);
        cuadros++;
      } catch (e) { /* el dispositivo se perdió */ }
      siguiente();
    };
    siguiente();

    let pasadas = 0, errMem = 0, errXor = 0, primerErr = null;
    let lotes = 0, errRep = 0, errCpu = 0, recalc = 0;
    let porEnvio = 1;
    const t0 = performance.now();
    const fin = t0 + dur * 1000;
    try {
      while (performance.now() < fin && !perdido) {
        // memoria: escribir todo, después verificar todo (así no se lee desde la caché)
        const ti = performance.now();
        device.queue.writeBuffer(errBuf, 0, new Uint32Array([0, 0xFFFFFFFF, 0, 0]));
        for (let rep = 0; rep < porEnvio; rep++) {
          const semilla = semillaNueva(), modo = (pasadas + rep) % 4;
          let base = 0;
          bufs.forEach((b, k) => { device.queue.writeBuffer(unis[k], 0, new Uint32Array([semilla, b.size / 4, modo, base])); base += b.size / 4; });
          const enc = device.createCommandEncoder();
          const pase = enc.beginComputePass();
          pase.setPipeline(pEsc);
          bufs.forEach((b, k) => { pase.setBindGroup(0, bgs[k]); const [x, y] = grupos(b.size / 4); pase.dispatchWorkgroups(x, y); });
          pase.setPipeline(pVer);
          bufs.forEach((b, k) => { pase.setBindGroup(0, bgs[k]); const [x, y] = grupos(b.size / 4); pase.dispatchWorkgroups(x, y); });
          pase.end();
          device.queue.submit([enc.finish()]);
        }
        const enc2 = device.createCommandEncoder();
        enc2.copyBufferToBuffer(errBuf, 0, errLect, 0, 16);
        device.queue.submit([enc2.finish()]);
        await conTiempo(errLect.mapAsync(GPUMapMode.READ), 60000, 'la placa de video dejó de responder');
        const r = new Uint32Array(errLect.getMappedRange().slice(0));
        errLect.unmap();
        pasadas += porEnvio;
        if (r[0]) { errMem += r[0]; errXor |= r[2]; if (primerErr === null) primerErr = r[1]; }
        const ms = performance.now() - ti;
        porEnvio = Math.max(1, Math.min(32, Math.round(porEnvio * 150 / Math.max(5, ms))));

        // cálculo: mismo lote dos veces + muestra recalculada en el procesador
        const semilla = semillaNueva();
        device.queue.writeBuffer(uniC, 0, new Uint32Array([semilla, N, ITER, 0]));
        const enc3 = device.createCommandEncoder();
        const pc = enc3.beginComputePass();
        pc.setPipeline(pCalc);
        const [gx, gy] = grupos(N);
        pc.setBindGroup(0, bgA); pc.dispatchWorkgroups(gx, gy);
        pc.setBindGroup(0, bgB); pc.dispatchWorkgroups(gx, gy);
        pc.end();
        enc3.copyBufferToBuffer(salA, 0, lecA, 0, N * 4);
        enc3.copyBufferToBuffer(salB, 0, lecB, 0, N * 4);
        device.queue.submit([enc3.finish()]);
        await conTiempo(Promise.all([lecA.mapAsync(GPUMapMode.READ), lecB.mapAsync(GPUMapMode.READ)]), 60000, 'la placa de video dejó de responder');
        const A = new Uint32Array(lecA.getMappedRange());
        const B = new Uint32Array(lecB.getMappedRange());
        for (let i = 0; i < N; i++) if (A[i] !== B[i]) errRep++;
        for (let s = 0; s < 1024; s++) {
          const i = (Math.random() * N) | 0;
          if (calcCPU(i, semilla, ITER) !== A[i]) errCpu++;
        }
        lecA.unmap(); lecB.unmap();
        lotes++; recalc += 1024;

        const seg = (performance.now() - t0) / 1000;
        avance(titulo + ': ' + miles(pasadas) + ' pasadas de memoria · ' + miles(lotes) + ' lotes de cálculo · ' +
          (errMem + errRep + errCpu) + ' errores · ' + Math.round(cuadros / Math.max(1, seg)) + ' FPS', Math.min(1, seg / dur));
        await espera(0);
      }
    } catch (e) {
      dbg('excepción', e && e.stack);
      if (!perdido) perdido = 'La placa de video dejó de responder: ' + e.message;
    }
    activo = false;
    const seg = (performance.now() - t0) / 1000;
    const fps = Math.round(cuadros / Math.max(1, (performance.now() - tVista) / 1000));
    detalles.push('Memoria de video verificada: ' + Math.round(total / MB) + ' MB · ' + pl(pasadas, 'pasada', 'pasadas') + ' (patrón distinto en cada pasada)');
    detalles.push('Cálculo: ' + pl(lotes, 'lote', 'lotes') + ' de ' + miles(N) + ' hilos, repetidos y comparados · ' + miles(recalc) + ' resultados recalculados en el procesador');
    detalles.push('Errores: memoria de video ' + miles(errMem) + ' · cálculo ' + miles(errRep) + ' · contra el procesador ' + miles(errCpu));
    if (errMem) detalles.push('Primer error de memoria cerca de ' + Math.round((primerErr || 0) * 4 / MB) + ' MB · bits afectados 0x' + (errXor >>> 0).toString(16).toUpperCase());
    detalles.push((conVista ? 'Carga en ventana: ' : 'Carga fuera de pantalla (el navegador no pudo mostrar la animación): ') +
      fps + ' FPS promedio a 1024x640 (mientras se verificaba) · duración ' + Math.round(seg) + ' s');
    if (errValidacion && !pasadas) detalles.push('Aviso técnico: ' + String(errValidacion).slice(0, 200));
    if (total < Math.min(objetivo, 256 * MB)) detalles.push('El navegador solo permitió reservar ' + Math.round(total / MB) + ' MB de memoria de video');
    destruido = true;
    try { device.destroy(); } catch (e) { /* */ }
    if (perdido && conVista && !pasadas && !lotes) {
      // Falló sin completar nada: suele ser el lienzo del navegador, no la placa. Se repite sin mostrarlo
      // (si la placa de verdad falla, el segundo intento lo confirma).
      dbg('reintento sin vista');
      await espera(1500);
      return probarWebGPU(o, Math.max(5, dur - seg), cont, avance, false);
    }
    return resultado(titulo, errMem, errRep, errCpu, perdido, { pasadas, lotes, detalles,
      interno: errValidacion ? 'error interno de WebGPU: ' + String(errValidacion).slice(0, 120) : '' });
  }

  /* =================================================================== WebGL2 */
  const VS = `#version 300 es
void main() {
  vec2 p = vec2(float((gl_VertexID & 1) << 2) - 1.0, float((gl_VertexID & 2) << 1) - 1.0);
  gl_Position = vec4(p, 0.0, 1.0);
}`;
  const GLSL_COMUN = `#version 300 es
precision highp float; precision highp int; precision highp usampler2D;
uniform uint semilla; uniform uint modo; uniform uint base;
out uvec4 color;
uint mezcla(uint v) { uint x = v; x ^= x >> 16u; x *= 0x7feb352du; x ^= x >> 15u; x *= 0x846ca68bu; x ^= x >> 16u; return x; }
uint patron(uint i) {
  uint g = i + base;
  if (modo == 0u) return mezcla(g ^ semilla);
  if (modo == 1u) return ~mezcla(g ^ semilla);
  if (modo == 2u) return ((g ^ semilla) & 1u) == 1u ? 0xAAAAAAAAu : 0x55555555u;
  return g * 4u;
}
`;
  const FS_ESC = GLSL_COMUN + `
void main() {
  uvec2 p = uvec2(gl_FragCoord.xy);
  uint i = (p.y * 2048u + p.x) * 4u;
  color = uvec4(patron(i), patron(i + 1u), patron(i + 2u), patron(i + 3u));
}`;
  const FS_VER = GLSL_COMUN + `
uniform usampler2D tex;
void main() {
  uvec2 b = uvec2(gl_FragCoord.xy) * 8u;
  uint cnt = 0u; uint x = 0u;
  for (uint dy = 0u; dy < 8u; dy++) {
    for (uint dx = 0u; dx < 8u; dx++) {
      uvec2 p = b + uvec2(dx, dy);
      uvec4 v = texelFetch(tex, ivec2(p), 0);
      uint i = (p.y * 2048u + p.x) * 4u;
      uvec4 e = uvec4(patron(i), patron(i + 1u), patron(i + 2u), patron(i + 3u));
      bvec4 d = notEqual(v, e);
      cnt += uint(d.x) + uint(d.y) + uint(d.z) + uint(d.w);
      x |= (v.x ^ e.x) | (v.y ^ e.y) | (v.z ^ e.z) | (v.w ^ e.w);
    }
  }
  color = uvec4(cnt, x, 0u, 0u);
}`;
  const FS_CALC = `#version 300 es
precision highp float; precision highp int;
uniform uint semilla; uniform uint iter;
out uvec4 color;
uint calc(uint i) {
  uint x = (i * 0x9E3779B9u) ^ semilla;
  uint y = x ^ 0x12345678u;
  for (uint k = 0u; k < iter; k++) {
    x = x * 1664525u + 1013904223u;
    y ^= y << 13u; y ^= y >> 17u; y ^= y << 5u;
    x ^= (y >> 7u) | (y << 25u);
    y += x * 747796405u;
  }
  return x ^ y;
}
void main() {
  uvec2 p = uvec2(gl_FragCoord.xy);
  uint i = (p.y * 1024u + p.x) * 4u;
  color = uvec4(calc(i), calc(i + 1u), calc(i + 2u), calc(i + 3u));
}`;
  const FS_VISTA = `#version 300 es
precision highp float;
uniform float t;
out vec4 color;
void main() {
  vec2 uv = (gl_FragCoord.xy - 0.5 * vec2(1024.0, 640.0)) / 640.0;
  vec2 cc = vec2(-0.8 + 0.08 * cos(t * 0.23), 0.156 + 0.08 * sin(t * 0.19));
  vec2 z = uv * 1.6;
  float n = 0.0;
  for (int k = 0; k < 200; k++) {
    z = vec2(z.x * z.x - z.y * z.y, 2.0 * z.x * z.y) + cc;
    if (dot(z, z) > 16.0) break;
    n += 1.0;
  }
  float f = n / 200.0;
  vec3 col = 0.5 + 0.5 * cos(6.2831 * (vec3(0.67, 0.33, 0.0) + f * 3.0 + t * 0.05));
  color = vec4(col * sqrt(f), 1.0);
}`;

  function programa(gl, fs) {
    const crear = (tipo, src) => {
      const s = gl.createShader(tipo);
      gl.shaderSource(s, src); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error('shader: ' + gl.getShaderInfoLog(s));
      return s;
    };
    const p = gl.createProgram();
    gl.attachShader(p, crear(gl.VERTEX_SHADER, VS));
    gl.attachShader(p, crear(gl.FRAGMENT_SHADER, fs));
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error('programa: ' + gl.getProgramInfoLog(p));
    return p;
  }

  function texturaUint(gl, w, h) {
    const t = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, t);
    gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGBA32UI, w, h);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    const fb = gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, t, 0);
    const ok = gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE;
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    return { t, fb, ok };
  }

  async function probarWebGL(o, dur, cont, avance) {
    const titulo = 'WebGL2, ' + o.nombre;
    const detalles = ['Adaptador: ' + o.nombre + ' · API: WebGL2 (' + (navigator.userAgent.includes('Windows') ? 'Direct3D 11 vía ANGLE' : 'OpenGL') + ')'];
    const canvas = document.createElement('canvas');
    canvas.width = 1024; canvas.height = 640;
    cont.replaceChildren(canvas);
    let perdido = null;
    canvas.addEventListener('webglcontextlost', (e) => { e.preventDefault(); perdido = 'Se perdió la placa de video (el driver se reinició durante la prueba)'; });
    let gl = null;
    for (let intento = 0; intento < 4 && !gl; intento++) {
      if (intento) await espera(2000);   // tras un reinicio del proceso de la GPU, WebGL tarda en volver
      gl = canvas.getContext('webgl2', { antialias: false, depth: false, stencil: false, powerPreference: 'high-performance' });
    }
    if (!gl) throw new Error('no se pudo abrir WebGL2');
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    const pEsc = programa(gl, FS_ESC), pVer = programa(gl, FS_VER), pCalc = programa(gl, FS_CALC), pVista = programa(gl, FS_VISTA);
    const u = (p, n) => gl.getUniformLocation(p, n);

    const texs = [];
    const nTex = Math.max(1, Math.min(8, Math.round((window.PruebaGPU.memoriaMB || 512) / 64)));
    for (let k = 0; k < nTex; k++) {
      const tx = texturaUint(gl, 2048, 2048);
      if (gl.getError() === gl.OUT_OF_MEMORY || !tx.ok) { gl.deleteTexture(tx.t); gl.deleteFramebuffer(tx.fb); break; }
      texs.push(tx);
    }
    const ver = texturaUint(gl, 256, 256);
    const calA = texturaUint(gl, 1024, 1024), calB = texturaUint(gl, 1024, 1024);
    const bufVer = new Uint32Array(256 * 256 * 4);
    const A = new Uint32Array(1024 * 1024 * 4), B = new Uint32Array(1024 * 1024 * 4);
    const ITER = 256, N = 1024 * 1024 * 4;
    const TEXEL = 2048 * 2048 * 4;

    let cuadros = 0, activo = true;
    const tVista = performance.now();
    const dibujar = () => {
      if (!activo || perdido) return;
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      gl.viewport(0, 0, 1024, 640);
      gl.useProgram(pVista);
      gl.uniform1f(u(pVista, 't'), (performance.now() - tVista) / 1000);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
      cuadros++;
      requestAnimationFrame(dibujar);
    };
    requestAnimationFrame(dibujar);

    const revisar = (que) => { const e = gl.getError(); if (e && e !== gl.CONTEXT_LOST_WEBGL) throw new Error('error de WebGL ' + e + ' en ' + que); };
    const escribirTex = (k, semilla, modo) => {
      gl.useProgram(pEsc);
      gl.uniform1ui(u(pEsc, 'semilla'), semilla); gl.uniform1ui(u(pEsc, 'modo'), modo); gl.uniform1ui(u(pEsc, 'base'), k * TEXEL);
      gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, null);
      gl.bindFramebuffer(gl.FRAMEBUFFER, texs[k].fb);
      gl.viewport(0, 0, 2048, 2048);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    };
    const verificarTex = (k, semilla, modo) => {
      gl.useProgram(pVer);
      gl.uniform1ui(u(pVer, 'semilla'), semilla); gl.uniform1ui(u(pVer, 'modo'), modo); gl.uniform1ui(u(pVer, 'base'), k * TEXEL);
      gl.uniform1i(u(pVer, 'tex'), 0);
      gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, texs[k].t);
      gl.bindFramebuffer(gl.FRAMEBUFFER, ver.fb);
      gl.viewport(0, 0, 256, 256);
      bufVer.fill(0xFFFFFFFF);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
      gl.readPixels(0, 0, 256, 256, gl.RGBA_INTEGER, gl.UNSIGNED_INT, bufVer);
      gl.bindTexture(gl.TEXTURE_2D, null);
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      revisar('verificación');
      for (let j = 0; j < bufVer.length; j += 4) { if (bufVer[j]) { errMem += bufVer[j]; errXor |= bufVer[j + 1]; } }
    };
    const calcular = (fb, semilla, destino) => {
      gl.useProgram(pCalc);
      gl.uniform1ui(u(pCalc, 'semilla'), semilla); gl.uniform1ui(u(pCalc, 'iter'), ITER);
      gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
      gl.viewport(0, 0, 1024, 1024);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
      if (destino) {
        destino.fill(0xFFFFFFFF);
        gl.readPixels(0, 0, 1024, 1024, gl.RGBA_INTEGER, gl.UNSIGNED_INT, destino);
        revisar('cálculo');
      }
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    };

    let pasadas = 0, errMem = 0, errXor = 0, lotes = 0, errRep = 0, errCpu = 0, recalc = 0;
    let interno = '';
    const t0 = performance.now(), fin = t0 + dur * 1000;
    try {
      while (performance.now() < fin && !perdido) {
        const semilla = semillaNueva(), modo = pasadas % 4;
        for (let k = 0; k < texs.length; k++) escribirTex(k, semilla, modo);
        revisar('escritura');
        for (let k = 0; k < texs.length && !perdido; k++) {
          verificarTex(k, semilla, modo);
          await espera(0);
        }
        pasadas++;

        const sc = semillaNueva();
        calcular(calA.fb, sc, null);
        calcular(calB.fb, sc, B);
        gl.bindFramebuffer(gl.FRAMEBUFFER, calA.fb);
        A.fill(0);
        gl.readPixels(0, 0, 1024, 1024, gl.RGBA_INTEGER, gl.UNSIGNED_INT, A);
        gl.bindFramebuffer(gl.FRAMEBUFFER, null);
        revisar('cálculo');
        for (let i = 0; i < N; i++) if (A[i] !== B[i]) errRep++;
        for (let s = 0; s < 1024; s++) { const i = (Math.random() * N) | 0; if (calcCPU(i, sc, ITER) !== A[i]) errCpu++; }
        lotes++; recalc += 1024;
        const seg = (performance.now() - t0) / 1000;
        avance(titulo + ': ' + miles(pasadas) + ' pasadas de memoria · ' + miles(lotes) + ' lotes de cálculo · ' +
          (errMem + errRep + errCpu) + ' errores · ' + Math.round(cuadros / Math.max(1, seg)) + ' FPS', Math.min(1, seg / dur));
        await espera(0);
      }
    } catch (e) {
      if (!perdido) interno = e.message;
    }
    activo = false;
    const seg = (performance.now() - t0) / 1000;
    const fps = Math.round(cuadros / Math.max(1, (performance.now() - tVista) / 1000));
    detalles.push('Memoria de video verificada: ' + Math.round(texs.length * TEXEL * 4 / MB) + ' MB · ' + pl(pasadas, 'pasada', 'pasadas') + ' (patrón distinto en cada pasada)');
    detalles.push('Cálculo: ' + pl(lotes, 'lote', 'lotes') + ' de ' + miles(N) + ' hilos, repetidos y comparados · ' + miles(recalc) + ' resultados recalculados en el procesador');
    detalles.push('Errores: memoria de video ' + miles(errMem) + ' · cálculo ' + miles(errRep) + ' · contra el procesador ' + miles(errCpu));
    if (errMem) detalles.push('Bits afectados en la memoria: 0x' + (errXor >>> 0).toString(16).toUpperCase());
    detalles.push('Carga en ventana: ' + fps + ' FPS promedio a 1024x640 (mientras se verificaba) · duración ' + Math.round(seg) + ' s');
    try {
      for (const tx of texs.concat([ver, calA, calB])) { gl.deleteTexture(tx.t); gl.deleteFramebuffer(tx.fb); }
      const lc = gl.getExtension('WEBGL_lose_context');
      if (lc) lc.loseContext();
    } catch (e) { /* */ }
    return resultado(titulo, errMem, errRep, errCpu, perdido, { pasadas, lotes, detalles, interno });
  }

  /* =================================================================== orquestación */
  async function correr(segundos, cont, avance) {
    const sop = await soporte();
    const objetivos = [];
    const salida = [];
    for (const a of sop.webgpu) objetivos.push(Object.assign({ tipo: 'webgpu' }, a));
    if (sop.webgl2) objetivos.push(Object.assign({ tipo: 'webgl2' }, sop.webgl2));
    const permitirSoftware = !!window.PruebaGPU.permitirSoftware;   // solo para pruebas del programa
    const reales = objetivos.filter((o) => !o.software || permitirSoftware);
    for (const o of objetivos.filter((x) => x.software && !permitirSoftware)) {
      salida.push({ titulo: (o.tipo === 'webgpu' ? 'WebGPU, ' : 'WebGL2, ') + o.nombre, estado: 'NO EVALUADO',
        resumen: 'El navegador usa un adaptador por software, no la placa de video real',
        detalles: ['Activa la «aceleración por hardware» en la configuración del navegador y vuelve a probar'], problemas: [] });
    }
    if (!reales.length) {
      if (!salida.length) {
        salida.push({ titulo: 'GPU', estado: 'NO EVALUADO', resumen: 'Este navegador no permite usar la placa de video (sin WebGPU ni WebGL2)',
          detalles: ['Prueba con Chrome, Edge o Firefox actualizados y con la aceleración por hardware activada'], problemas: [] });
      }
      return salida;
    }
    const hayWebGPU = reales.some((o) => o.tipo === 'webgpu');
    const peso = (o) => (o.tipo === 'webgl2' && hayWebGPU ? 0.5 : 1);
    const suma = reales.reduce((s, o) => s + peso(o), 0);
    let hecho = 0;
    for (const o of reales) {
      const dur = Math.max(5, segundos * peso(o) / suma);
      const sub = (txt, f) => avance(txt, Math.min(1, (hecho + f * dur) / segundos));
      avance('Preparando ' + (o.tipo === 'webgpu' ? 'WebGPU' : 'WebGL2') + ' en ' + o.nombre + '…', hecho / segundos,
        'probando ' + (o.tipo === 'webgpu' ? 'WebGPU' : 'WebGL2') + ' en ' + o.nombre + ' durante ' + Math.round(dur) + ' s');
      let r;
      try {
        r = o.tipo === 'webgpu' ? await probarWebGPU(o, dur, cont, sub) : await probarWebGL(o, dur, cont, sub);
      } catch (e) {
        r = { titulo: (o.tipo === 'webgpu' ? 'WebGPU, ' : 'WebGL2, ') + o.nombre, estado: 'NO EVALUADO',
          resumen: 'No se pudo preparar la prueba: ' + e.message, detalles: [], problemas: [] };
      }
      salida.push(r);
      hecho += dur;
      avance(r.titulo + ': ' + r.resumen, Math.min(1, hecho / segundos), r.titulo + ': ' + r.estado + ' — ' + r.resumen);
    }
    return salida;
  }

  window.PruebaGPU = { soporte, correr, calcCPU, _wgsl: { WGSL_MEM, WGSL_CALC, WGSL_VISTA } };
})();

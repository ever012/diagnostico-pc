"""Prueba del procesador: todos los hilos al 100 % haciendo cálculos cuyo
resultado correcto se conoce de antemano. Si el procesador es inestable
(calor, voltaje, overclock, falla física) aparecen errores de cálculo o cuelgues.
"""

import hashlib
import math
import multiprocessing as mp
import os
import queue
import time
import zlib

from . import util

# Resultados correctos, calculados de antemano (son iguales en cualquier equipo sano).
SHA_ESPERADO = "a1121e137964074c8edc26449b0a900b7fdfef96bd288764efbe5f13977c6d19"
CRC_ESPERADO = 2304055634
POW_ESPERADOS = ["f31100a25332063a", "a49463f9d062721b", "2785a5a8b5de58d3", "f34c853cd1c0fd4e",
                 "020af253af690f82", "57858d6164f845db", "72327e8e6c749f3e", "7fd7db24b8f22314"]
FLOAT_ESPERADO = "0x1.8969f067b6c63p+4"
MERSENNE = 2 ** 2203 - 1


def _preparar():
    datos = b"".join(hashlib.sha256(i.to_bytes(4, "little")).digest() for i in range(8192))
    texto = b"".join(b"linea %d valor %d\n" % (i, i * i % 9973) for i in range(10000))
    a = 7 ** 5000
    b = 11 ** 4000
    return datos, texto, a, b


def _unidad(n, datos, texto, a, b):
    """Una unidad de trabajo verificada. Devuelve '' si todo está bien o la descripción del error."""
    errores = []
    if hashlib.sha256(datos).hexdigest() != SHA_ESPERADO:
        errores.append("SHA-256 incorrecto")
    c = zlib.compress(texto, 6)
    d = zlib.decompress(c)
    if d != texto or zlib.crc32(d) != CRC_ESPERADO:
        errores.append("compresión/descompresión incorrecta")
    k = n % 8
    p = pow(3, 65537 + k * 7919, MERSENNE)
    if hashlib.sha256(p.to_bytes(276, "little")).hexdigest()[:16] != POW_ESPERADOS[k]:
        errores.append("potencia de enteros grandes incorrecta")
    prod = a * b
    if prod % b != 0 or prod // b != a:
        errores.append("multiplicación/división de enteros grandes incorrecta")
    s, x = 0.0, 1.0
    for i in range(1, 20001):
        x = x * 1.0000001 + 1.0 / i
        s += math.sqrt(x) / (i + 0.5)
    if s.hex() != FLOAT_ESPERADO:
        errores.append("cálculo de coma flotante incorrecto")
    return ", ".join(errores)


def _trabajador(idx, dur, parar, cola):
    util.bajar_prioridad()
    try:
        datos, texto, a, b = _preparar()
    except Exception as e:
        cola.put(("error", idx, "no pudo preparar los datos: %r" % e))
        return
    fin = time.time() + dur
    cola.put(("inicio", idx))
    ciclos = errores = 0
    ult = time.time()
    while time.time() < fin and not parar.is_set():
        try:
            err = _unidad(ciclos, datos, texto, a, b)
        except Exception as e:  # MemoryError, etc.
            err = "excepción: %r" % e
        ciclos += 1
        if err:
            errores += 1
            if errores <= 20:
                cola.put(("error", idx, err))
        ahora = time.time()
        if ahora - ult >= 1.0:
            cola.put(("latido", idx, ciclos, errores))
            ult = ahora
    cola.put(("fin", idx, ciclos, errores))


def probar(inv, minutos, ctx):
    """ctx: reg, progreso, cancelado, estado, sensores."""
    hilos = os.cpu_count() or 1
    dur = max(5.0, float(minutos) * 60.0)
    ctx.reg("Procesador: %d hilos al 100 %% con verificación de resultados durante %s" % (hilos, util.duracion(dur)))
    mpctx = mp.get_context("spawn")
    parar = mpctx.Event()
    cola = mpctx.Queue()
    t_ini = time.time()
    fin = t_ini + dur + 5  # margen por el arranque de los procesos
    t_carga = None
    procs = []
    for i in range(hilos):
        p = mpctx.Process(target=_trabajador, args=(i, dur, parar, cola), daemon=True)
        p.start()
        procs.append(p)
    ciclos = [0] * hilos
    errores = [0] * hilos
    latidos = [time.time()] * hilos
    terminados = set()
    mensajes = []
    caidos = []
    colgados = set()
    mhz_ini = None
    ult_estado = 0
    cancel = False
    while True:
        try:
            m = cola.get(timeout=0.5)
            tipo, idx = m[0], m[1]
            latidos[idx] = time.time()
            if tipo == "inicio":
                t_carga = t_carga or time.time()
            elif tipo == "latido":
                ciclos[idx], errores[idx] = m[2], m[3]
            elif tipo == "fin":
                ciclos[idx], errores[idx] = m[2], m[3]
                terminados.add(idx)
            elif tipo == "error":
                if len(mensajes) < 30:
                    mensajes.append("Hilo %d: %s" % (idx, m[2]))
                    ctx.reg("Procesador: ERROR en el hilo %d: %s" % (idx, m[2]))
        except queue.Empty:
            pass
        ahora = time.time()
        if mhz_ini is None and t_carga and ahora - t_carga > 5:
            mhz_ini = ctx.sensores.ultimo().get("cpu_mhz")
        if ctx.cancelado() and not cancel:
            cancel = True
            parar.set()
        for i, p in enumerate(procs):
            if i in terminados or i in caidos:
                continue
            if not p.is_alive() and p.exitcode not in (None, 0):
                caidos.append(i)
                ctx.reg("Procesador: el hilo %d terminó inesperadamente (código %s)" % (i, p.exitcode))
            elif ahora - latidos[i] > 90 and i not in colgados:
                colgados.add(i)
                ctx.reg("Procesador: el hilo %d no responde hace más de 90 s" % i)
        vivos = [i for i in range(hilos) if i not in terminados and i not in caidos]
        if not vivos:
            break
        if ahora > fin + 120:  # nadie debería tardar tanto
            break
        if ahora - ult_estado > 2:
            ult_estado = ahora
            ctx.progreso(min(1.0, (ahora - t_ini) / dur))
            ctx.estado("Procesador: %d hilos al 100 %% · %s ciclos verificados · %d errores · faltan %s" % (
                hilos, util.miles(sum(ciclos)), sum(errores), util.duracion(max(0, (t_carga or t_ini) + dur - ahora))))
    parar.set()
    for p in procs:
        p.join(timeout=5)
        if p.is_alive():
            p.terminate()
    t_total = time.time() - (t_carga or t_ini)
    mhz_fin = ctx.sensores.ultimo().get("cpu_mhz")
    muestras = ctx.sensores.entre((t_carga or t_ini) + 4, time.time())

    det, graves, avisos = [], [], []
    det.append("Procesador: %s" % (inv["cpu"].get("nombre") or "?"))
    det.append("Hilos en carga: %d · duración: %s de %s" % (hilos, util.duracion(min(t_total, dur)) if t_total >= dur - 1
                                                         else util.duracion(t_total), util.duracion(dur)))
    det.append("Carga: cálculos verificados en todos los hilos (SHA-256, compresión, enteros grandes y coma flotante)")
    det.append("Ciclos completados: %s · %d errores" % (util.miles(sum(ciclos)), sum(errores)))
    usos = [m["cpu_uso"] for m in muestras if m.get("cpu_uso") is not None]
    if usos:
        det.append("Uso medido del procesador: %d %%" % round(sum(usos) / len(usos)))
    temps = [m["cpu_temp"] for m in muestras if m.get("cpu_temp") is not None]
    if temps:
        det.append("Temperatura: promedio %d °C · máxima %d °C" % (round(sum(temps) / len(temps)), round(max(temps))))
        if max(temps) >= 95:
            avisos.append("Temperatura muy alta bajo carga (%d °C): revisar pasta térmica y ventilación" % round(max(temps)))
    else:
        det.append("Temperatura: el sistema no la informa en este equipo")
    if mhz_ini or mhz_fin:
        det.append("Frecuencia bajo carga: al inicio %s MHz · al final %s MHz" % (mhz_ini or "?", mhz_fin or "?"))
        if mhz_ini and mhz_fin and mhz_fin < mhz_ini * 0.7 and t_total > 60:
            avisos.append("La frecuencia bajó de %s a %s MHz durante la carga (posible exceso de temperatura)" % (mhz_ini, mhz_fin))
    for m in mensajes[:10]:
        det.append("  " + m)

    if sum(errores):
        graves.append("%d errores de cálculo: el procesador dio resultados incorrectos bajo carga" % sum(errores))
    if caidos:
        graves.append("%d hilo(s) de la prueba se cerraron inesperadamente" % len(caidos))
    if colgados and not cancel:
        graves.append("%d hilo(s) dejaron de responder (cuelgue)" % len(colgados))
    if cancel:
        avisos.append("Prueba cancelada antes de terminar")

    if graves:
        estado, resumen = "FALLA", "; ".join(graves[:2])
    elif avisos and not cancel:
        estado, resumen = "ADVERTENCIA", "; ".join(avisos[:2])
    elif cancel and sum(ciclos) == 0:
        estado, resumen = "NO EVALUADO", "Cancelada"
    else:
        estado, resumen = "PASA", "Sin errores de cálculo ni cuelgues durante la carga"
        if cancel:
            resumen += " (cancelada a los %s)" % util.duracion(t_total)
    ctx.reg("Procesador: " + resumen)
    return {"estado": estado, "resumen": resumen, "detalles": det, "problemas": graves + avisos}
